"""Local KenLedger fixture exports. They embed a private prompt and are never committed."""
from __future__ import annotations

import json
import math
import os
import re
import sys

from kenledger_parse.scoring import EXPECTATION_KEYS, ITEM_KEYS

# (default path, name of the server test that writes it)
PARSE = ("/tmp/kenledger_eval_fixtures.json", "dump_kenledger_eval_fixtures")

_FLAG_KEYS = frozenset({"must_be_valid_object", "strict_intent_schema",
                        *(key for key in EXPECTATION_KEYS | ITEM_KEYS if key.endswith("_null"))})
_BOOLEAN_KEYS = frozenset({"initial_is_debt", "is_debt"})
_INTEGER_KEYS = frozenset({"category_index", "installment_periods", "statement_day", "due_day"})
_MONEY_KEYS = frozenset({"amount", "initial_balance", "balance", "credit_limit"})


class FixtureError(ValueError):
    """The file exists but breaks the fixture protocol. The message never quotes case text."""


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value)


def _is_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_text_list(value: object) -> bool:
    return isinstance(value, list) and bool(value) and all(_is_text(item) for item in value)


def _is_usable_value(key: str, value: object) -> bool:
    """Refuse a value whose check could never pass, or could never fail."""
    if key in _FLAG_KEYS:
        return value is True
    if key in ("replacements_count", "records_count"):
        return _is_integer(value) and value >= 2
    if key in ("replacements_match", "records_match"):
        return isinstance(value, list) and bool(value) and all(map(_is_usable_spec, value))
    if key in _INTEGER_KEYS:
        return _is_integer(value)
    if key in _BOOLEAN_KEYS:
        return isinstance(value, bool)
    if key in _MONEY_KEYS:
        return _is_integer(value) or (isinstance(value, float) and math.isfinite(value))
    if key in ("category_index_in", "split_target_category_index_in"):
        return isinstance(value, list) and bool(value) and all(map(_is_integer, value))
    if key == "allowed_keys":  # every scorable answer has an intent, so a list without it always fails
        return _is_text_list(value) and "intent" in value
    if key == "forbid_keys":  # and a list with it could never pass either
        return _is_text_list(value) and "intent" not in value
    if key == "intent_in":
        return _is_text_list(value)
    if key in ("note_contains", "split_target_note_contains"):
        return _is_text(value) or _is_text_list(value)
    if key in ("date", "split_target_date"):
        return isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is not None
    return _is_text(value)


def _is_usable_spec(spec: object) -> bool:
    """One spec of replacements_match or records_match. A field stated both as a value and as null could never fit."""
    return (isinstance(spec, dict) and bool(spec) and ITEM_KEYS.issuperset(spec)
            and not any(f"{key}_null" in spec for key in spec)
            and all(_is_usable_value(key, value) for key, value in spec.items()))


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
