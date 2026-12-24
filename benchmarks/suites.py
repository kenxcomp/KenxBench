"""The two products as interchangeable suites. Rules: DESIGN.md, Fixtures and suites."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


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


# Keys are exactly "kenotex_parse" and "kenledger_parse"; labels "Kenotex parse" and "KenLedger parse".
SUITES: dict[str, Suite] = {}


def load_cases(suite: Suite, path: str | None = None) -> list[dict]:
    """Load from path or the default, then validate the shared protocol (SuiteError)."""
    return []


def max_score(suite: Suite, case: dict) -> float:
    """Points a case is worth. Depends only on its expected spec."""
    return 0.0


def fixture_digest(cases: list[dict]) -> str:
    """First 12 hex digits of SHA-256 over the cases as canonical JSON (sorted keys, UTF-8)."""
    return ""
