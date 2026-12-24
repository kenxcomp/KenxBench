"""Accuracy, latency, cost, gates and the Pareto frontier. Pure. Rules: DESIGN.md, Metrics."""
from __future__ import annotations

from dataclasses import dataclass

from benchmarks.catalog import Pricing

MEASURED_FIELDS = (
    "requests", "successes", "error_rate", "accuracy_pct",
    "p50_ms", "avg_ms", "p95_ms",
    "usd_per_1k_requests", "usage_missing", "cost_estimated",
    "schema_valid_rate", "bare_json_rate", "leak_prevention_pass",
)
FLAG_FIELDS = ("meets_threshold", "pareto_optimal")


@dataclass(frozen=True)
class Sample:
    """One request, reduced to what the metrics need."""
    ok: bool
    http_status: int | None
    latency_ms: int
    input_tokens: int | None
    output_tokens: int | None
    bare_json: bool
    schema_valid: bool
    earned: float
    possible: float
    leak_pass: bool | None  # None: not a leak case


def aggregate(samples: list[Sample], pricing: Pricing | None) -> dict:
    """Return exactly MEASURED_FIELDS, rounded for the board. samples is never empty."""
    return dict.fromkeys(MEASURED_FIELDS)


def with_flags(rows: dict[str, dict], threshold: float) -> dict[str, dict]:
    """Return copies of one suite's rows (by model ID) with FLAG_FIELDS added."""
    return {k: dict(v, **dict.fromkeys(FLAG_FIELDS)) for k, v in rows.items()}
