"""Which wire keys each KenLedger intent may use, and the purity check. Rules: benchmarks/DESIGN.md."""
from __future__ import annotations

# declared intent -> every key its answer may hold, "intent" included
INTENT_KEYS: dict[str, frozenset[str]] = {}


def purity_issue(draft: dict) -> str | None:
    """Return None if the answer follows the schema of the intent it declares, else the first broken rule."""
    return "not implemented"
