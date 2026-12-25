from benchmarks.testkit import OfflineTestCase
from kenledger_parse.scoring import diagnose, is_valid_draft, score_case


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

    def test_v2_expectations_each_award_one_point(self):
        for key, field, good, bad in VALUE_CASES:
            for value, points in ((good, 1), *((value, 0) for value in bad)):
                with self.subTest(key=key, value=value):
                    self.assertEqual(
                        score_case({"intent": "record", field: value}, {key: good}, "pie")[:2],
                        (points, 1),
                    )
        for key, field in (
            ("initial_balance", "initialBalance"), ("balance", "balance"), ("credit_limit", "creditLimit"),
        ):
            with self.subTest(key=key, value=7.25):
                self.assertEqual(score_case({"intent": "record", field: 7.25}, {key: 7.250}, "pie")[:2], (1, 1))
        for key, field in (("initial_is_debt", "initialIsDebt"), ("is_debt", "isDebt")):
            for value, points in ((False, 1), (0, 0)):
                with self.subTest(key=key, false_value=value):
                    self.assertEqual(score_case({"intent": "record", field: value}, {key: False}, "pie")[:2], (points, 1))
        for key, field in NULL_CASES:
            for draft, points in (
                ({"intent": "book_create"}, 1),
                ({"intent": "book_create", field: None}, 1),
                ({"intent": "book_create", field: False}, 0),
                ({"intent": "", field: None}, 0),
                ({}, 0),
            ):
                with self.subTest(key=key, draft=draft):
                    self.assertEqual(score_case(draft, {key: True}, "pie")[:2], (points, 1))
        for key, value, field, answers in (
            ("category_index_in", [1, 3], "categoryIndex", [(1, 1), (3, 1), (2, 0), (True, 0), (1.0, 0), ("1", 0)]),
            ("strict_intent_schema", True, "bookName", [("Orchard", 0), (None, 0)]),
            ("forbid_keys", ["bookName"], "bookName", [("Orchard", 0), (None, 0)]),
            ("allowed_keys", ["intent", "note"], "bookName", [("Orchard", 0), (None, 0)]),
        ):
            for actual, points in answers:
                with self.subTest(key=key, actual=actual):
                    draft = {"intent": "record", field: actual}
                    self.assertEqual(score_case(draft, {key: value}, "pie")[:2], (points, 1))
            if key != "category_index_in":
                with self.subTest(key=key, draft="pure"):
                    self.assertEqual(score_case({"intent": "record"}, {key: value}, "pie")[:2], (1, 1))
                    self.assertEqual(score_case({}, {key: value}, "pie")[:2], (0, 1))

    def test_structural_types_for_every_new_wire_field(self):
        for _, field, good, bad in VALUE_CASES:
            with self.subTest(field=field):
                for value in (good, None):
                    self.assertTrue(is_valid_draft({"intent": "record", field: value}))
                # Different values of the correct type fail equality but remain structurally valid.
                for value in bad[1:]:
                    self.assertFalse(is_valid_draft({"intent": "record", field: value}), repr(value))
        self.assertTrue(is_valid_draft({"intent": "record", "unrecognized": []}))

    def test_diagnose_preserves_totals_and_groups_checks(self):
        expected = {
            "intent": "record", "intent_in": ["record", "cancel"], "amount": 4,
            "currency_null": True, "date_null": True, "must_be_valid_object": True,
            "strict_intent_schema": True, "allowed_keys": ["intent", "amount", "dateISO"],
            "forbid_keys": ["bookName"],
        }
        for draft, groups, earned in (
            ({"intent": "record", "amount": 4}, ((2, 2), (3, 3), (2, 2), (1, 1)), 9),
            ({"intent": "record", "amount": 4, "dateISO": "2030-01-01", "note": "Tea"},
             ((2, 2), (2, 3), (1, 2), (0, 1)), 7),
            *((draft, ((0, 2), (0, 3), (0, 2), (0, 1)), 0) for draft in (None, [], "record", 4)),
        ):
            names = ("intent", "field", "null_guard", "strict_schema")
            with self.subTest(draft=draft):
                self.assertEqual(diagnose(draft, expected), dict(zip(names, groups)))
                self.assertEqual(score_case(draft, expected, "pie")[:2], (earned, len(expected)))
        self.assertEqual(diagnose({"intent": "record"}, {"must_be_valid_object": True}),
                         dict.fromkeys(names, (0, 0)))


STRING_FIELDS = (
    ("book_name", "bookName"), ("initial_account_name", "initialAccountName"),
    ("initial_account_kind", "initialAccountKind"), ("target_kind", "targetKind"),
    ("target_name", "targetName"), ("target_currency", "targetCurrency"),
    ("source_book_name", "sourceBookName"), ("source_account_name", "sourceAccountName"),
    ("destination_book_name", "destinationBookName"), ("destination_account_name", "destinationAccountName"),
    ("account_name", "accountName"), ("account_kind", "accountKind"),
)
VALUE_CASES = (
    *((key, field, "Orchard", ("orchard", [], 1, True)) for key, field in STRING_FIELDS),
    *((key, field, 1, (2, True, "1", float("nan"), float("inf"))) for key, field in (
        ("initial_balance", "initialBalance"), ("balance", "balance"), ("credit_limit", "creditLimit"),
    )),
    *((key, field, 1, (2, True, "1", 1.0)) for key, field in (
        ("statement_day", "statementDay"), ("due_day", "dueDay"),
    )),
    *((key, field, True, (False, 0, 1, "true")) for key, field in (
        ("initial_is_debt", "initialIsDebt"), ("is_debt", "isDebt"),
    )),
)
NULL_CASES = (
    ("currency_null", "currency"), ("book_name_null", "bookName"),
    ("initial_account_name_null", "initialAccountName"), ("initial_account_kind_null", "initialAccountKind"),
    ("initial_balance_null", "initialBalance"), ("initial_is_debt_null", "initialIsDebt"),
    ("target_currency_null", "targetCurrency"),
)
