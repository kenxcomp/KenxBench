"""Build, validate and write the public board from local raw results. Rules: DESIGN.md, Published board."""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import math
import os
import re
import sys
import tempfile
from dataclasses import fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator, Mapping

from benchmarks import HARNESS_VERSION, ROOT, SCHEMA_VERSION, keystore
from benchmarks.catalog import CatalogError, Model, load_catalog, request_fingerprint
from benchmarks.metrics import Sample, aggregate, with_flags
from benchmarks.providers import CallResult
from benchmarks.sanitize import Corpus, SanitizationError, dump_board, string_leaves, validate
from benchmarks.suites import SUITES

DEFAULT_THRESHOLD = 85.0
BOARD_JSON = "published/leaderboard.json"
BOARD_MARKDOWN = "published/leaderboard.md"

_DOCUMENT_KEYS = {"schema_version", "kind", "harness_version", "started_at", "complete", "partial",
                  "repeats", "suites", "models", "rows"}
_ROW_KEYS = {"suite", "model", "case_id", "round", "result", "schema_valid", "leak_pass",
             "earned", "possible", "issues"}
_RESULT_KEYS = {item.name for item in fields(CallResult)}


class PublishError(ValueError):
    """The raw files cannot form a fair board. The message never quotes case text."""


# ---- raw documents ----

def _require(condition: object, where: str, rule: str) -> None:
    if not condition:
        raise PublishError(f"{where}: {rule}")


def _is_count(value: object, low: int = 0) -> bool:
    return type(value) is int and value >= low


def _is_points(value: object) -> bool:
    return type(value) in (int, float) and 0 <= value <= 1e6


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _has_keys(value: object, keys: set[str]) -> bool:
    return isinstance(value, dict) and set(value) == keys


def _check_header(doc: object, where: str) -> None:
    _require(_has_keys(doc, _DOCUMENT_KEYS), where, "is not a raw result file of this harness")
    _require(type(doc["schema_version"]) is int and doc["schema_version"] == 1 and doc["kind"] == "parse-raw",
             where, "has an unknown raw format")
    _require(type(doc["harness_version"]) is int and doc["harness_version"] == HARNESS_VERSION, where,
             "was written by another harness version; run it again")
    _require(isinstance(doc["started_at"], str), where, "started_at must be a string")
    _require(doc["complete"] is True, where, "the run did not finish")
    _require(doc["partial"] is False, where, "the run covers only some of the cases")
    _require(_is_count(doc["repeats"], 1), where, "repeats must be a positive integer")


def _check_suites(suites: object, where: str) -> None:
    _require(isinstance(suites, dict) and suites and set(suites) <= set(SUITES), where, "names no or unknown suites")
    for suite_id, entry in suites.items():
        place = f"{where}, {suite_id}"
        _require(_has_keys(entry, {"fixture_digest", "case_count", "cases"}), place, "malformed suite entry")
        digest, cases = entry["fixture_digest"], entry["cases"]
        _require(isinstance(digest, str) and re.fullmatch("[0-9a-f]{12}", digest), place, "malformed digest")
        _require(isinstance(cases, list) and cases, place, "case texts are missing")
        for case in cases:
            _require(_has_keys(case, {"id", "system_prompt", "input"}) and all(map(_is_text, case.values())),
                     place, "a case text is missing")
        _require(len({case["id"] for case in cases}) == len(cases), place, "a case appears twice")
        _require(type(entry["case_count"]) is int and entry["case_count"] == len(cases), place,
                 "case_count does not match the cases")


def _check_models(models: object, where: str) -> None:
    _require(isinstance(models, dict) and models, where, "names no models")
    for entry in models.values():
        _require(_has_keys(entry, {"request_fingerprint"}) and isinstance(entry["request_fingerprint"], str),
                 where, "malformed model entry")


