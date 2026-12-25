"""The two products as interchangeable suites. Rules: DESIGN.md, Fixtures and suites."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Callable

from kenledger_parse import fixtures as kenledger_fixtures
from kenledger_parse import scoring as kenledger_scoring
from kenotex_parse import fixtures as kenotex_fixtures
from kenotex_parse import scoring as kenotex_scoring


class SuiteError(ValueError):
    """Cases do not follow the protocol. The message never quotes case text."""


@dataclass(frozen=True)
class Suite:
    id: str
    label: str
    default_path: str
    dump_test: str
    loader: Callable[[str, str], list]
    score: Callable[[object, dict, str], tuple]  # (answer, expected, case_id) -> (earned, max, issues)
    is_valid_answer: Callable[[object], bool]
    # (expected, answer or None) -> None if not a leak case, else whether the answer was non-empty
    leak_pass: Callable[[dict, object], "bool | None"]
    # (answer or None, expected) -> (passed, total) per metrics.CHECK_GROUPS, or None if the suite has no groups
    diagnose: Callable[[object, dict], dict] | None


def _is_valid_envelope(answer: object) -> bool:
    if not isinstance(answer, dict) or not isinstance(answer.get("tasks"), list):
        return False
    return all(isinstance(task, dict) for task in answer["tasks"])


def _kenotex_leak_pass(expected: dict, answer: object) -> bool | None:
    if not expected.get("must_not_empty"):
        return None
    return _is_valid_envelope(answer) and bool(answer["tasks"])


def _kenledger_leak_pass(expected: dict, answer: object) -> bool | None:
    return None  # no KenLedger expectation key marks a leak case


# Keys are exactly "kenotex_parse" and "kenledger_parse"; labels "Kenotex parse" and "KenLedger parse".
SUITES: dict[str, Suite] = {
    "kenotex_parse": Suite(
        id="kenotex_parse",
        label="Kenotex parse",
        default_path=kenotex_fixtures.PARSE[0],
        dump_test=kenotex_fixtures.PARSE[1],
        loader=kenotex_fixtures.load_cases,
        score=kenotex_scoring.score_case,
        is_valid_answer=_is_valid_envelope,
        leak_pass=_kenotex_leak_pass,
        diagnose=None,
    ),
    "kenledger_parse": Suite(
        id="kenledger_parse",
        label="KenLedger parse",
        default_path=kenledger_fixtures.PARSE[0],
        dump_test=kenledger_fixtures.PARSE[1],
        loader=kenledger_fixtures.load_cases,
        score=kenledger_scoring.score_case,
        is_valid_answer=kenledger_scoring.is_valid_draft,
        leak_pass=_kenledger_leak_pass,
        diagnose=kenledger_scoring.diagnose,
    ),
}


def _read(suite: Suite, path: str) -> object:
    try:
        return suite.loader(path, suite.dump_test)
    except kenledger_fixtures.FixtureError as error:  # its messages are safe to repeat
        raise SuiteError(f"{suite.id}: {error}") from None
    except (ValueError, RecursionError):
        raise SuiteError(f"{suite.id}: the fixture file is not valid UTF-8 JSON") from None
    except OSError:
        raise SuiteError(f"{suite.id}: the fixture file cannot be read") from None


def _check_case(suite: Suite, case: object, where: str) -> None:
    if not isinstance(case, dict):
        raise SuiteError(f"{where}: not an object")
    for name in ("id", "system_prompt", "input"):
        value = case.get(name)
        # A blank text could not be checked against the board later, so refuse before paying for calls.
        if not isinstance(value, str) or not value.strip():
            raise SuiteError(f"{where}: {name} must be a non-blank string")
    if not isinstance(case.get("expected"), dict) or not case["expected"]:
        raise SuiteError(f"{where}: expected must be a non-empty object")
    try:
        points = max_score(suite, case)
    except Exception:  # an expectation the scorer cannot read; its own error could quote it
        raise SuiteError(f"{where}: the scorer cannot read expected") from None
    if not points > 0:
        raise SuiteError(f"{where}: expected declares nothing the scorer checks")


def load_cases(suite: Suite, path: str | None = None) -> list[dict]:
    """Load from path or the default, then validate the shared protocol (SuiteError)."""
    cases = _read(suite, suite.default_path if path is None else path)
    if not isinstance(cases, list) or not cases:
        raise SuiteError(f"{suite.id}: the fixture file must hold a non-empty list of cases")
    seen: set[str] = set()
    for number, case in enumerate(cases, start=1):
        where = f"{suite.id} case {number}"
        _check_case(suite, case, where)
        if case["id"] in seen:
            raise SuiteError(f"{where}: duplicate id")
        seen.add(case["id"])
    return cases


def max_score(suite: Suite, case: dict) -> float:
    """Points a case is worth. Depends only on its expected spec."""
    # The Kenotex scorer raises the maximum to 1 for an answer without `tasks`, which would hide a
    # spec worth nothing. An empty envelope avoids that, and KenLedger ignores the field.
    return suite.score({"tasks": []}, case["expected"], case["id"])[1]


def fixture_digest(cases: list[dict]) -> str:
    """First 12 hex digits of SHA-256 over the cases as canonical JSON (sorted keys, UTF-8)."""
    text = json.dumps(cases, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:12]
