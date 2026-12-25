"""Which wire keys each KenLedger intent may use, and the purity check. Rules: benchmarks/DESIGN.md."""
from __future__ import annotations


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
}
_NEED_ACCOUNT_NAME = ("initialAccountKind", "initialBalance", "initialIsDebt")


def purity_issue(draft: dict) -> str | None:
    """Return None if the answer follows the schema of the intent it declares, else the first broken rule."""
    intent = draft.get("intent")
    if not isinstance(intent, str) or intent not in INTENT_KEYS:
        return "declares no known intent"
    # Presence counts, not the value: a key of another intent is impure even when it is null.
    if any(key not in INTENT_KEYS[intent] for key in draft):
        return f"holds a key outside the schema of {intent}"
    if intent == "book_create":
        name = draft.get("initialAccountName")
        if not (isinstance(name, str) and name.strip()) and any(key in draft for key in _NEED_ACCOUNT_NAME):
            return "describes an initial account without naming it"
        if draft.get("initialIsDebt") is True and draft.get("initialAccountKind") == "asset":
            return "marks an asset account as debt"
    return None
