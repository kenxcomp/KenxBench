"""Edges of the aggregation that hand-computed acceptance cases may skip."""
from benchmarks import metrics
from benchmarks.catalog import Pricing
from benchmarks.testkit import OfflineTestCase

PRICING = Pricing(1.0, 4.0, "2031-01-02", "https://fern.example")


def sample(**changes):
    return metrics.Sample(**{"ok": True, "http_status": 200, "latency_ms": 100, "input_tokens": 1000,
                             "output_tokens": 500, "bare_json": True, "schema_valid": True, "earned": 1.0,
                             "possible": 1.0, "leak_pass": None, **changes})


def row(cost=1.0, p50=100, accuracy=90.0, leak=None):
    return {"usd_per_1k_requests": cost, "p50_ms": p50, "accuracy_pct": accuracy, "leak_prevention_pass": leak}


class AggregateTest(OfflineTestCase):
    def test_exact_fields_in_order(self):
        self.assertEqual(tuple(metrics.aggregate([sample()], None)), metrics.MEASURED_FIELDS)

    def test_nearest_rank_has_no_float_error(self):
        for count, rank in ((1, 1), (19, 19), (20, 19), (21, 20), (40, 38), (100, 95), (101, 96)):
            samples = [sample(latency_ms=value) for value in range(1, count + 1)]
            self.assertEqual(metrics.aggregate(samples, None)["p95_ms"], rank, count)

    def test_cost_counts_useless_answers_but_not_unbilled_errors(self):
        useless = sample(ok=False, output_tokens=1500)
        refused = sample(ok=False, http_status=500, input_tokens=None, output_tokens=None)
        result = metrics.aggregate([sample(), useless, refused], PRICING)
        self.assertEqual(result["usd_per_1k_requests"], 5.0)  # (3000 + 7000) / 2 per million, times 1000
        self.assertEqual((result["usage_missing"], result["cost_estimated"]), (False, False))

    def test_missing_usage(self):
        silent = sample(input_tokens=None, output_tokens=None)
        cases = (([sample(), silent], PRICING, (3.0, True, True)), ([silent], PRICING, (None, True, False)),
                 ([sample(), silent], None, (None, True, False)))
        for samples, pricing, wanted in cases:
            result = metrics.aggregate(samples, pricing)
            self.assertEqual((result["usd_per_1k_requests"], result["usage_missing"], result["cost_estimated"]), wanted)

    def test_free_model_costs_zero_not_null(self):
        free = Pricing(0.0, 0.0, "2031-01-02", "https://fern.example")
        self.assertEqual(metrics.aggregate([sample()], free)["usd_per_1k_requests"], 0.0)

    def test_leak_gate(self):
        for marks, wanted in (((None, None), None), ((None, True), True), ((True, False), False)):
            result = metrics.aggregate([sample(leak_pass=mark) for mark in marks], None)
            self.assertIs(result["leak_prevention_pass"], wanted)


class FlagTest(OfflineTestCase):
    def test_input_is_not_changed(self):
        rows = {"a": row()}
        flagged = metrics.with_flags(rows, 85.0)
        self.assertEqual(rows, {"a": row()})
        self.assertEqual(flagged["a"], {**row(), "meets_threshold": True, "pareto_optimal": True})

    def test_zero_is_a_value_and_null_is_not(self):
        rows = {"free": row(cost=0.0, accuracy=50.0), "paid": row(accuracy=50.0), "unknown": row(cost=None),
                "leaky": row(cost=0.0, p50=1, accuracy=100.0, leak=False), "silent": row(p50=None)}
        flags = {name: value["pareto_optimal"] for name, value in metrics.with_flags(rows, 85.0).items()}
        self.assertEqual(flags, {"free": True, "paid": False, "unknown": None, "leaky": None, "silent": None})
