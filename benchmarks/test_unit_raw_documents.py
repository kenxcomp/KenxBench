"""The check counters of a raw file: every malformed shape is refused."""
import copy
from dataclasses import asdict

from benchmarks import HARNESS_VERSION
from benchmarks.providers import CallResult
from benchmarks.raw_documents import RAW_SCHEMA_VERSION, PublishError, check_documents
from benchmarks.testkit import OfflineTestCase

CHECKS = {"intent": [1, 1], "field": [2, 3], "null_guard": [1, 2], "strict_schema": [1, 1]}
ANSWERED = CallResult(ok=True, http_status=200, latency_ms=5, input_tokens=1, output_tokens=1, text="{}", answer={},
                      bare_json=True)
FAILED = CallResult(ok=False, http_status=500, latency_ms=5, input_tokens=None, output_tokens=None, text=None,
                    answer=None, bare_json=False, error_kind="http_500")


def document(suite="kenledger_parse", result=ANSWERED, checks=CHECKS):
    return {
        "schema_version": RAW_SCHEMA_VERSION, "kind": "parse-raw", "harness_version": HARNESS_VERSION,
        "started_at": "2031-01-03T10:20:30Z", "complete": True, "partial": False, "repeats": 1,
        "suites": {suite: {"fixture_digest": "0" * 12, "case_count": 1,
                           "cases": [{"id": "tea", "system_prompt": "Invented rules.", "input": "tea for 4 coins"}]}},
        "models": {"alpha": {"request_fingerprint": "0" * 12}},
        "rows": [{"suite": suite, "model": "alpha", "case_id": "tea", "round": 1, "result": asdict(result),
                  "schema_valid": result.ok, "leak_pass": None, "earned": 4 if result.ok else 0,
                  "possible": 5, "issues": [], "checks": copy.deepcopy(checks)}],
    }


class ChecksTest(OfflineTestCase):
    def refuse(self, doc, rule="malformed check counters"):
        with self.assertRaises(PublishError) as caught:
            check_documents([doc])
        self.assertIn(rule, str(caught.exception))

    def test_accepted(self):
        zero = dict.fromkeys(CHECKS, [0, 0])
        for checks in (CHECKS, zero, {**CHECKS, "null_guard": [2, 3]}, {**CHECKS, "null_guard": [0, 1]}):
            check_documents([document(checks=checks)])
        check_documents([document(result=FAILED, checks={name: [0, total] for name, (_, total) in CHECKS.items()})])
        check_documents([document("kenotex_parse", checks=None)])

    def test_null_exactly_when_the_suite_has_no_counters(self):
        self.refuse(document(checks=None))
        self.refuse(document("kenotex_parse"))
        self.refuse(document("kenotex_parse", checks={}))

    def test_malformed_counters(self):
        for checks in ([], {}, "x", {**CHECKS, "extra": [0, 0]}, {name: CHECKS[name] for name in list(CHECKS)[1:]}):
            self.refuse(document(checks=checks))
        for name in CHECKS:
            for value in (None, 1, "11", [], [1], [1, 1, 1], [2, 1], [-1, 1], [0, True], [False, 1], [1.0, 1], ["1", 1],
                          {"0": 1, "1": 1}):
                self.refuse(document(checks={**CHECKS, name: value}))

    def test_counters_that_contradict_each_other(self):
        for change in ({"null_guard": [1, 4]}, {"null_guard": [0, 2]}, {"field": [0, 3]}, {"field": [3, 3]},
                       {"strict_schema": [1, 2]}, {"strict_schema": [0, 2]}):
            self.refuse(document(checks={**CHECKS, **change}))
        for name, (_, total) in CHECKS.items():
            nothing_passed = {other: [0, every] for other, (_, every) in CHECKS.items()}
            self.refuse(document(result=FAILED, checks={**nothing_passed, name: [1, total]}))

    def test_counters_that_contradict_the_score(self):
        for earned, possible in ((3, 5), (0, 5), (4, 4)):
            doc = document()
            doc["rows"][0].update(earned=earned, possible=possible)
            self.refuse(doc)

    def test_row_of_another_suite(self):
        doc = document()
        for name in ("kenotex_parse", "ghost"):
            doc["rows"][0]["suite"] = name
            self.refuse(doc, "does not cover")

    def test_row_without_counters_or_from_the_first_version(self):
        doc = document()
        del doc["rows"][0]["checks"]
        self.refuse(doc, "malformed row")
        self.refuse({**document(), "schema_version": 1}, "unknown raw format")
        self.refuse({**document(), "harness_version": 1}, "another harness version")
