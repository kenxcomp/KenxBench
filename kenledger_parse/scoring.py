"""Field-level scorer for KenLedger bookkeeping drafts. Rules: benchmarks/DESIGN.md."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Iterable

from kenledger_parse.wire import (
    REPLACEMENT_FIELDS, TARGET_FIELDS, has_field_types, is_bool, is_integer, is_number, is_text, purity_issue,
)

_FIELD_TYPES = {
    **dict.fromkeys((
        "kind", "currency", "dateISO", "note", "bookName", "initialAccountName", "initialAccountKind",
        "targetKind", "targetName", "targetCurrency", "sourceBookName", "sourceAccountName",
        "destinationBookName", "destinationAccountName", "accountName", "accountKind", "paymentMethod",
    ), is_text),
    **dict.fromkeys(("amount", "initialBalance", "balance", "creditLimit"), is_number),
    **dict.fromkeys(("categoryIndex", "periods", "statementDay", "dueDay"), is_integer),
    **dict.fromkeys(("initialIsDebt", "isDebt"), is_bool),
}


def _has_intent(draft: dict) -> bool:
    intent = draft.get("intent")
    return isinstance(intent, str) and bool(intent.strip())


def _are_entries(value: object) -> bool:
    return isinstance(value, list) and all(
        isinstance(entry, dict) and has_field_types(entry, REPLACEMENT_FIELDS) for entry in value)


def _has_nested_structure(draft: dict) -> bool:
    if draft["intent"] == "split_replace":
        target = draft.get("target")
        return (isinstance(target, dict) and has_field_types(target, TARGET_FIELDS)
                and _are_entries(draft.get("replacements")))
    return draft["intent"] != "multi_record" or _are_entries(draft.get("records"))


def is_valid_draft(draft: object) -> bool:
    """The structural check: object, non-empty string intent, right JSON type per known field."""
    if not isinstance(draft, dict) or not _has_intent(draft):
        return False
    # The *_null expectations treat null as "not stated", so null counts as absent here too.
    return has_field_types(draft, _FIELD_TYPES) and _has_nested_structure(draft)


def _decimal(value: object) -> Decimal | None:
    try:
        # repr gives the shortest decimal for a float, so 12.3 compares as 12.3 and not its binary value.
        return Decimal(repr(value) if isinstance(value, float) else value)
    except (InvalidOperation, TypeError, ValueError):
        return None


def _amount_equals(actual: object, expected: object) -> bool:
    return is_number(actual) and _decimal(actual) == _decimal(expected)


def _integer_equals(actual: object, expected: object) -> bool:
    return is_integer(actual) and is_integer(expected) and actual == expected


def _integer_in(actual: object, allowed: list) -> bool:
    return any(_integer_equals(actual, item) for item in allowed)


def _bool_equals(actual: object, expected: object) -> bool:
    return is_bool(actual) and actual is expected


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
    "category_index_in": ("categoryIndex", _integer_in),
    "book_name": ("bookName", _text_equals),
    "initial_account_name": ("initialAccountName", _text_equals),
    "initial_account_kind": ("initialAccountKind", _text_equals),
    "initial_balance": ("initialBalance", _amount_equals),
    "initial_is_debt": ("initialIsDebt", _bool_equals),
    "target_kind": ("targetKind", _text_equals),
    "target_name": ("targetName", _text_equals),
    "target_currency": ("targetCurrency", _text_equals),
    "source_book_name": ("sourceBookName", _text_equals),
    "source_account_name": ("sourceAccountName", _text_equals),
    "destination_book_name": ("destinationBookName", _text_equals),
    "destination_account_name": ("destinationAccountName", _text_equals),
    "account_name": ("accountName", _text_equals),
    "account_kind": ("accountKind", _text_equals),
    "balance": ("balance", _amount_equals),
    "is_debt": ("isDebt", _bool_equals),
    "credit_limit": ("creditLimit", _amount_equals),
    "statement_day": ("statementDay", _integer_equals),
    "due_day": ("dueDay", _integer_equals),
    "payment_method": ("paymentMethod", _text_equals),
}
# expectation key -> draft field that must be absent or null
_NULL_CHECKS = {
    "amount_null": "amount",
    "category_index_null": "categoryIndex",
    "date_null": "dateISO",
    "currency_null": "currency",
    "book_name_null": "bookName",
    "initial_account_name_null": "initialAccountName",
    "initial_account_kind_null": "initialAccountKind",
    "initial_balance_null": "initialBalance",
    "initial_is_debt_null": "initialIsDebt",
    "target_currency_null": "targetCurrency",
}
# The same two tables for the target of a split_replace, which must be an object
_TARGET_CHECKS = {
    "split_target_date": ("dateISO", _text_equals),
    "split_target_note_contains": ("note", _note_contains),
    "split_target_kind": ("kind", _text_equals),
    "split_target_category_index_in": ("categoryIndex", _integer_in),
}
_TARGET_NULL_CHECKS = {"split_target_amount_null": "amount"}
# The same two tables for one entry of a list, as the specs of replacements_match and records_match state it
_ITEM_CHECKS = {key: _VALUE_CHECKS[key] for key in (
    "kind", "amount", "note_contains", "category_index_in", "date", "payment_method")}
_ITEM_NULL_CHECKS = {"date_null": "dateISO", "payment_method_null": "paymentMethod"}
ITEM_KEYS = frozenset({*_ITEM_CHECKS, *_ITEM_NULL_CHECKS})


def _fits(entry: object, spec: dict) -> bool:
    if not isinstance(entry, dict) or not ITEM_KEYS.issuperset(spec):
        return False
    return all(entry.get(_ITEM_NULL_CHECKS[key]) is None if key in _ITEM_NULL_CHECKS
               else _ITEM_CHECKS[key][1](entry.get(_ITEM_CHECKS[key][0]), value) for key, value in spec.items())


def _count_equals(actual: object, expected: object) -> bool:
    return isinstance(actual, list) and _integer_equals(len(actual), expected)


def _entries_match(actual: object, specs: list) -> bool:
    """Whether every spec can have a fitting entry of its own, in any order.

    Augmenting paths: a spec may take an entry from another spec that can move on. Taking the first
    free entry would refuse valid answers, and trying every order is exponential.
    """
    if not isinstance(actual, list) or len(actual) != len(specs):
        return False
    fitting = [[index for index, entry in enumerate(actual) if _fits(entry, spec)] for spec in specs]
    entry_of: dict[int, int] = {}  # spec -> entry
    spec_of: dict[int, int] = {}  # entry -> spec
    for start in range(len(specs)):
        reached_from: dict[int, int] = {}  # entry -> spec that wants it
        queue, free = [start], None
        for spec in queue:  # grows while a wanted entry is taken; a loop, so a long path cannot exhaust the stack
            for entry in fitting[spec]:
                if entry not in reached_from:
                    reached_from[entry] = spec
                    if entry not in spec_of:
                        free = entry
                        break
                    queue.append(spec_of[entry])
            if free is not None:
                break
        if free is None:
            return False
        while free is not None:  # hand the entries over along the path, back to the start
            spec = spec_of[free] = reached_from[free]
            previous = entry_of.get(spec)
            entry_of[spec], free = free, previous
    return True


_LIST_CHECKS = {
    "replacements_count": ("replacements", _count_equals),
    "replacements_match": ("replacements", _entries_match),
    "records_count": ("records", _count_equals),
    "records_match": ("records", _entries_match),
}
_ALL_VALUE_CHECKS = {**_VALUE_CHECKS, **_TARGET_CHECKS, **_LIST_CHECKS}
_ALL_NULL_CHECKS = {**_NULL_CHECKS, **_TARGET_NULL_CHECKS}


def _forbidden_issue(draft: dict, forbidden: list) -> str | None:
    if not _has_intent(draft):
        return "needs a non-empty intent"
    return "holds a forbidden key" if any(key in draft for key in forbidden) else None


def _allowed_issue(draft: dict, allowed: list) -> str | None:
    if not _has_intent(draft):
        return "needs a non-empty intent"
    return None if all(key in allowed for key in draft) else "holds a key that is not allowed"


# Checks of the whole answer: a key counts as present even when its value is null.
_STRICT_CHECKS = {
    "forbid_keys": _forbidden_issue,
    "allowed_keys": _allowed_issue,
    "strict_intent_schema": lambda draft, _: purity_issue(draft),
}
EXPECTATION_KEYS = frozenset({*_ALL_VALUE_CHECKS, *_ALL_NULL_CHECKS, *_STRICT_CHECKS, "must_be_valid_object"})
_INTENT_CHECKS = frozenset({"intent", "intent_in"})


def _show(value: object) -> str:
    try:
        return repr(value)[:80]
    except (ValueError, RecursionError):  # an integer too long to print, or nesting too deep
        return f"<{type(value).__name__}>"


def _check(draft: dict, key: str, expected: object) -> str | None:
    """Return None if the check passes, else the issue."""
    if key == "must_be_valid_object":
        return None if is_valid_draft(draft) else "must_be_valid_object violated"
    if key in _STRICT_CHECKS:
        issue = _STRICT_CHECKS[key](draft, expected)
        return None if issue is None else f"{key} violated: {issue}"
    record = draft
    if key in _TARGET_CHECKS or key in _TARGET_NULL_CHECKS:
        record = draft.get("target")
        if not isinstance(record, dict):
            return f"{key} violated: needs a target object"
    if key in _ALL_NULL_CHECKS:
        actual = record.get(_ALL_NULL_CHECKS[key])
        if actual is None and _has_intent(draft):
            return None
        return f"{key} violated: got={_show(actual)} (needs a non-empty intent)"
    if key in _ALL_VALUE_CHECKS:
        field, passes = _ALL_VALUE_CHECKS[key]
        actual = record.get(field)
        return None if passes(actual, expected) else f"{key} expected={_show(expected)} got={_show(actual)}"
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
    passed = {key: isinstance(draft, dict) and _check(draft, key, value) is None for key, value in expected.items()}

    def count(keys: Iterable[str]) -> tuple[int, int]:
        declared = [passed[key] for key in keys if key in passed]
        return sum(declared), len(declared)

    strict = [passed[key] for key in _STRICT_CHECKS if key in passed]
    return {
        "intent": count(_INTENT_CHECKS),
        "field": count((_ALL_VALUE_CHECKS.keys() - _INTENT_CHECKS) | _ALL_NULL_CHECKS.keys()),
        "null_guard": count(_ALL_NULL_CHECKS),
        # One per request, so that a case declaring three strict keys does not weigh three times.
        "strict_schema": (int(bool(strict) and all(strict)), int(bool(strict))),
    }
