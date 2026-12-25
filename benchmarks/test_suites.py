"""SU1: both products behind one interface."""
import json
import tempfile
from pathlib import Path

from benchmarks import suites
from benchmarks.metrics import CHECK_GROUPS
from benchmarks.testkit import OfflineTestCase
from kenledger_parse import scoring as kenledger_scoring
from kenotex_parse import scoring as kenotex_scoring

KENOTEX = suites.SUITES["kenotex_parse"]
KENLEDGER = suites.SUITES["kenledger_parse"]


def case(case_id="a", **changes):
    return {"id": case_id, "system_prompt": "Invented rules.", "input": "water the fern",
            "expected": {"task_count": 1}, **changes}


class SuiteTest(OfflineTestCase):
    def load(self, suite, data):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "cases.json")
            path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
            return suites.load_cases(suite, str(path))

    def test_registry(self):
        self.assertEqual({key: suite.label for key, suite in suites.SUITES.items()},
                         {"kenotex_parse": "Kenotex parse", "kenledger_parse": "KenLedger parse"})
        self.assertIs(KENOTEX.score, kenotex_scoring.score_case)
        self.assertIs(KENLEDGER.score, kenledger_scoring.score_case)
        self.assertEqual(KENOTEX.default_path, "/tmp/kenotex_eval_fixtures.json")
        self.assertEqual(KENLEDGER.default_path, "/tmp/kenledger_eval_fixtures.json")

    def test_structural_check(self):
        for answer, valid in (({"tasks": []}, True), ({"tasks": [{}]}, True), ({"tasks": ["x"]}, False),
                              ({"tasks": {}}, False), ({}, False), (None, False), ([], False)):
            self.assertIs(KENOTEX.is_valid_answer(answer), valid)
        self.assertTrue(KENLEDGER.is_valid_answer({"intent": "record"}))
        self.assertFalse(KENLEDGER.is_valid_answer(None))

    def test_leak_case(self):
        leak = {"must_not_empty": True}
        self.assertIsNone(KENOTEX.leak_pass({"task_count": 1}, {"tasks": [{}]}))
        self.assertIs(KENOTEX.leak_pass(leak, {"tasks": [{"type": "todo"}]}), True)
        for answer in (None, {}, {"tasks": []}, {"tasks": ["x"]}):
            self.assertIs(KENOTEX.leak_pass(leak, answer), False)
        self.assertIsNone(KENLEDGER.leak_pass({"intent": "record"}, None))

    def test_protocol_violations_never_quote_the_case(self):
        secret = "zebra-text"
        bad = [
            {}, [], [secret], [case(), case()], [case(secret, input=5)], [case(secret, system_prompt=None)],
            [case(id=7, input=secret)], [case(secret, input=" ")], [case(secret, expected={})],
            [case(secret, expected={"annotation": secret})], [case(secret, expected=[secret])], "{" + secret,
        ]
        for data in bad:
            with self.subTest(data=data), self.assertRaises(suites.SuiteError) as caught:
                self.load(KENOTEX, data)
            self.assertNotIn(secret, str(caught.exception))

    def test_kenotex_annotations_are_allowed_but_kenledger_refuses_unknown_keys(self):
        annotated = case(expected={"task_count": 1, "why": "a note"})
        self.assertEqual(self.load(KENOTEX, [annotated]), [annotated])
        with self.assertRaises(suites.SuiteError):
            self.load(KENLEDGER, [case(expected={"intent": "record", "why": "a note"})])

    def test_missing_export_explains_how_to_make_it(self):
        with self.assertRaises(SystemExit) as caught:
            suites.load_cases(KENLEDGER, "/nonexistent/cases.json")
        self.assertIn("dump_kenledger_eval_fixtures", str(caught.exception))

    def test_max_score_depends_only_on_the_spec(self):
        self.assertEqual(suites.max_score(KENOTEX, case(expected={"must_not_empty": True, "type": "todo"})), 3)
        self.assertEqual(suites.max_score(KENLEDGER, case(expected={"intent": "record", "amount": 2})), 2)

    def test_digest_ignores_key_order_only(self):
        first = case()
        self.assertRegex(suites.fixture_digest([first]), r"\A[0-9a-f]{12}\Z")
        self.assertEqual(suites.fixture_digest([first]), suites.fixture_digest([dict(reversed(first.items()))]))
        self.assertNotEqual(suites.fixture_digest([first]), suites.fixture_digest([case(input="water the ferns")]))
        suites.fixture_digest([case(input="\ud800")])  # a lone surrogate is valid JSON and must not crash

    def test_diagnostic_hook_and_group_names(self):
        self.assertIsNone(KENOTEX.diagnose)
        self.assertIs(KENLEDGER.diagnose, kenledger_scoring.diagnose)
        self.assertEqual(CHECK_GROUPS, ("intent", "field", "null_guard", "strict_schema"))
        result = KENLEDGER.diagnose({"intent": "record"}, {"intent": "record"})
        self.assertEqual(set(result), set(CHECK_GROUPS))
        self.assertEqual(result.get("intent"), (1, 1))
