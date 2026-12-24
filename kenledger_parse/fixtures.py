"""Local KenLedger fixture exports. They embed a private prompt and are never committed."""
from __future__ import annotations

import json
import math
import os
import re
import sys

from kenledger_parse.scoring import EXPECTATION_KEYS

# (default path, name of the server test that writes it)
PARSE = ("/tmp/kenledger_eval_fixtures.json", "dump_kenledger_eval_fixtures")

_FLAG_KEYS = frozenset({"amount_null", "category_index_null", "date_null", "must_be_valid_object"})
_INTEGER_KEYS = frozenset({"category_index", "installment_periods"})


class FixtureError(ValueError):
    """The file exists but breaks the fixture protocol. The message never quotes case text."""


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value)


def _is_text_list(value: object) -> bool:
    return isinstance(value, list) and bool(value) and all(_is_text(item) for item in value)


def _is_usable_value(key: str, value: object) -> bool:
    """Refuse a value whose check could never pass, or could never fail."""
    if key in _FLAG_KEYS:
        return value is True
    if key in _INTEGER_KEYS:
        return isinstance(value, int) and not isinstance(value, bool)
    if key == "amount":
        return type(value) is int or (isinstance(value, float) and math.isfinite(value))
    if key == "intent_in":
        return _is_text_list(value)
    if key == "note_contains":
        return _is_text(value) or _is_text_list(value)
    if key == "date":
        return isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is not None
    return _is_text(value)


def _check_case(case: object, number: int, seen: set[str]) -> None:
    where = f"case {number}"
    if not isinstance(case, dict):
        raise FixtureError(f"{where}: not an object")
    if not _is_text(case.get("id")):
        raise FixtureError(f"{where}: id must be a non-empty string")
    if case["id"] in seen:
        raise FixtureError(f"{where}: duplicate id")
    seen.add(case["id"])
    for name in ("system_prompt", "input"):
        if not isinstance(case.get(name), str):
            raise FixtureError(f"{where}: {name} must be a string")
    expected = case.get("expected")
    if not isinstance(expected, dict) or not expected:
        raise FixtureError(f"{where}: expected must be a non-empty object")
    if not EXPECTATION_KEYS.issuperset(expected):
        raise FixtureError(f"{where}: unknown expectation key; the scorer knows {sorted(EXPECTATION_KEYS)}")
    for key, value in expected.items():
        if not _is_usable_value(key, value):
            raise FixtureError(f"{where}: expected.{key} has an unusable value")


def load_cases(path: str, dump_test: str) -> list[dict]:
    """Load and validate every case. A missing file exits with export instructions, as Kenotex does.

    Raises FixtureError for invalid JSON, a non-list or empty list, a duplicate or empty id, a
    non-string system_prompt or input, an empty expected, or an unknown expectation key.
    """
    if not os.path.exists(path):
        sys.exit(
            f"error: fixtures not found at {path}\n"
            f"  run in a kenox-server checkout:\n"
            f"    cargo test --quiet {dump_test} -- --ignored --nocapture"
        )
    try:
        with open(path, encoding="utf-8") as file:
            cases = json.load(file)
    except (ValueError, RecursionError):
        raise FixtureError("the fixture file is not valid UTF-8 JSON") from None
    if not isinstance(cases, list) or not cases:
        raise FixtureError("the fixture file must hold a non-empty list of cases")
    seen: set[str] = set()
    for number, case in enumerate(cases, start=1):
        _check_case(case, number, seen)
    return cases
