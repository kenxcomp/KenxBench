"""Fail-closed validator for the published board. Rules: DESIGN.md, Validator."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping

from benchmarks.catalog import Model

# shape: keys, types, ranges. provenance: a string from nowhere allowed. flags: Pareto or threshold
# not reproducible. The rest are content scan rules.
RULES = ("shape", "provenance", "flags", "non_ascii", "secret", "network", "path", "corpus")


class SanitizationError(Exception):
    """violations: (rule, where) pairs, where is a JSON path such as "$.models[0].label",
    "json" or "markdown". Neither str() nor violations contains the offending text."""

    def __init__(self, violations: list[tuple[str, str]]):
        self.violations = violations
        super().__init__("; ".join(f"{rule} at {where}" for rule, where in violations))


@dataclass(frozen=True)
class Corpus:
    """Private text that must not surface."""
    prompts: tuple[str, ...] = field(default=(), repr=False)
    inputs: tuple[str, ...] = field(default=(), repr=False)
    outputs: tuple[str, ...] = field(default=(), repr=False)


def dump_board(board: dict) -> str:
    """The exact text written to leaderboard.json: 2-space indent, trailing newline, no NaN."""
    return ""


def validate(board: object, markdown: str, *, catalog: Mapping[str, Model],
             corpus: Corpus | None, secrets: Iterable[str]) -> None:
    """Raise SanitizationError unless both layers pass. corpus=None is for --check only."""
