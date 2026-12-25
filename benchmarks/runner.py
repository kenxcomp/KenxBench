"""Run the parse suites against providers and keep the raw results locally.

Rules: DESIGN.md, Running. Raw file:
{schema_version: 2, kind: "parse-raw", harness_version, started_at, complete, partial, repeats,
 suites: {suite_id: {fixture_digest, case_count, cases: [{id, system_prompt, input}]}},
 models: {model_id: {request_fingerprint}},
 rows: [{suite, model, case_id, round, result: {CallResult fields}, schema_valid, leak_pass,
         earned, possible, issues, checks: {group: [passed, total]} or null}]}
round starts at 1. A complete file has one row per model, suite, case and round.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass, fields
from datetime import datetime, timezone
from pathlib import Path

from benchmarks import HARNESS_VERSION, ROOT, keystore, providers
from benchmarks.catalog import CatalogError, Model, load_catalog, request_fingerprint
from benchmarks.raw_documents import RAW_SCHEMA_VERSION
from benchmarks.suites import SUITES, Suite, SuiteError, fixture_digest, load_cases, max_score

DEFAULT_REPEATS = 3


class RunError(Exception):
    """The run cannot start. The message is shown to the operator."""


@dataclass(frozen=True)
class SuitePlan:
    suite: Suite
    cases: list[dict]
    digest: str  # over the whole fixture file, also when only some cases run
    partial: bool


def _repeat_count(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def _fixture_path(text: str) -> tuple[str, str]:
    suite, separator, path = text.partition("=")
    if not separator or not path or suite not in SUITES:
        raise argparse.ArgumentTypeError(f"expected SUITE=PATH with SUITE one of {', '.join(SUITES)}")
    return suite, path


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python3 -m benchmarks.runner", description="Run the parse benchmark.")
    parser.add_argument("--init-secrets", action="store_true", help=f"create {keystore.KEY_FILE} and stop")
    parser.add_argument("--dry-run", action="store_true", help="print the plan; read no key, open no connection")
    parser.add_argument("--suite", action="append", choices=tuple(SUITES), help="repeatable; default: every suite")
    parser.add_argument("--model", action="append", metavar="ID", help="repeatable; default: the whole catalog")
    parser.add_argument("--case", action="append", metavar="ID", help="repeatable; the run cannot be published")
    parser.add_argument("--repeats", type=_repeat_count, default=DEFAULT_REPEATS, metavar="N")
    parser.add_argument("--fixtures", action="append", type=_fixture_path, default=[], metavar="SUITE=PATH")
    return parser


def _select_models(catalog: dict[str, Model], wanted: list[str] | None) -> list[Model]:
    unknown = sorted(set(wanted or ()) - set(catalog))
    if unknown:
        raise RunError(f"not in the catalog: {', '.join(unknown)}")
    return [model for model in catalog.values() if wanted is None or model.id in wanted]


def _plan_suites(args: argparse.Namespace) -> list[SuitePlan]:
    paths = dict(args.fixtures)
    wanted = set(args.case or ())
    found: set[str] = set()
    plans = []
    for suite in SUITES.values():
        if args.suite and suite.id not in args.suite:
            continue
        every = load_cases(suite, paths.get(suite.id))
        cases = [case for case in every if not wanted or case["id"] in wanted]
        found.update(case["id"] for case in cases)
        if cases:
            plans.append(SuitePlan(suite, cases, fixture_digest(every), len(cases) < len(every)))
    if wanted - found:
        raise RunError(f"no selected suite has these cases: {', '.join(sorted(wanted - found))}")
    return plans


def _print_plan(models: list[Model], plans: list[SuitePlan], repeats: int) -> None:
    for plan in plans:
        print(f"suite {plan.suite.id}: {len(plan.cases)} cases, digest {plan.digest}")
    for model in models:
        print(f"model {model.id}: {model.protocol}, {model.api_model}")
    case_count = sum(len(plan.cases) for plan in plans)
    print(f"{len(models)} models x {case_count} cases x {repeats} rounds = {len(models) * case_count * repeats} calls")


def _with_keys(models: list[Model], keys: keystore.Keys, explicit: bool) -> list[Model]:
    missing = [model for model in models if model.api_key_env not in keys]
    names = ", ".join(f"{model.id} ({model.api_key_env})" for model in missing)
    if missing and explicit:
        raise RunError(f"no key in {keystore.KEY_FILE} for: {names}")
    if missing:
        print(f"skipped, no key: {names}", file=sys.stderr)
    ready = [model for model in models if model.api_key_env in keys]
    if not ready:
        raise RunError(f"no model has a key; fill in {keystore.KEY_FILE}")
    return ready


class RawFile:
    """The local result file. Private to the user, and replaced whole so a reader never sees half of it."""

    def __init__(self, root: Path, started: datetime):
        name = started.strftime("results/parse-%Y%m%dT%H%M%S%fZ.json")
        keystore.require_git_private(root, name)
        self.name, self.path = name, root / name
        self._scratch = self.path.with_name(f".{self.path.stem}.tmp.json")
        self.path.parent.mkdir(mode=0o700, exist_ok=True)
        os.close(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))

    def save(self, document: dict) -> None:
        self._scratch.unlink(missing_ok=True)
        descriptor = os.open(self._scratch, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="ascii") as file:
            json.dump(document, file, allow_nan=False)
            file.flush()
            os.fsync(file.fileno())
        os.replace(self._scratch, self.path)


def _score(suite: Suite, case: dict, result: providers.CallResult) -> tuple[float, list[str], dict | None]:
    """Return (earned, issues, check counters). Nothing the scorer does may end a paid run."""
    expected = case["expected"]
    missing = suite.diagnose(None, expected) if suite.diagnose else None
    if result.answer is None:
        return 0.0, [f"no answer: {result.error_kind}"], missing
    try:
        earned, _, issues = suite.score(result.answer, expected, case["id"])
    except Exception as error:
        return 0.0, [f"scorer failed: {type(error).__name__}"], missing
    try:
        return earned, issues, suite.diagnose(result.answer, expected) if suite.diagnose else None
    except Exception as error:
        return earned, [*issues, f"diagnose failed: {type(error).__name__}"], missing


def _row(plan: SuitePlan, model: Model, case: dict, round_number: int, result: providers.CallResult) -> dict:
    suite = plan.suite
    earned, issues, checks = _score(suite, case, result)
    return {
        "suite": suite.id, "model": model.id, "case_id": case["id"], "round": round_number,
        "result": {item.name: getattr(result, item.name) for item in fields(result)},
        "schema_valid": suite.is_valid_answer(result.answer),
        "leak_pass": suite.leak_pass(case["expected"], result.answer),
        "earned": earned, "possible": max_score(suite, case), "issues": issues, "checks": checks,
    }


def _document(started: datetime, models: list[Model], plans: list[SuitePlan], repeats: int) -> dict:
    return {
        "schema_version": RAW_SCHEMA_VERSION, "kind": "parse-raw", "harness_version": HARNESS_VERSION,
        "started_at": started.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "complete": False, "partial": any(plan.partial for plan in plans), "repeats": repeats,
        "suites": {plan.suite.id: {
            "fixture_digest": plan.digest, "case_count": len(plan.cases),
            "cases": [{name: case[name] for name in ("id", "system_prompt", "input")} for case in plan.cases],
        } for plan in plans},
        "models": {model.id: {"request_fingerprint": request_fingerprint(model)} for model in models},
        "rows": [],
    }


def _run(raw: RawFile, document: dict, models: list[Model], plans: list[SuitePlan], keys: keystore.Keys, call) -> int:
    """Return the number of failed calls."""
    failed = 0
    raw.save(document)  # proves that results can be stored before anything is paid for
    blocks = [(model, plan) for model in models for plan in plans]
    for number, (model, plan) in enumerate(blocks, start=1):
        rows = [
            _row(plan, model, case, round_number,
                 call(model, keys[model.api_key_env], case["system_prompt"], case["input"]))
            for round_number in range(1, document["repeats"] + 1) for case in plan.cases
        ]
        document["rows"].extend(rows)
        document["complete"] = number == len(blocks)
        raw.save(document)
        errors = sum(not row["result"]["ok"] for row in rows)
        failed += errors
        points = 100 * sum(row["earned"] for row in rows) / sum(row["possible"] for row in rows)
        print(f"{model.id} on {plan.suite.id}: {points:.2f}% of points, {errors} of {len(rows)} calls failed")
    return failed


def _execute(args: argparse.Namespace, root: Path, call) -> int:
    if args.init_secrets:
        created = keystore.init_secrets(root)
        print(f"created {keystore.KEY_FILE}; fill in your keys" if created
              else f"{keystore.KEY_FILE} already exists and was left as it is")
        return 0
    models = _select_models(load_catalog(root / "benchmarks" / "models.json"), args.model)
    if not models:
        if args.dry_run:  # nothing to plan, so do not ask for fixture exports either
            print("0 calls: the catalog has no models yet; add one to benchmarks/models.json")
            return 0
        raise RunError("the catalog has no models; add one to benchmarks/models.json")
    plans = _plan_suites(args)
    if args.dry_run:
        _print_plan(models, plans, args.repeats)
        return 0
    keys = keystore.load_keys(root)
    models = _with_keys(models, keys, explicit=args.model is not None)
    _print_plan(models, plans, args.repeats)
    started = datetime.now(timezone.utc)
    raw = RawFile(root, started)
    failed = _run(raw, _document(started, models, plans, args.repeats), models, plans, keys, call)
    print(f"raw results: {raw.name}")
    return 1 if failed else 0


def main(argv: list[str] | None = None, *, root: Path = ROOT,
         transport: providers.Transport = providers.urllib_transport,
         clock=time.monotonic, sleep=time.sleep) -> int:
    """0: every call succeeded (or dry run / init). 1: some call failed. 2: refused, reason on stderr.

    Everything is resolved under root: benchmarks/models.json, the template, secrets/, results/.
    """
    def call(model: Model, key: str, system_prompt: str, user_input: str) -> providers.CallResult:
        return providers.call(model, key, system_prompt, user_input, transport=transport, clock=clock, sleep=sleep)

    try:
        return _execute(_parser().parse_args(argv), Path(root), call)
    except (RunError, CatalogError, SuiteError, keystore.KeystoreError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"error: cannot store results: {error.strerror or type(error).__name__}", file=sys.stderr)
        return 2
    except SystemExit as stop:  # argparse, and the fixture loaders when an export is missing
        if stop.code is None or isinstance(stop.code, int):
            return stop.code or 0
        print(stop.code, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
