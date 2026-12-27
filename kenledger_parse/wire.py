"""Which wire keys each KenLedger intent may use, and the purity check. Rules: benchmarks/DESIGN.md."""
from __future__ import annotations

import math


def is_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def is_number(value: object) -> bool:
    return is_integer(value) or (isinstance(value, float) and math.isfinite(value))


def is_text(value: object) -> bool:
    return isinstance(value, str)


def is_bool(value: object) -> bool:
    return isinstance(value, bool)


def _keys(names: str) -> frozenset[str]:
    return frozenset({"intent", *names.split()})


_RECORD = _keys("amount kind categoryIndex note dateISO paymentMethod suggestRecurring")
_WITH_PERIODS = _RECORD | {"periods"}
_ACCOUNT = _keys("accountName accountKind balance isDebt creditLimit statementDay dueDay currency note")

# declared intent -> every key its answer may hold, "intent" included
INTENT_KEYS: dict[str, frozenset[str]] = {
    "record": _RECORD,
    "cancel": _RECORD,
    "correct": _WITH_PERIODS,
    "installment": _WITH_PERIODS,
    "recurring": _keys("title amount currency cadence nextChargeDateISO anchorDay categoryIndex paymentMethod note"),
    "account_create": _ACCOUNT,
    "account_update": _ACCOUNT,
    "cross_book_transfer": _keys("amount currency dateISO note sourceBookName sourceAccountName "
                                 "destinationBookName destinationAccountName"),
    "compound_create_transfer": _keys("amount currency dateISO note sourceBookName sourceAccountName "
                                      "targetName targetKind targetCurrency initialAccountName"),
    "book_create": _keys("bookName currency initialAccountName initialAccountKind initialBalance initialIsDebt"),
    "split_replace": _keys("target replacements"),
    "multi_record": _keys("records"),
}
# Fields of the two nested parts of split_replace. They stay two names because the contract states them separately.
# An entry of multi_record has the fields of a replacement.
TARGET_FIELDS = {"amount": is_number, "categoryIndex": is_integer,
                 **dict.fromkeys(("kind", "note", "dateISO", "paymentMethod"), is_text)}
REPLACEMENT_FIELDS = dict(TARGET_FIELDS)
_ENTRY_KINDS = ("expense", "income", "transfer")
_NEED_ACCOUNT_NAME = ("initialAccountKind", "initialBalance", "initialIsDebt")


def has_field_types(record: dict, fields: dict) -> bool:
    """Whether every listed field is absent, null or of its type."""
    return all(record.get(name) is None or has_type(record[name]) for name, has_type in fields.items())


def _entries_issue(entries: object, noun: str) -> str | None:
    """The rules that the entry lists of split_replace and multi_record share. The noun is only for the issue."""
    if not isinstance(entries, list) or not 2 <= len(entries) <= 10:
        return f"needs a list of 2 to 10 {noun}s"
    for entry in entries:
        if not isinstance(entry, dict):
            return f"holds a {noun} that is not an object"
        if any(key not in REPLACEMENT_FIELDS for key in entry):
            return f"holds a key outside the schema of a {noun}"
        if not has_field_types(entry, REPLACEMENT_FIELDS):
            return f"holds a {noun} field of the wrong type"
        if entry.get("amount") is None or entry["amount"] <= 0:
            return f"holds a {noun} without a positive amount"
        if entry.get("kind") not in _ENTRY_KINDS:
            return f"holds a {noun} without a known kind"
    return None


def _split_issue(target: object, replacements: object) -> str | None:
    if not isinstance(target, dict):
        return "needs a target object"
    if any(key not in TARGET_FIELDS for key in target):
        return "holds a key outside the schema of target"
    if all(value is None for value in target.values()):
        return "states nothing about the target"
    if not has_field_types(target, TARGET_FIELDS):
        return "holds a target field of the wrong type"
    return _entries_issue(replacements, "replacement")


def _records_issue(records: object) -> str | None:
    issue = _entries_issue(records, "record")
    # Presence counts, as for the initial account of a book: a null category on a transfer is refused too.
    if issue is None and any(entry["kind"] == "transfer" and "categoryIndex" in entry for entry in records):
        return "holds a transfer record with a category"
    return issue


def purity_issue(draft: dict) -> str | None:
    """Return None if the answer follows the schema of the intent it declares, else the first broken rule."""
    intent = draft.get("intent")
    if not isinstance(intent, str) or intent not in INTENT_KEYS:
        return "declares no known intent"
    # Presence counts, not the value: a key of another intent is impure even when it is null.
    if any(key not in INTENT_KEYS[intent] for key in draft):
        return f"holds a key outside the schema of {intent}"
    if intent == "split_replace":
        return _split_issue(draft.get("target"), draft.get("replacements"))
    if intent == "multi_record":
        return _records_issue(draft.get("records"))
    if intent == "book_create":
        name = draft.get("initialAccountName")
        if not (isinstance(name, str) and name.strip()) and any(key in draft for key in _NEED_ACCOUNT_NAME):
            return "describes an initial account without naming it"
        if draft.get("initialIsDebt") is True and draft.get("initialAccountKind") == "asset":
            return "marks an asset account as debt"
    return None