def _is_result(result: object) -> bool:
    if not _has_keys(result, _RESULT_KEYS):
        return False
    tokens = (result["input_tokens"], result["output_tokens"])
    if result["ok"] is True:
        # Without its text a successful answer could not be compared with the board.
        outcome = result["error_kind"] is None and isinstance(result["answer"], dict) and _is_text(result["text"])
    else:
        outcome = result["ok"] is False and _is_text(result["error_kind"]) and result["answer"] is None
    return (
        outcome
        and (result["http_status"] is None or _is_count(result["http_status"]))
        and _is_count(result["latency_ms"]) and _is_count(result["attempts"], 1)
        and (tokens == (None, None) or all(map(_is_count, tokens)))
        and isinstance(result["bare_json"], bool)
        and all(result[name] is None or isinstance(result[name], str) for name in ("text", "error_detail"))
    )


def _check_rows(doc: dict, where: str) -> None:
    _require(isinstance(doc["rows"], list), where, "rows must be a list")
    seen = set()
    for number, row in enumerate(doc["rows"], start=1):
        place = f"{where}, row {number}"
        _require(_has_keys(row, _ROW_KEYS), place, "malformed row")
        _require(all(isinstance(row[name], str) for name in ("suite", "model", "case_id")) and _is_count(row["round"], 1),
                 place, "malformed identity")
        _require(_is_result(row["result"]), place, "malformed call result")
        _require(isinstance(row["schema_valid"], bool)
                 and (row["leak_pass"] is None or isinstance(row["leak_pass"], bool)), place, "malformed gate")
        _require(_is_points(row["earned"]) and _is_points(row["possible"])
                 and row["earned"] <= row["possible"] and row["possible"] > 0, place, "malformed score")
        _require(isinstance(row["issues"], list), place, "malformed issues")
        seen.add((row["model"], row["suite"], row["case_id"], row["round"]))
    wanted = {
        (model, suite, case["id"], round_number)
        for model in doc["models"] for suite, entry in doc["suites"].items()
        for case in entry["cases"] for round_number in range(1, doc["repeats"] + 1)
    }
    _require(seen == wanted and len(doc["rows"]) == len(wanted), where,
             "rows are not exactly one per model, suite, case and round")


def _check_documents(raw_docs: list[dict]) -> None:
    for number, doc in enumerate(raw_docs, start=1):
        where = f"raw file {number}"
        _check_header(doc, where)
        _check_suites(doc["suites"], where)
        _check_models(doc["models"], where)
        _check_rows(doc, where)


# ---- board ----

def _check_settings(raw_docs: list[dict], catalog: Mapping[str, Model]) -> None:
    for number, doc in enumerate(raw_docs, start=1):
        for position, (model_id, entry) in enumerate(doc["models"].items(), start=1):
            where = f"raw file {number}, model {position}"
            _require(model_id in catalog, where, "is not in the catalog")
            _require(entry["request_fingerprint"] == request_fingerprint(catalog[model_id]), where,
                     "has other request settings in the catalog now; run it again")


def _merge_suites(raw_docs: list[dict]) -> list[dict]:
    """One entry per suite. Every file that covers a suite must agree on it."""
    merged: dict[str, dict] = {}
    for doc in raw_docs:
        for suite_id, entry in doc["suites"].items():
            facts = {"id": suite_id, "label": SUITES[suite_id].label, "case_count": entry["case_count"],
                     "repeats": doc["repeats"], "fixture_digest": entry["fixture_digest"]}
            _require(merged.setdefault(suite_id, facts) == facts, suite_id,
                     "the runs differ in cases or repeats and cannot be compared")
    return [merged[suite_id] for suite_id in SUITES if suite_id in merged]


def _check_same_spec(raw_docs: list[dict]) -> None:
    """A case must be worth the same for every model, or accuracy is not comparable."""
    specs: dict[tuple, tuple] = {}
    for doc in raw_docs:
        for row in doc["rows"]:
            spec = (row["possible"], row["leak_pass"] is None)
            _require(specs.setdefault((row["suite"], row["case_id"]), spec) == spec, row["suite"],
                     "a case is scored differently between rows")


