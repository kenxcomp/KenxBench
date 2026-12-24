"""Run the parse suites against providers and keep the raw results locally.

Rules: DESIGN.md, Running. Raw file:
{schema_version: 1, kind: "parse-raw", harness_version, started_at, complete, partial, repeats,
 suites: {suite_id: {fixture_digest, case_count, cases: [{id, system_prompt, input}]}},
 models: {model_id: {request_fingerprint}},
 rows: [{suite, model, case_id, round, result: {CallResult fields}, schema_valid, leak_pass,
         earned, possible, issues}]}
round starts at 1. A complete file has one row per model, suite, case and round.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

from benchmarks import ROOT, providers


def main(argv: list[str] | None = None, *, root: Path = ROOT,
         transport: providers.Transport = providers.urllib_transport,
         clock=time.monotonic, sleep=time.sleep) -> int:
    """0: every call succeeded (or dry run / init). 1: some call failed. 2: refused, reason on stderr.

    Everything is resolved under root: benchmarks/models.json, the template, secrets/, results/.
    """
    return 0


if __name__ == "__main__":
    sys.exit(main())
