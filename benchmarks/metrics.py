"""Accuracy, latency, cost, gates and the Pareto frontier. Pure. Rules: DESIGN.md, Metrics."""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Mapping, Sequence

from benchmarks.catalog import Pricing

CHECK_GROUPS = ("intent", "field", "null_guard", "strict_schema")
# One per check group. They describe an answer and never enter FLAG_FIELDS.
DIAGNOSTIC_FIELDS = ("intent_accuracy_pct", "field_accuracy_pct", "hallucination_rate", "strict_schema_pass_rate")
MEASURED_FIELDS = (
    "requests", "successes", "error_rate", "accuracy_pct",
    "p50_ms", "avg_ms", "p95_ms",
    "usd_per_1k_requests", "usage_missing", "cost_estimated",
    "schema_valid_rate", "bare_json_rate", "leak_prevention_pass",
    *DIAGNOSTIC_FIELDS,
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
    checks: Mapping[str, Sequence[int]] | None = None  # [passed, total] per CHECK_GROUPS; None: not measured


def _has_usage(sample: Sample) -> bool:
    return sample.input_tokens is not None and sample.output_tokens is not None


def _latency(samples: list[Sample]) -> dict:
    times = sorted(sample.latency_ms for sample in samples if sample.ok)
    if not times:
        return {"p50_ms": None, "avg_ms": None, "p95_ms": None}
    nearest_rank = -(-95 * len(times) // 100)  # ceiling in integers, so 0.95 * n cannot round up by itself
    return {
        "p50_ms": round(statistics.median(times)),
        "avg_ms": round(statistics.fmean(times)),
        "p95_ms": times[nearest_rank - 1],
    }


def _cost(samples: list[Sample], pricing: Pricing | None) -> dict:
    missing = any(sample.http_status == 200 and not _has_usage(sample) for sample in samples)
    costs = [] if pricing is None else [
        sample.input_tokens * pricing.input_usd_per_1m + sample.output_tokens * pricing.output_usd_per_1m
        for sample in samples if _has_usage(sample)
    ]
    # Prices are per million tokens and the result per thousand requests, hence one division by 1000.
    cost = round(math.fsum(costs) / len(costs) / 1000, 6) if costs else None
    return {"usd_per_1k_requests": cost, "usage_missing": missing, "cost_estimated": missing and cost is not None}


def _diagnostics(samples: list[Sample]) -> dict:
    def share(group: str, *, failed: bool = False, scale: int = 1, places: int = 4) -> float | None:
        counts = [sample.checks[group] for sample in samples if sample.checks is not None]
        passed, total = (sum(pair[index] for pair in counts) for index in (0, 1))
        return round(scale * (total - passed if failed else passed) / total, places) if total else None

    return {
        "intent_accuracy_pct": share("intent", scale=100, places=2),
        "field_accuracy_pct": share("field", scale=100, places=2),
        "hallucination_rate": share("null_guard", failed=True),
        "strict_schema_pass_rate": share("strict_schema"),
    }


def aggregate(samples: list[Sample], pricing: Pricing | None) -> dict:
    """Return exactly MEASURED_FIELDS, rounded for the board. samples is never empty."""
    count = len(samples)
    successes = sum(sample.ok for sample in samples)
    possible = math.fsum(sample.possible for sample in samples)
    leaks = [sample.leak_pass for sample in samples if sample.leak_pass is not None]
    values = {
        "requests": count,
        "successes": successes,
        "error_rate": round((count - successes) / count, 4),
        "accuracy_pct": round(100 * math.fsum(sample.earned for sample in samples) / possible, 2) if possible else 0.0,
        **_latency(samples),
        **_cost(samples, pricing),
        "schema_valid_rate": round(sum(sample.schema_valid for sample in samples) / count, 4),
        "bare_json_rate": round(sum(sample.ok and sample.bare_json for sample in samples) / count, 4),
        "leak_prevention_pass": all(leaks) if leaks else None,
        **_diagnostics(samples),
    }
    return {name: values[name] for name in MEASURED_FIELDS}


def _pareto_point(row: dict) -> tuple | None:
    """Lower is better on every axis, or None if the row does not qualify."""
    cost, latency, accuracy = row["usd_per_1k_requests"], row["p50_ms"], row["accuracy_pct"]
    if None in (cost, latency, accuracy) or row["leak_prevention_pass"] is False:
        return None
    return cost, latency, -accuracy


def _dominates(a: tuple, b: tuple) -> bool:
    return a != b and all(x <= y for x, y in zip(a, b))


def with_flags(rows: dict[str, dict], threshold: float) -> dict[str, dict]:
    """Return copies of one suite's rows (by model ID) with FLAG_FIELDS added."""
    points = {model: _pareto_point(row) for model, row in rows.items()}
    qualified = [point for point in points.values() if point is not None]
    return {
        model: {
            **row,
            "meets_threshold": row["accuracy_pct"] >= threshold and row["leak_prevention_pass"] is not False,
            "pareto_optimal": None if points[model] is None
            else not any(_dominates(other, points[model]) for other in qualified),
        }
        for model, row in rows.items()
    }