def _samples(raw_docs: list[dict]) -> dict[tuple[str, str], list[Sample]]:
    """Group rows by suite and model. No pair may come from two files."""
    groups: dict[tuple[str, str], list[Sample]] = {}
    for doc in raw_docs:
        pairs = {(suite, model) for suite in doc["suites"] for model in doc["models"]}
        _require(pairs.isdisjoint(groups), "raw files", "a model and suite appear in more than one file")
        groups.update({pair: [] for pair in pairs})
        for row in doc["rows"]:
            result = {name: row["result"][name] for name in
                      ("ok", "http_status", "latency_ms", "input_tokens", "output_tokens", "bare_json")}
            scored = {name: row[name] for name in ("schema_valid", "earned", "possible", "leak_pass")}
            groups[row["suite"], row["model"]].append(Sample(**result, **scored))
    return groups


def _model_entry(model: Model, results: dict) -> dict:
    price = model.pricing
    return {
        "id": model.id, "label": model.label, "provider": model.provider,
        "api_model": model.api_model, "protocol": model.protocol,
        "input_usd_per_1m": price.input_usd_per_1m if price else None,
        "output_usd_per_1m": price.output_usd_per_1m if price else None,
        "pricing_as_of": price.as_of if price else None,
        "results": results,
    }


def build_board(raw_docs: list[dict], catalog: Mapping[str, Model], *,
                threshold: float = DEFAULT_THRESHOLD, generated_at: str | None = None) -> dict:
    """Check and aggregate raw documents. [] gives the empty board: no suites, no models, null time."""
    _require(type(threshold) in (int, float) and 0 <= threshold <= 100, "threshold", "must be between 0 and 100")
    _check_documents(raw_docs)
    _check_settings(raw_docs, catalog)
    suites = _merge_suites(raw_docs)
    _check_same_spec(raw_docs)
    groups = _samples(raw_docs)
    tables = {}
    for suite_id in SUITES:
        rows = {model: aggregate(samples, catalog[model].pricing)
                for (suite, model), samples in groups.items() if suite == suite_id}
        tables[suite_id] = with_flags(rows, threshold)
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at if raw_docs else None,
        "harness_version": HARNESS_VERSION,
        "accuracy_threshold_pct": threshold,
        "suites": suites,
        "models": [
            _model_entry(catalog[model], {suite_id: tables[suite_id].get(model) for suite_id in SUITES})
            for model in sorted({model for _, model in groups})
        ],
    }


def collect_corpus(raw_docs: list[dict]) -> Corpus:
    """Every prompt, input and raw model text. PublishError if any row's case text is missing."""
    _check_documents(raw_docs)
    cases = [case for doc in raw_docs for entry in doc["suites"].values() for case in entry["cases"]]
    outputs: dict[str, None] = {}
    for doc in raw_docs:
        for row in doc["rows"]:
            result = row["result"]
            # error_detail can quote a response body that the harness could not read, and the text of
            # an answer may spell its strings with JSON escapes.
            texts = (result["text"], result["error_detail"], *string_leaves(result["answer"]))
            outputs.update(dict.fromkeys(text for text in texts if text))
    return Corpus(prompts=tuple(dict.fromkeys(case["system_prompt"] for case in cases)),
                  inputs=tuple(dict.fromkeys(case["input"] for case in cases)), outputs=tuple(outputs))


# ---- markdown ----

def _decimals(places: int) -> Callable[[object], str]:
    return lambda value: "-" if value is None else f"{value:.{places}f}"


def _plain(value: object) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    return "-" if value is None else str(value)


