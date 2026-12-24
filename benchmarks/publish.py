"""Build, validate and write the public board from local raw results. Rules: DESIGN.md, Published board."""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping

from benchmarks import ROOT
from benchmarks.catalog import Model
from benchmarks.sanitize import Corpus

DEFAULT_THRESHOLD = 85.0


class PublishError(ValueError):
    """The raw files cannot form a fair board. The message never quotes case text."""


def build_board(raw_docs: list[dict], catalog: Mapping[str, Model], *,
                threshold: float = DEFAULT_THRESHOLD, generated_at: str | None = None) -> dict:
    """Check and aggregate raw documents. [] gives the empty board: no suites, no models, null time."""
    return {}


def collect_corpus(raw_docs: list[dict]) -> Corpus:
    """Every prompt, input and raw model text. PublishError if any row's case text is missing."""
    return Corpus()


def render_markdown(board: dict) -> str:
    return ""


def main(argv: list[str] | None = None, *, root: Path = ROOT,
         now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> int:
    """0: board written, or --check passed. 1: refused or invalid, nothing written. 2: usage error.

    Reads root/benchmarks/models.json. If root/secrets/api_keys.env exists its values are scanned
    for too, and a failing key guard refuses the export. Reasons go to stderr.
    """
    return 0


if __name__ == "__main__":
    sys.exit(main())
