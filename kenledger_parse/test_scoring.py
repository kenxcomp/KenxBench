from benchmarks.testkit import OfflineTestCase
from kenledger_parse.scoring import EXPECTATION_KEYS, diagnose, is_valid_draft, score_case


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

    def test_kl9_each_new_key_awards_one_point(self):
        for key, expected in SPLIT_EXPECTED.items():
            with self.subTest(key=key):
                self.assertEqual(score_case(SPLIT_DRAFT, {key: expected}, "lantern")[:2], (1, 1))
        for amount_fields in ({}, {"amount": None}):
            with self.subTest(target_amount=amount_fields):
                draft = {**SPLIT_DRAFT, "target": {"note": "Paper lantern", **amount_fields}}
                expected = {"split_target_amount_null": True}
                self.assertEqual(score_case(draft, expected, "lantern")[:2], (1, 1))
        with self.subTest(key="split_target_note_contains", expected="LANTERN"):
            self.assertEqual(score_case(SPLIT_DRAFT, {"split_target_note_contains": "LANTERN"},
                                        "lantern")[:2], (1, 1))

    def test_kl9_refuses_wrong_values_types_and_containers(self):
        for key, field, wrong_values in (
            ("split_target_date", "dateISO", ("2024-03-16", True, 20240315)),
            ("split_target_note_contains", "note", ("Only a lantern", ["Paper", "lantern"], True)),
            ("split_target_kind", "kind", ("income", "Expense", 1, True)),
            ("split_target_category_index_in", "categoryIndex", (2, True, "1", 1.0)),
            ("split_target_amount_null", "amount", (0, False, "", 15)),
        ):
            for value in wrong_values:
                with self.subTest(key=key, actual=value):
                    draft = {**SPLIT_DRAFT, "target": {**SPLIT_DRAFT["target"], field: value}}
                    self.assertEqual(score_case(draft, {key: SPLIT_EXPECTED[key]}, "lantern")[:2], (0, 1))
            for target_fields in ({}, {"target": None}, {"target": []}, {"target": "Paper lantern"}):
                with self.subTest(key=key, target=target_fields):
                    draft = {"intent": "split_replace", **target_fields}
                    self.assertEqual(score_case(draft, {key: SPLIT_EXPECTED[key]}, "lantern")[:2], (0, 1))
        for intent_fields in ({}, {"intent": ""}, {"intent": None}):
            with self.subTest(intent=intent_fields):
                draft = {"target": SPLIT_DRAFT["target"], **intent_fields}
                self.assertEqual(score_case(draft, {"split_target_amount_null": True}, "lantern")[:2], (0, 1))
        for value in (None, "12", {"one": 1, "two": 2}, [{"amount": 5}]):
            with self.subTest(replacements=value):
                draft = {**SPLIT_DRAFT, "replacements": value}
                self.assertEqual(score_case(draft, {"replacements_count": 2}, "lantern")[:2], (0, 1))

    def test_kl10_matching_ignores_order_and_can_reassign_a_first_fit(self):
        first, second = SPLIT_DRAFT["replacements"]
        for entries in ([first, second], [second, first]):
            with self.subTest(entries=entries):
                self.assertEqual(score_case(
                    {**SPLIT_DRAFT, "replacements": entries},
                    {"replacements_match": [{"kind": "expense"}, {"amount": 12.30}]},
                    "lantern",
                )[:2], (1, 1))

    def test_kl10_each_item_key_can_match(self):
        for key, expected, field, good_values, _ in ITEM_MATCH_CASES:
            for value in good_values:
                with self.subTest(key=key, actual=value):
                    self.assert_item_match(key, expected, field, value, 1)

    def test_kl10_each_item_key_can_fail(self):
        for key, expected, field, _, bad_values in ITEM_MATCH_CASES:
            for value in bad_values:
                with self.subTest(key=key, actual=value):
                    self.assert_item_match(key, expected, field, value, 0)

    def assert_item_match(self, key, expected, field, value, points):
        entry = {"kind": "expense", "amount": 5, field: value}
        anchor = {"kind": "transfer", "amount": 27, "dateISO": "2024-03-17", "paymentMethod": "chits"}
        draft = {**SPLIT_DRAFT, "replacements": [entry, anchor]}
        spec = [{"amount": 27, "kind": "transfer"}, {key: expected}]
        self.assertEqual(score_case(draft, {"replacements_match": spec}, "lantern")[:2], (points, 1))

    def test_kl10_matching_rejects_missing_surplus_invalid_or_reused_entries(self):
        first, second = SPLIT_DRAFT["replacements"]
        specs = [{"amount": 12.3}, {"amount": 12.3}]
        for entries in (None, {}, [first], [first, first, first], [first, None], [first, second]):
            with self.subTest(entries=entries):
                self.assertEqual(score_case(
                    {**SPLIT_DRAFT, "replacements": entries}, {"replacements_match": specs}, "lantern",
                )[:2], (0, 1))

    def test_kl10_duplicate_specs_can_match_distinct_equal_entries(self):
        first = SPLIT_DRAFT["replacements"][0]
        draft = {**SPLIT_DRAFT, "replacements": [first, dict(first)]}
        expected = {"replacements_match": [{"amount": 12.3}, {"amount": 12.3}]}
        self.assertEqual(score_case(draft, expected, "lantern")[:2], (1, 1))

    def test_kl11_rejects_invalid_nested_structures_and_field_types(self):
        for field, wrong_values in (
            ("target", (None, [], "lantern")),
            ("replacements", (None, {}, "lantern", [None], [[]])),
        ):
            with self.subTest(missing=field):
                self.assertFalse(is_valid_draft({k: v for k, v in SPLIT_DRAFT.items() if k != field}))
            for value in wrong_values:
                with self.subTest(field=field, value=value):
                    self.assertFalse(is_valid_draft({**SPLIT_DRAFT, field: value}))
        for field, value in (
            ("kind", []), ("amount", True), ("amount", "5"), ("amount", float("nan")),
            ("amount", float("inf")), ("categoryIndex", True), ("categoryIndex", 1.0),
            ("dateISO", 7), ("note", []), ("paymentMethod", {}),
        ):
            for container in ("target", "replacements"):
                with self.subTest(container=container, field=field, value=value):
                    nested = {field: value}
                    shaped = nested if container == "target" else [nested]
                    self.assertFalse(is_valid_draft({**SPLIT_DRAFT, container: shaped}))

    def test_kl11_optional_nulls_and_purity_only_faults_are_structurally_valid(self):
        nulls = dict.fromkeys(("kind", "amount", "categoryIndex", "dateISO", "note", "paymentMethod"))
        for target, entries in (
            (nulls, [nulls, nulls]),
            ({}, []),
            ({"extraLanternField": []}, [{}]),
            ({"note": "Paper lantern"}, [{"kind": "exchange", "amount": -5, "extraLanternField": None}]),
            ({"note": "Paper lantern"}, [{"kind": "expense", "amount": 5}] * 11),
        ):
            with self.subTest(target=target, entries=entries):
                self.assertTrue(is_valid_draft({**SPLIT_DRAFT, "target": target, "replacements": entries}))

    def test_kl11_old_intents_keep_structural_results_but_lose_strict_credit(self):
        for field, value in (("target", []), ("target", None), ("replacements", {}), ("replacements", None)):
            for draft, valid in (({"intent": "correct"}, True), ({"intent": "correct", "amount": "5"}, False)):
                with self.subTest(field=field, value=value, valid=valid):
                    with_stray = {**draft, field: value}
                    self.assertEqual(is_valid_draft(draft), valid)
                    self.assertEqual(is_valid_draft(with_stray), valid)
                    self.assertEqual(score_case(with_stray, {"strict_intent_schema": True}, "lantern")[:2], (0, 1))

    def test_kl12_diagnose_groups_new_keys_and_preserves_missing_answer_totals(self):
        wrong = {**SPLIT_DRAFT, "target": {**SPLIT_DRAFT["target"], "amount": 15}}
        for draft, fields, null_guards in ((SPLIT_DRAFT, 7, 1), (wrong, 6, 0), (None, 0, 0)):
            with self.subTest(draft=draft, result="diagnostics"):
                self.assertEqual(diagnose(draft, SPLIT_EXPECTED), {
                    "field": (fields, 7), "null_guard": (null_guards, 1),
                    "intent": (0, 0), "strict_schema": (0, 0),
                })
            with self.subTest(draft=draft, result="score"):
                self.assertEqual(score_case(draft, SPLIT_EXPECTED, "lantern")[:2], (fields, 7))



    def test_kl16_new_expectations_award_only_their_own_point(self):
        self.assertLessEqual(MULTI_EXPECTED.keys() | {"payment_method"}, EXPECTATION_KEYS)
        for key, good, bad in (
            ("payment_method", {"intent": "record", "paymentMethod": "1"}, (
                {"intent": "record"}, *({"intent": "record", "paymentMethod": value}
                                      for value in (None, True, 1, "2")),
            )),
            ("records_count", MULTI_DRAFT, (
                {"intent": "multi_record"}, *({**MULTI_DRAFT, "records": value}
                    for value in (None, True, 2, "12", {"a": 1, "b": 2}, MULTI_DRAFT["records"][:1])),
            )),
            ("records_match", MULTI_DRAFT, (
                {"intent": "multi_record"}, *({**MULTI_DRAFT, "records": value}
                    for value in (None, True, 2, "12", {"a": 1, "b": 2}, [1, "5"])),
            )),
        ):
            expected = {key: "1" if key == "payment_method" else MULTI_EXPECTED[key]}
            for answer, points in ((good, 1), *((answer, 0) for answer in bad)):
                with self.subTest(key=key, answer=answer):
                    self.assertEqual(score_case(answer, expected, "comet")[:2], (points, 1))

    def test_kl17_records_matching_finds_a_bijection_in_either_order(self):
        first, second = MULTI_DRAFT["records"]
        for entries, specs, points in (
            ([first, second], [{"kind": "expense"}, {"amount": 12.3}], 1),
            ([second, first], [{"kind": "expense"}, {"amount": 12.3}], 1),
            ([first, dict(first)], [{"amount": 12.3}] * 2, 1),
            ([first, second], [{"amount": 12.3}] * 2, 0),
            ([first], [{"amount": 12.3}] * 2, 0),
            ([first, first, first], [{"amount": 12.3}] * 2, 0),
            ([first, None], [{"amount": 12.3}] * 2, 0),
        ):
            with self.subTest(entries=entries, specs=specs):
                self.assertEqual(score_case(
                    {**MULTI_DRAFT, "records": entries}, {"records_match": specs}, "comet",
                )[:2], (points, 1))

    def test_kl17_records_matching_checks_each_item_key(self):
        anchor = {"kind": "transfer", "amount": 27, "dateISO": "2024-03-17", "paymentMethod": "chits"}
        for key, expected, field, good, bad in ITEM_MATCH_CASES:
            specs = [{"amount": 27, "kind": "transfer"}, {key: expected}]
            for values, points in ((good, 1), (bad, 0)):
                for value in values:
                    with self.subTest(key=key, expected=expected, value=value):
                        entry = {"kind": "expense", "amount": 5, field: value}
                        draft = {**MULTI_DRAFT, "records": [entry, anchor]}
                        self.assertEqual(score_case(draft, {"records_match": specs}, "comet")[:2],
                                         (points, 1))

    def test_kl17_matchers_read_only_their_own_lists(self):
        entries = MULTI_DRAFT["records"]
        wrong = [{"amount": 9, "kind": "transfer"}] * 2
        specs = MULTI_EXPECTED["records_match"]
        for field, other in (("records", "replacements"), ("replacements", "records")):
            intent = "multi_record" if field == "records" else "split_replace"
            expected = {f"{field}_match": specs}
            for answer, points in (
                ({field: entries, other: wrong}, 1),
                ({field: wrong, other: entries}, 0),
                ({other: entries}, 0),
            ):
                with self.subTest(field=field, answer=answer):
                    self.assertEqual(score_case({"intent": intent, **answer}, expected, "comet")[:2],
                                     (points, 1))

    def test_kl18_payment_method_type_applies_to_old_and_new_intents(self):
        for base in ({"intent": "record"}, SPLIT_DRAFT, MULTI_DRAFT):
            self.assertTrue(is_valid_draft(base))
            for value, valid in (("tokens", True), (None, True), (1, False), (True, False), ([], False)):
                with self.subTest(intent=base["intent"], payment_method=value):
                    self.assertEqual(is_valid_draft({**base, "paymentMethod": value}), valid)

    def test_kl18_records_structure_checks_types_and_leaves_purity_to_strict_scoring(self):
        with self.subTest(records="missing"):
            self.assertFalse(is_valid_draft({"intent": "multi_record"}))
        nulls = dict.fromkeys(("kind", "amount", "categoryIndex", "dateISO", "note", "paymentMethod"))
        for records in (
            [], [{}], [nulls, nulls], MULTI_DRAFT["records"] * 6,
            [{"kind": "exchange", "amount": -5, "inventedCometKey": None}],
            [{"kind": "transfer", "amount": 5, "categoryIndex": None}],
            [{"kind": "transfer", "amount": 5, "categoryIndex": 3}],
        ):
            with self.subTest(valid_records=records):
                self.assertTrue(is_valid_draft({**MULTI_DRAFT, "records": records}))
        for records in (
            None, {}, "comet", [None], [[]],
            *([{field: value}] for field, value in (
                ("kind", []), ("amount", True), ("amount", "5"), ("amount", float("nan")),
                ("amount", float("inf")), ("categoryIndex", True), ("categoryIndex", 1.0),
                ("dateISO", 7), ("note", []), ("paymentMethod", {}),
            )),
        ):
            with self.subTest(invalid_records=records):
                self.assertFalse(is_valid_draft({**MULTI_DRAFT, "records": records}))

    def test_kl18_stray_records_do_not_change_old_intent_structure(self):
        for value in (None, {}, [None]):
            with self.subTest(records=value):
                self.assertTrue(is_valid_draft({"intent": "record", "records": value}))
                self.assertFalse(is_valid_draft({"intent": "record", "records": value, "amount": "5"}))

    def test_kl19_diagnostics_count_new_keys_only_as_field_checks(self):
        expected = {**MULTI_EXPECTED, "payment_method": "tokens"}
        for draft, passed in (({**MULTI_DRAFT, "paymentMethod": "tokens"}, 3), (MULTI_DRAFT, 2), (None, 0)):
            with self.subTest(draft=draft):
                self.assertEqual(diagnose(draft, expected), {
                    "field": (passed, 3), "null_guard": (0, 0), "intent": (0, 0), "strict_schema": (0, 0),
                })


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