_COLUMNS: tuple[tuple[str, str, Callable[[object], str]], ...] = (
    ("Accuracy %", "accuracy_pct", _decimals(2)),
    ("p50 ms", "p50_ms", _plain),
    ("avg ms", "avg_ms", _plain),
    ("p95 ms", "p95_ms", _plain),
    ("USD per 1k", "usd_per_1k_requests", _decimals(6)),
    ("Estimated", "cost_estimated", _plain),
    ("Usage missing", "usage_missing", _plain),
    ("Requests", "requests", _plain),
    ("Successes", "successes", _plain),
    ("Error rate", "error_rate", _decimals(4)),
    ("Valid schema", "schema_valid_rate", _decimals(4)),
    ("Bare JSON", "bare_json_rate", _decimals(4)),
    ("Leak gate", "leak_prevention_pass", _plain),
    ("Threshold", "meets_threshold", _plain),
    ("Pareto", "pareto_optimal", _plain),
)
_PRICE_COLUMNS = (("Input USD", "input_usd_per_1m"), ("Output USD", "output_usd_per_1m"), ("Priced", "pricing_as_of"))


# Wording of every rendered board. If a word is missing here, an input equal to it blocks the export.
_FIXED_TEXT = ("Parse leaderboard", "Generated", "Harness version", "Accuracy threshold", "List prices: per 1M tokens",
               "Cases", "Rounds", "Digest", "Model", *(name for name, _, _ in _COLUMNS),
               *(name for name, _ in _PRICE_COLUMNS))


def _table(suite_id: str, models: list[dict]) -> list[str]:
    names = ["Model", "ID", *(name for name, _, _ in _COLUMNS), *(name for name, _ in _PRICE_COLUMNS)]
    lines = [f"| {' | '.join(names)} |", f"| {' | '.join(['---'] * len(names))} |"]
    for model in models:
        row = model["results"][suite_id]
        if row is not None:
            cells = [model["label"], model["id"], *(show(row[key]) for _, key, show in _COLUMNS),
                     *(_plain(model[key]) for _, key in _PRICE_COLUMNS)]
            lines.append(f"| {' | '.join(cells)} |")
    return lines


def render_markdown(board: dict) -> str:
    lines = ["# Parse leaderboard", ""]
    if not board["models"]:
        return "\n".join([*lines, "No live results yet.", ""])
    lines += [f"- Generated: {board['generated_at']}", f"- Harness version: {board['harness_version']}",
              f"- Accuracy threshold: {board['accuracy_threshold_pct']}%", "- List prices: per 1M tokens"]
    for suite in board["suites"]:
        lines += ["", f"## {suite['label']}", "",
                  f"Cases: {suite['case_count']}. Rounds: {suite['repeats']}. Digest: {suite['fixture_digest']}.", "",
                  *_table(suite["id"], board["models"])]
    return "\n".join([*lines, ""])


# ---- files ----

def _write_scratch(target: Path, data: bytes) -> Path:
    descriptor, name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
            os.fchmod(file.fileno(), 0o644)  # mkstemp makes it private, but the board is public
    except BaseException:
        os.unlink(name)
        raise
    return Path(name)


@contextlib.contextmanager
def _lock(folder: Path) -> Iterator[None]:
    """One publisher at a time, so that both files always come from the same run."""
    folder.mkdir(exist_ok=True)
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def _replace_all(contents: dict[Path, bytes]) -> None:
    """Replace every file or none: a failure half way puts the old bytes back."""
    old = {path: path.read_bytes() if path.exists() else None for path in contents}
    scratch: dict[Path, Path] = {}
    replaced: list[Path] = []
    try:
        for path, data in contents.items():
            scratch[path] = _write_scratch(path, data)
        for path, temporary in scratch.items():
            os.replace(temporary, path)
            replaced.append(path)
    except BaseException:
        for path in replaced:
            if old[path] is None:
                path.unlink()
            else:
                path.write_bytes(old[path])
        raise
    finally:
        for temporary in scratch.values():
            temporary.unlink(missing_ok=True)


