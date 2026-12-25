from dataclasses import replace

from benchmarks.catalog import Pricing
from benchmarks.metrics import MEASURED_FIELDS, Sample, aggregate, with_flags
from benchmarks.testkit import OfflineTestCase


PRICE = Pricing(2, 5, "2026-01-15", "https://pricing.example/rates")
GOOD = Sample(True, 200, 100, 100, 20, True, True, 4, 4, None)
FAIL = Sample(False, 503, 1, None, None, False, False, 0, 8, None)
NO_USAGE = replace(GOOD, input_tokens=None, output_tokens=None)


class MetricsTests(OfflineTestCase):
    def test_failed_requests_keep_their_point_weight_and_never_enter_latency(self):
        samples = [
            replace(GOOD, latency_ms=22),
            replace(GOOD, latency_ms=50, earned=3, bare_json=False, schema_valid=False),
            FAIL,
        ]
        result = aggregate(samples, PRICE)
        self.assertEqual(result["requests"], 3)
        self.assertEqual(result["successes"], 2)
        self.assertEqual(result["accuracy_pct"], 43.75)
        self.assertEqual(result["error_rate"], 0.3333)
        self.assertEqual(result["schema_valid_rate"], 0.3333)
        self.assertEqual(result["bare_json_rate"], 0.3333)
        self.assertEqual((result["p50_ms"], result["avg_ms"], result["p95_ms"]), (36, 36, 50))

    def test_p95_uses_nearest_rank_and_no_success_has_null_latencies(self):
        samples = [replace(GOOD, latency_ms=n * 10) for n in range(1, 21)]
        result = aggregate(samples, PRICE)
        self.assertEqual((result["p50_ms"], result["avg_ms"], result["p95_ms"]), (105, 105, 190))
        failed = aggregate([FAIL], PRICE)
        self.assertEqual((failed["requests"], failed["successes"], failed["accuracy_pct"]), (1, 0, 0))
        self.assertEqual(failed["error_rate"], 1)
        for field in ("p50_ms", "avg_ms", "p95_ms"):
            self.assertIsNone(failed[field])

    def test_cost_uses_reported_input_and_output_even_for_failed_parse(self):
        billed_error = replace(FAIL, http_status=200, input_tokens=50, output_tokens=10)
        # $0.000300 and $0.000150 per call yield $0.225 per thousand.
        result = aggregate([GOOD, billed_error], PRICE)
        self.assertEqual(result["usd_per_1k_requests"], 0.225)
        self.assertIs(result["usage_missing"], False)
        self.assertIs(result["cost_estimated"], False)
        self.assertEqual(aggregate([GOOD, FAIL], PRICE)["usd_per_1k_requests"], 0.3)

    def test_partial_usage_flags_estimation_and_cost_rounds_to_six_decimals(self):
        price = replace(PRICE, input_usd_per_1m=2.1234567)
        result = aggregate([GOOD, NO_USAGE], price)
        # (100 * 2.1234567 + 20 * 5) / 1000 = 0.31234567.
        self.assertEqual(result["usd_per_1k_requests"], 0.312346)
        self.assertIs(result["usage_missing"], True)
        self.assertIs(result["cost_estimated"], True)

    def test_absent_usage_or_price_produces_null_cost_without_inventing_estimates(self):
        missing = aggregate([NO_USAGE], PRICE)
        self.assertIsNone(missing["usd_per_1k_requests"])
        self.assertIs(missing["usage_missing"], True)
        self.assertIs(missing["cost_estimated"], False)
        unknown = aggregate([GOOD], None)
        self.assertIsNone(unknown["usd_per_1k_requests"])
        self.assertIs(unknown["usage_missing"], False)
        self.assertIs(unknown["cost_estimated"], False)

    def test_leak_gate_checks_every_leak_sample_and_is_null_without_leak_cases(self):
        clean = replace(GOOD, leak_pass=True)
        leaked = replace(GOOD, leak_pass=False)
        failed_leak = replace(FAIL, leak_pass=False)
        for samples, expected in (
            ([clean, GOOD, clean], True), ([clean, leaked], False),
            ([clean, failed_leak], False), ([GOOD, FAIL], None),
        ):
            with self.subTest(expected=expected, samples=samples):
                self.assertIs(aggregate(samples, PRICE)["leak_prevention_pass"], expected)

    def test_threshold_includes_rounded_85_and_obeys_leak_gate_and_custom_value(self):
        boundary = aggregate([replace(GOOD, earned=84996, possible=100000)], PRICE)
        self.assertEqual(boundary["accuracy_pct"], 85.0)
        rows = {
            "boundary": boundary,
            "below": dict(boundary, accuracy_pct=84.99),
            "leak": dict(boundary, accuracy_pct=100, leak_prevention_pass=False),
        }
        for threshold, expected in ((85, [True, False, False]), (85.01, [False, False, False]),
                                    (84.99, [True, True, False])):
            with self.subTest(threshold=threshold):
                flagged = with_flags(rows, threshold)
                for key, flag in zip(rows, expected):
                    self.assertIs(flagged[key]["meets_threshold"], flag)
        self.assertNotIn("meets_threshold", boundary)

    def test_pareto_keeps_ties_tradeoffs_and_suite_boundaries_independent_of_threshold(self):
        base = aggregate([GOOD], PRICE)

        def row(cost, latency, accuracy, leak=None):
            return dict(base, usd_per_1k_requests=cost, p50_ms=latency,
                        accuracy_pct=accuracy, leak_prevention_pass=leak)

        first = {
            "a": row(1, 20, 80), "tie": row(1, 20, 80), "slow": row(1, 40, 80),
            "costly": row(2, 20, 80), "inaccurate": row(1, 20, 79),
            "fast": row(2, 10, 79), "accurate": row(3, 30, 99),
            "no_cost": row(None, 10, 99), "no_latency": row(1, None, 99),
            "leak": row(0.1, 1, 100, False),
        }
        second = {"a": row(3, 30, 79), "slow": row(1, 20, 80)}
        expected = dict.fromkeys(("a", "tie", "fast", "accurate"), True)
        expected.update(dict.fromkeys(("slow", "costly", "inaccurate"), False))
        expected.update(dict.fromkeys(("no_cost", "no_latency", "leak"), None))
        for threshold in (85, 99.5):
            with self.subTest(threshold=threshold):
                for rows, flags in ((first, expected), (second, {"a": False, "slow": True})):
                    result = with_flags(rows, threshold)
                    self.assertEqual(set(result), set(flags))
                    for key, flag in flags.items():
                        self.assertIs(result[key]["pareto_optimal"], flag)

    def test_diagnostics_use_check_totals_including_failed_requests_and_round(self):
        good = replace(GOOD, checks={
            "intent": [2, 2], "field": [4, 5], "null_guard": [1, 2], "strict_schema": [1, 1],
        })
        bad = replace(FAIL, checks={
            "intent": [0, 1], "field": [0, 2], "null_guard": [0, 1], "strict_schema": [0, 1],
        })
        another = replace(GOOD, checks={
            "intent": [0, 0], "field": [0, 0], "null_guard": [0, 0], "strict_schema": [0, 1],
        })
        fields = ("intent_accuracy_pct", "field_accuracy_pct", "hallucination_rate", "strict_schema_pass_rate")
        self.assertEqual(MEASURED_FIELDS[-5:], ("leak_prevention_pass", *fields))
        for samples, expected in (
            ([good, bad, another, GOOD], (66.67, 57.14, 0.6667, 0.3333)),
            ([bad], (0.0, 0.0, 1.0, 0.0)),
            ([GOOD], (None, None, None, None)),
            ([replace(GOOD, checks=dict.fromkeys(good.checks, [0, 0]))], (None, None, None, None)),
            ([replace(good, checks={**good.checks, "strict_schema": [0, 0]})],
             (100.0, 80.0, 0.5, None)),
        ):
            with self.subTest(expected=expected):
                row = aggregate(samples, PRICE)
                self.assertEqual({key: row[key] for key in fields if key in row}, dict(zip(fields, expected)))

    def test_diagnostics_do_not_change_threshold_or_pareto(self):
        rows = {
            "clean": aggregate([replace(GOOD, checks={
                "intent": [1, 1], "field": [1, 1], "null_guard": [1, 1], "strict_schema": [1, 1],
            })], PRICE),
            "impure": aggregate([replace(GOOD, checks={
                "intent": [0, 1], "field": [0, 1], "null_guard": [0, 1], "strict_schema": [0, 1],
            })], PRICE),
        }
        self.assertEqual([row.get("hallucination_rate") for row in rows.values()], [0.0, 1.0])
        flags = with_flags(rows, 100)
        for model in rows:
            self.assertIs(flags[model]["meets_threshold"], True)
            self.assertIs(flags[model]["pareto_optimal"], True)