SPLIT_DRAFT = {
    "intent": "split_replace",
    "target": {"dateISO": "2024-03-15", "note": "Paper Lantern", "kind": "expense", "categoryIndex": 1},
    "replacements": [{"amount": 12.3, "kind": "expense"}, {"amount": 5, "kind": "expense"}],
}
SPLIT_EXPECTED = {
    "split_target_date": "2024-03-15",
    "split_target_note_contains": ["PAPER", "lantern"],
    "split_target_kind": "expense",
    "split_target_category_index_in": [1, 3],
    "split_target_amount_null": True,
    "replacements_count": 2,
    "replacements_match": [{"amount": 5}, {"amount": 12.30}],
}
ITEM_MATCH_CASES = (
    ("kind", "expense", "kind", ("expense",), ("income", True, 1)),
    ("amount", 12.30, "amount", (12.3,), (12.31, "12.30", True, float("nan"), float("inf"))),
    ("amount", 1, "amount", (1,), (True, "1")),
    ("payment_method", "tokens", "paymentMethod", ("tokens",), ("Tokens", 1, True)),
    ("note_contains", "PAPER", "note", ("Paper stars",), ("Canvas stars", ["PAPER"])),
    ("note_contains", ["PAPER", "STARS"], "note", ("Paper stars",), ("Paper moons", ["PAPER", "STARS"])),
    ("category_index_in", [1, 3], "categoryIndex", (1, 3), (2, True, "1", 1.0)),
    ("date", "2024-03-15", "dateISO", ("2024-03-15",), ("2024-03-16", 20240315, True)),
    ("date_null", True, "dateISO", (None,), ("2024-03-15", False)),
    ("payment_method_null", True, "paymentMethod", (None,), ("tokens", False)),
)

MULTI_DRAFT = {"intent": "multi_record", "records": SPLIT_DRAFT["replacements"]}
MULTI_EXPECTED = {"records_count": 2, "records_match": [{"amount": 5}, {"amount": 12.3}]}
