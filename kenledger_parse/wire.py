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
TARGET_FIELDS = {"amount": is_number, "categoryIndex": is_integer,
                 **dict.fromkeys(("kind", "note", "dateISO", "paymentMethod"), is_text)}
REPLACEMENT_FIELDS = dict(TARGET_FIELDS)
_REPLACEMENT_KINDS = ("expense", "income", "transfer")
_NEED_ACCOUNT_NAME = ("initialAccountKind", "initialBalance", "initialIsDebt")


def has_field_types(record: dict, fields: dict) -> bool:
    """Whether every listed field is absent, null or of its type."""
    return all(record.get(name) is None or has_type(record[name]) for name, has_type in fields.items())


def _split_issue(target: object, replacements: object) -> str | None:
    if not isinstance(target, dict):
        return "needs a target object"
    if any(key not in TARGET_FIELDS for key in target):
        return "holds a key outside the schema of target"
    if all(value is None for value in target.values()):
        return "states nothing about the target"
    if not has_field_types(target, TARGET_FIELDS):
        return "holds a target field of the wrong type"
    if not isinstance(replacements, list) or not 2 <= len(replacements) <= 10:
        return "needs a list of 2 to 10 replacements"
    for entry in replacements:
        if not isinstance(entry, dict):
            return "holds a replacement that is not an object"
        if any(key not in REPLACEMENT_FIELDS for key in entry):
            return "holds a key outside the schema of a replacement"
        if not has_field_types(entry, REPLACEMENT_FIELDS):
            return "holds a replacement field of the wrong type"
        if entry.get("amount") is None or entry["amount"] <= 0:
            return "holds a replacement without a positive amount"
        if entry.get("kind") not in _REPLACEMENT_KINDS:
            return "holds a replacement without a known kind"
    return None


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
        return "is not implemented"
    if intent == "book_create":
        name = draft.get("initialAccountName")
        if not (isinstance(name, str) and name.strip()) and any(key in draft for key in _NEED_ACCOUNT_NAME):
            return "describes an initial account without naming it"
        if draft.get("initialIsDebt") is True and draft.get("initialAccountKind") == "asset":
            return "marks an asset account as debt"
    return None
