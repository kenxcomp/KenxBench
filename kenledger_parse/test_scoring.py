from benchmarks.testkit import OfflineTestCase
from kenledger_parse.scoring import is_valid_draft, score_case


class ScoringTests(OfflineTestCase):
    def test_each_expectation_awards_one_point_only_when_satisfied(self):
        cases = (
            ("intent", "record", {"intent": "record"}, {"intent": "query"}),
            ("intent_in", ["record", "query"], {"intent": "query"}, {"intent": "cancel"}),
            ("kind", "expense", {"kind": "expense"}, {"kind": "income"}),
            ("amount", 12.30, {"amount": 12.3}, {"amount": 12.31}),
            ("amount_null", True, {"amount": None}, {"amount": 0}),
            ("currency", "USD", {"currency": "USD"}, {"currency": "usd"}),
            ("category_index", 2, {"categoryIndex": 2}, {"categoryIndex": 3}),
            ("category_index_null", True, {"categoryIndex": None}, {"categoryIndex": 0}),
            ("date", "2026-02-03", {"dateISO": "2026-02-03"}, {"dateISO": "2026-02-04"}),
            ("date_null", True, {"dateISO": None}, {"dateISO": "2026-02-03"}),
            ("note_contains", "LIME", {"note": "A lime tart"}, {"note": "A pear tart"}),
            ("note_contains", ["LIME", "tart"], {"note": "Lime TART"}, {"note": "Lime tea"}),
            ("installment_periods", 3, {"periods": 3}, {"periods": 2}),
            ("must_be_valid_object", True, {"currency": "USD"}, {"currency": []}),
        )
        for key, value, good, bad in cases:
            with self.subTest(key=key, expectation=value):
                for fields, points in ((good, 1), (bad, 0)):
                    earned, maximum, issues = score_case(
                        {"intent": "record", **fields}, {key: value}, "tart"
                    )
                    self.assertEqual((earned, maximum), (points, 1))
                    self.assertIsInstance(issues, list)

    def test_numeric_fields_reject_booleans_and_numeric_strings(self):
        for key, field in (
            ("amount", "amount"), ("category_index", "categoryIndex"),
            ("installment_periods", "periods"),
        ):
            with self.subTest(field=field):
                self.assertEqual(score_case({"intent": "record", field: 1}, {key: 1}, "pie")[:2], (1, 1))
                for value in (True, "1"):
                    draft = {"intent": "record", field: value}
                    self.assertEqual(score_case(draft, {key: 1}, "pie")[:2], (0, 1))
                    self.assertFalse(is_valid_draft(draft))

    def test_absent_fields_only_earn_null_points_with_an_intent(self):
        expected = {"amount_null": True, "category_index_null": True, "date_null": True}
        self.assertEqual(score_case({"intent": "record"}, expected, "pie")[:2], (3, 3))
        for draft in ({}, {"intent": ""}, None, [], "record", 4):
            with self.subTest(draft=draft):
                self.assertEqual(score_case(draft, expected, "pie")[:2], (0, 3))
                self.assertFalse(is_valid_draft(draft))

    def test_maximum_depends_only_on_expected_and_partial_credit_is_field_level(self):
        expected = {"intent": "record", "kind": "expense", "amount": 7.25, "currency": "USD"}
        draft = {"intent": "record", "kind": "expense", "amount": 7.26, "currency": "EUR"}
        self.assertEqual(score_case(draft, expected, "pie")[:2], (2, 4))
        self.assertEqual(score_case(None, expected, "pie")[:2], (0, 4))

    def test_structural_check_accepts_optional_nulls_and_rejects_wrong_field_types(self):
        self.assertTrue(is_valid_draft({
            "intent": "record", "kind": "expense", "amount": None, "categoryIndex": None,
            "dateISO": None, "currency": "USD", "note": "tart", "periods": 2,
        }))
        for field, value in (
            ("intent", 1), ("kind", []), ("amount", []), ("currency", 7),
            ("categoryIndex", 1.5), ("dateISO", {}), ("note", []), ("periods", 1.5),
        ):
            with self.subTest(field=field):
                self.assertFalse(is_valid_draft({"intent": "record", field: value}))
