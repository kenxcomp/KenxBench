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
