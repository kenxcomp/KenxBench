"""Field-level scorer for KenLedger bookkeeping drafts. Rules: benchmarks/DESIGN.md."""
from __future__ import annotations

EXPECTATION_KEYS = frozenset({
    "intent", "intent_in", "kind", "amount", "amount_null", "currency",
    "category_index", "category_index_null", "date", "date_null",
    "note_contains", "installment_periods", "must_be_valid_object",
})


def is_valid_draft(draft: object) -> bool:
    """The structural check: object, non-empty string intent, right JSON type per known field."""
    return False


def score_case(draft: object, expected: dict, case_id: str) -> tuple[float, float, list[str]]:
    """Return (earned, max, issues), one point per declared key. Never raises on a bad draft."""
    return 0.0, 0.0, []
