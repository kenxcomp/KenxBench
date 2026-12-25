import json
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmarks.testkit import OfflineTestCase
from kenledger_parse.fixtures import FixtureError, load_cases


class FixtureTests(OfflineTestCase):
    def setUp(self):
        super().setUp()
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "fixtures.json"
        self.case = {
            "id": "tart", "system_prompt": "Classify the imaginary purchase.",
            "input": ' {"description":"lime tart"}\n', "expected": {"intent": "record"},
        }

    def test_valid_cases_preserve_order_and_exact_input(self):
        cases = [self.case, dict(self.case, id="pie")]
        self.path.write_text(json.dumps(cases), encoding="utf-8")
        self.assertEqual(load_cases(str(self.path), "dump_test_fixtures"), cases)

    def test_missing_file_names_the_requested_export_test(self):
        with self.assertRaises(SystemExit) as caught:
            load_cases(str(self.path), "dump_test_fixtures")
        self.assertIn("dump_test_fixtures", str(caught.exception))

    def test_invalid_case_documents_are_refused_without_quoting_case_text(self):
        malformed = {
            "invalid JSON": "{",
            "not a list": json.dumps(self.case),
            "empty list": "[]",
            "non-object entry": "[false]",
            "duplicate id": json.dumps([self.case, self.case]),
        }
        for field, value in (
            ("id", ""), ("id", 7), ("system_prompt", []), ("input", False),
            ("expected", []), ("expected", {}), ("expected", {"unrecognized": True}),
        ):
            malformed[f"{field}={value!r}"] = json.dumps([dict(self.case, **{field: value})])
        for label, data in malformed.items():
            with self.subTest(case=label):
                self.path.write_text(data, encoding="utf-8")
                with self.assertRaises(FixtureError) as caught:
                    load_cases(str(self.path), "dump_test_fixtures")
                self.assertNotIn(self.case["system_prompt"], str(caught.exception))
                self.assertNotIn("lime tart", str(caught.exception))

    def test_v2_expectations_load_only_usable_values_without_echoing_invalid_values(self):
        marker = "Saffron Observatory"
        variants = (
            *((key, ("Juniper",), (7, "", [marker])) for key in (
                "book_name", "initial_account_name", "initial_account_kind", "target_kind",
                "target_name", "target_currency", "source_book_name", "source_account_name",
                "destination_book_name", "destination_account_name", "account_name", "account_kind",
            )),
            *((key, (True,), (False, 1, marker)) for key in (
                "currency_null", "book_name_null", "initial_account_name_null",
                "initial_account_kind_null", "initial_balance_null", "initial_is_debt_null",
                "target_currency_null", "strict_intent_schema",
            )),
            *((key, (0, 1.25), (True, "1.25", float("nan"), float("inf"), marker)) for key in (
                "initial_balance", "balance", "credit_limit",
            )),
            *((key, (3,), (True, 3.0, "3", marker)) for key in ("statement_day", "due_day")),
            *((key, (True, False), (0, 1, "true", marker)) for key in ("initial_is_debt", "is_debt")),
            ("category_index_in", ([11, 12],), ([], [11, True], [11, 12.0], [marker], marker)),
            ("forbid_keys", (["bookName"],), ([], ["intent"], ["bookName", "intent"], [""], [7], marker)),
            ("allowed_keys", (["intent"], ["intent", "note"]),
             ([], ["note"], ["intent", ""], ["intent", 7], [marker], marker)),
        )
        for key, usable, unusable in variants:
            for value, valid in (*((v, True) for v in usable), *((v, False) for v in unusable)):
                with self.subTest(key=key, value=value):
                    cases = [dict(self.case, expected={key: value})]
                    self.path.write_text(json.dumps(cases), encoding="utf-8")
                    if valid:
                        try:
                            actual = load_cases(str(self.path), "dump_test_fixtures")
                        except FixtureError:
                            self.fail(f"Usable expectation rejected: {key}")
                        self.assertEqual(actual, cases)
                    else:
                        with self.assertRaises(FixtureError) as caught:
                            load_cases(str(self.path), "dump_test_fixtures")
                        message = str(caught.exception)
                        self.assertRegex(message, r"\b1\b")
                        self.assertIn(key, message)
                        self.assertNotIn(marker, message)