def _read_raw(path: Path, number: int) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raise PublishError(f"raw file {number}: cannot be read") from None
    except (ValueError, RecursionError):
        raise PublishError(f"raw file {number}: is not valid UTF-8 JSON") from None


def _loaded_secrets(root: Path) -> list[str]:
    return list(keystore.load_keys(root).values()) if os.path.lexists(root / keystore.KEY_FILE) else []


def _publish(args: argparse.Namespace, root: Path, now: Callable[[], datetime]) -> None:
    catalog = load_catalog(root / "benchmarks" / "models.json")
    secrets = _loaded_secrets(root)
    raw_docs = [_read_raw(root / path, number) for number, path in enumerate(args.raw, start=1)]
    threshold = DEFAULT_THRESHOLD if args.accuracy_threshold is None else args.accuracy_threshold
    generated_at = now().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    board = build_board(raw_docs, catalog, threshold=threshold, generated_at=generated_at)
    markdown = render_markdown(board)
    validate(board, markdown, catalog=catalog, corpus=collect_corpus(raw_docs), secrets=secrets,
             fixed_text=_FIXED_TEXT)
    with _lock((root / BOARD_JSON).parent):
        _replace_all({root / BOARD_JSON: dump_board(board).encode("ascii"),
                      root / BOARD_MARKDOWN: markdown.encode("ascii")})
    print(f"wrote {BOARD_JSON} and {BOARD_MARKDOWN}")


def _check_published(root: Path) -> None:
    catalog = load_catalog(root / "benchmarks" / "models.json")
    secrets = _loaded_secrets(root)
    try:
        text = (root / BOARD_JSON).read_bytes().decode("utf-8")
        markdown = (root / BOARD_MARKDOWN).read_bytes().decode("utf-8")
        board = json.loads(text)
    except OSError:
        raise PublishError("the published board cannot be read") from None
    except (ValueError, RecursionError):
        raise PublishError("the published board is not valid UTF-8 text and JSON") from None
    validate(board, markdown, catalog=catalog, corpus=None, secrets=secrets)
    # Parsing drops repeated keys, so the text on disk could hold more than what was just validated.
    _require(text == dump_board(board), BOARD_JSON, "was edited by hand; publish it again")
    _require(markdown == render_markdown(board), BOARD_MARKDOWN, "does not match the JSON; publish it again")
    print("the published board is valid")


def _threshold(text: str) -> float:
    value = float(text)
    if not math.isfinite(value) or not 0 <= value <= 100:
        raise argparse.ArgumentTypeError("must be between 0 and 100")
    return value


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python3 -m benchmarks.publish", description="Publish the parse board.")
    parser.add_argument("raw", nargs="*", metavar="RAW.json", help="complete raw result files")
    parser.add_argument("--check", action="store_true", help="validate the committed board and stop")
    parser.add_argument("--accuracy-threshold", type=_threshold, metavar="PCT", help=f"default {DEFAULT_THRESHOLD}")
    args = parser.parse_args(argv)
    if args.check and (args.raw or args.accuracy_threshold is not None):
        parser.error("--check takes no raw files and no threshold")
    if not args.check and not args.raw:
        parser.error("name at least one raw result file, or use --check")
    return args


def main(argv: list[str] | None = None, *, root: Path = ROOT,
         now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> int:
    """0: board written, or --check passed. 1: refused or invalid, nothing written. 2: usage error.

    Reads root/benchmarks/models.json; relative raw paths also start at root. If
    root/secrets/api_keys.env exists, its values are scanned for too, and a failing key guard
    refuses the export. Reasons go to stderr.
    """
    try:
        args = _parse_args(argv)
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else 0
    try:
        if args.check:
            _check_published(Path(root))
        else:
            _publish(args, Path(root), now)
    except (PublishError, CatalogError, keystore.KeystoreError, SanitizationError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"refused: the board cannot be written: {error.strerror or type(error).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
