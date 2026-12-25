"""Field-level scorer for KenLedger bookkeeping drafts. Rules: benchmarks/DESIGN.md."""
from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation

EXPECTATION_KEYS = frozenset({
    "intent", "intent_in", "kind", "amount", "amount_null", "currency",
    "category_index", "category_index_null", "date", "date_null",
    "note_contains", "installment_periods", "must_be_valid_object",
})


def _is_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return _is_integer(value) or (isinstance(value, float) and math.isfinite(value))


def _is_text(value: object) -> bool:
    return isinstance(value, str)


_FIELD_TYPES = {
    "kind": _is_text,
    "amount": _is_number,
    "currency": _is_text,
    "categoryIndex": _is_integer,
    "dateISO": _is_text,
    "note": _is_text,
    "periods": _is_integer,
}


def _has_intent(draft: dict) -> bool:
    intent = draft.get("intent")
    return isinstance(intent, str) and bool(intent.strip())


def is_valid_draft(draft: object) -> bool:
    """The structural check: object, non-empty string intent, right JSON type per known field."""
    if not isinstance(draft, dict) or not _has_intent(draft):
        return False
    # The *_null expectations treat null as "not stated", so null counts as absent here too.
    return all(draft.get(name) is None or has_type(draft[name]) for name, has_type in _FIELD_TYPES.items())


def _decimal(value: object) -> Decimal | None:
    try:
        # repr gives the shortest decimal for a float, so 12.3 compares as 12.3 and not its binary value.
        return Decimal(repr(value) if isinstance(value, float) else value)
    except (InvalidOperation, TypeError, ValueError):
        return None


def _amount_equals(actual: object, expected: object) -> bool:
    return _is_number(actual) and _decimal(actual) == _decimal(expected)


def _integer_equals(actual: object, expected: object) -> bool:
    return _is_integer(actual) and _is_integer(expected) and actual == expected


def _text_equals(actual: object, expected: object) -> bool:
    return isinstance(actual, str) and actual == expected


def _note_contains(actual: object, expected: object) -> bool:
    wanted = [expected] if isinstance(expected, str) else expected
    return isinstance(actual, str) and all(part.casefold() in actual.casefold() for part in wanted)


# expectation key -> (draft field, comparison)
_VALUE_CHECKS = {
    "intent": ("intent", _text_equals),
    "intent_in": ("intent", lambda actual, allowed: isinstance(actual, str) and actual in allowed),
    "kind": ("kind", _text_equals),
    "amount": ("amount", _amount_equals),
    "currency": ("currency", _text_equals),
    "category_index": ("categoryIndex", _integer_equals),
    "date": ("dateISO", _text_equals),
    "note_contains": ("note", _note_contains),
    "installment_periods": ("periods", _integer_equals),
}
_NULL_CHECKS = {"amount_null": "amount", "category_index_null": "categoryIndex", "date_null": "dateISO"}


def _check(draft: dict, key: str, expected: object) -> str | None:
    """Return None if the check passes, else the issue."""
    if key == "must_be_valid_object":
        return None if is_valid_draft(draft) else "must_be_valid_object violated"
    if key in _NULL_CHECKS:
        actual = draft.get(_NULL_CHECKS[key])
        if actual is None and _has_intent(draft):
            return None
        return f"{key} violated: got={actual!r:.80} (needs a non-empty intent)"
    if key in _VALUE_CHECKS:
        field, passes = _VALUE_CHECKS[key]
        actual = draft.get(field)
        return None if passes(actual, expected) else f"{key} expected={expected!r:.80} got={actual!r:.80}"
    return f"unknown expectation key {key!r:.40}"


def score_case(draft: object, expected: dict, case_id: str) -> tuple[float, float, list[str]]:
    """Return (earned, max, issues), one point per declared key. Never raises on a bad draft."""
    total = float(len(expected))
    if not isinstance(draft, dict):
        return 0.0, total, [f"answer is not an object (got {type(draft).__name__})"]
    results = [_check(draft, key, value) for key, value in expected.items()]
    issues = [issue for issue in results if issue is not None]
    return total - len(issues), total, issues


def diagnose(draft: object, expected: dict) -> dict[str, tuple[int, int]]:
    """Return (passed, total) per check group. A draft that is not an object passes nothing."""
    return {"intent": (0, 0), "field": (0, 0), "null_guard": (0, 0), "strict_schema": (0, 0)}
