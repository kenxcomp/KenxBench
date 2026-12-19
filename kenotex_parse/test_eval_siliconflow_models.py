"""Regression tests for ``eval_siliconflow_models.summarize_model_results``.

Run::

    python3 -m unittest discover -s kenotex_parse -p "test_*.py"

The prior implementation filtered errored ``CaseResult``s
out of both the latency list and the quality denominator, so a model that
errored on most cases was either ranked at full quality on the few it did
answer or — if it errored on all of them — got ``avg_ms = 0`` and a perfect
latency score. These tests pin the fixed behavior so the bug cannot return.
"""
from __future__ import annotations

import os
import sys
import unittest

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

# `eval_siliconflow_models` sys.exit()s at import time when the API key env var
# is missing. Stub it so the module is importable in test contexts.
os.environ.setdefault("SILICONFLOW_API_KEY", "stub-key-for-import")

import eval_siliconflow_models as evm  # noqa: E402


def make_result(
    *,
    case_id: str = "c1",
    latency_ms: int = 1000,
    score: float = 5.0,
    score_max: float = 5.0,
    error: str | None = None,
    issues: list[str] | None = None,
) -> evm.CaseResult:
    return evm.CaseResult(
        case_id=case_id,
        model="m",
        latency_ms=latency_ms,
        http_status=200 if error is None else 429,
        raw_output="" if error else "ok",
        parsed_ok=error is None,
        envelope=None if error else {"tasks": []},
        score=0.0 if error else score,
        score_max=1.0 if error else score_max,
        issues=list(issues or ([error] if error else [])),
        error=error,
    )


class SummarizeModelResultsTest(unittest.TestCase):
    def test_all_errors_does_not_inflate_latency(self) -> None:
        # An all-error model must not look like the fastest. Before the fix the
        # latency list was empty → `avg_ms = 0`, which gave the model a perfect
        # latency score and floated it up the combined ranking.
        results = [
            make_result(case_id="c1", latency_ms=200, error="HTTP 429: rate limit"),
            make_result(case_id="c2", latency_ms=150, error="HTTP 429: rate limit"),
        ]
        summary = evm.summarize_model_results(
            "m", results, error_latency_penalty_ms=60_000
        )
        self.assertEqual(summary["errors"], 2)
        self.assertEqual(summary["avg_ms"], 60_000)
        self.assertEqual(summary["p50_ms"], 60_000)
        self.assertEqual(summary["p95_ms"], 60_000)
        self.assertEqual(summary["quality_pct"], 0)

    def test_mixed_errors_lower_quality_below_perfect(self) -> None:
        # A model that perfectly answers half the suite and 429s on the other
        # half must not report 100% quality — those errored cases need to land
        # in the denominator with full case-weight (the per-model average of
        # successful score_max).
        results = [
            make_result(case_id="c1", latency_ms=1000, score=5.0, score_max=5.0),
            make_result(case_id="c2", latency_ms=200, error="HTTP 429: rate limit"),
        ]
        summary = evm.summarize_model_results(
            "m", results, error_latency_penalty_ms=60_000
        )
        self.assertEqual(summary["errors"], 1)
        # avg_score_max from the one success = 5.0
        # total_score = 5.0
        # total_max   = 5.0 (success) + 5.0 (error treated as full-weight) = 10
        # quality_pct = 50%
        self.assertEqual(summary["quality_pct"], 50.0)
        # avg_ms = (1000 + 60_000) / 2 = 30_500
        self.assertEqual(summary["avg_ms"], 30_500)

    def test_all_success_unchanged(self) -> None:
        # Sanity: when nothing errored, the new implementation must match the
        # previous behavior exactly so existing eval reports stay comparable.
        results = [
            make_result(case_id="c1", latency_ms=1000, score=4.0, score_max=5.0),
            make_result(case_id="c2", latency_ms=2000, score=5.0, score_max=5.0),
        ]
        summary = evm.summarize_model_results(
            "m", results, error_latency_penalty_ms=60_000
        )
        self.assertEqual(summary["errors"], 0)
        self.assertEqual(summary["score"], 9.0)
        self.assertEqual(summary["max"], 10.0)
        self.assertEqual(summary["quality_pct"], 90.0)
        self.assertEqual(summary["avg_ms"], 1500)

    def test_default_penalty_uses_request_timeout(self) -> None:
        # The default penalty must equal the harness request timeout so the
        # cap reflects the worst-case wall time a real call would have spent.
        results = [
            make_result(case_id="c1", latency_ms=1234, error="timeout"),
        ]
        summary = evm.summarize_model_results("m", results)
        self.assertEqual(summary["avg_ms"], float(evm.TIMEOUT_SECS * 1000))


if __name__ == "__main__":
    unittest.main()
