"""What the runner records for answers that are missing or that break the scorer."""
import json
import tempfile
from dataclasses import replace
from unittest import mock

from benchmarks import providers, runner
from benchmarks.raw_documents import check_documents
from benchmarks.suites import SUITES
from benchmarks.test_runner import make_root, run
from benchmarks.testkit import OfflineTestCase

LEDGER = SUITES["kenledger_parse"]
MISSING = {"intent": [0, 1], "field": [0, 1], "null_guard": [0, 0], "strict_schema": [0, 0]}


class ChecksTest(OfflineTestCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = make_root(folder.name)

    def run_once(self, suite=LEDGER, **transport):
        """Return the exit code and the rows by suite of one model and one round."""
        with mock.patch.dict(runner.SUITES, {suite.id: suite}):
            code, _, _ = run(self.root, "--model", "alpha", "--repeats", "1", **transport)
        (path,) = (self.root / "results").glob("parse-*.json")
        raw = json.loads(path.read_text())
        check_documents([raw])
        return code, {row["suite"]: row for row in raw["rows"]}

    def test_answered(self):
        code, rows = self.run_once()
        self.assertEqual(code, 0)
        self.assertEqual(rows["kenledger_parse"]["checks"], {**MISSING, "intent": [1, 1], "field": [1, 1]})
        self.assertIsNone(rows["kenotex_parse"]["checks"])

    def test_failed_call(self):
        code, rows = self.run_once(transport=lambda *_: providers.HttpResponse(500, {}, b"broken"))
        self.assertEqual((code, rows["kenledger_parse"]["checks"]), (1, MISSING))
        self.assertIsNone(rows["kenotex_parse"]["checks"])

    def test_scorer_exception(self):
        def broken(answer, expected, case_id):
            if "intent" in answer:
                raise KeyError("odd")
            return LEDGER.score(answer, expected, case_id)

        code, rows = self.run_once(replace(LEDGER, score=broken))
        row = rows["kenledger_parse"]
        self.assertEqual((code, row["earned"], row["checks"]), (0, 0.0, MISSING))
        self.assertEqual(row["issues"], ["scorer failed: KeyError"])

    def test_diagnose_exception_keeps_the_score(self):
        def broken(answer, expected):
            if answer is not None:
                raise RuntimeError("odd")
            return LEDGER.diagnose(answer, expected)

        code, rows = self.run_once(replace(LEDGER, diagnose=broken))
        row = rows["kenledger_parse"]
        self.assertEqual((code, row["earned"], row["checks"]), (0, 2.0, MISSING))
        self.assertEqual(row["issues"], ["diagnose failed: RuntimeError"])
