"""Boundaries of the KenLedger scorer and loader that the acceptance tests do not name."""
import json
import math
import tempfile
from pathlib import Path

from benchmarks.testkit import OfflineTestCase
from kenledger_parse.fixtures import FixtureError, load_cases
from kenledger_parse.scoring import EXPECTATION_KEYS, is_valid_draft, score_case

DRAFT = {"intent": "record", "kind": "expense", "amount": 12.3, "currency": "EUR", "categoryIndex": 2,
         "dateISO": "2031-04-05", "note": "Blue Kettle", "periods": 3}


class ScoringTest(OfflineTestCase):
    def points(self, draft, expected):
        earned, total, issues = score_case(draft, expected, "c")
        self.assertEqual(total - earned, len(issues))
        return earned, total

    def test_every_key_can_be_earned(self):
        blank = {"intent": "record"}
        expected = {
            "intent": "record", "intent_in": ["ask", "record"], "kind": "expense", "amount": 12.30,
            "currency": "EUR", "category_index": 2, "date": "2031-04-05",
            "note_contains": ["kettle", "BLUE"], "installment_periods": 3, "must_be_valid_object": True,
        }
        nulls = {"amount_null": True, "category_index_null": True, "date_null": True}
        self.assertEqual(set(expected) | set(nulls), EXPECTATION_KEYS)
        self.assertEqual(self.points(DRAFT, expected), (10.0, 10.0))
        self.assertEqual(self.points(blank, nulls), (3.0, 3.0))
        self.assertEqual(self.points(DRAFT, nulls), (0.0, 3.0))

    def test_amount_compares_in_decimal(self):
        self.assertEqual(self.points({"amount": 12}, {"amount": 12.0})[0], 1)
        self.assertEqual(self.points({"amount": 0.1 + 0.2}, {"amount": 0.3})[0], 0)
        for wrong in ("12", True, None, math.nan, math.inf, [12]):
            self.assertEqual(self.points({"amount": wrong}, {"amount": 1 if wrong is True else 12})[0], 0)

    def test_integers_are_strict(self):
        for wrong in (True, 1.0, "1", None):
            self.assertEqual(self.points({"categoryIndex": wrong}, {"category_index": 1})[0], 0)

    def test_strange_drafts_do_not_raise(self):
        expected = dict.fromkeys(["intent_in", "note_contains"], ["x"]) | {"must_be_valid_object": True}
        for draft in (None, [], "x", 3, {}, {"intent": ["x"], "note": {"x": 1}}):
            self.assertEqual(self.points(draft, expected)[0] if isinstance(draft, dict)
                             else score_case(draft, expected, "c")[0], 0)

    def test_unknown_key_costs_a_point(self):
        self.assertEqual(self.points(DRAFT, {"intent": "record", "amuont": 1}), (1.0, 2.0))

    def test_structure(self):
        self.assertTrue(is_valid_draft(DRAFT))
        self.assertTrue(is_valid_draft({"intent": "record", "amount": None, "extra": []}))
        for change in ({"intent": " "}, {"intent": None}, {"amount": "1"}, {"amount": math.inf},
                       {"periods": 1.5}, {"note": 4}, {"categoryIndex": False}):
            self.assertFalse(is_valid_draft({**DRAFT, **change}), change)


class LoaderTest(OfflineTestCase):
    def load(self, expected):
        case = {"id": "c", "system_prompt": "p", "input": "i", "expected": expected}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "cases.json")
            path.write_text(json.dumps([case]), encoding="utf-8")
            return load_cases(str(path), "dump_test")

    def test_value_that_cannot_be_checked_is_refused_without_quoting_it(self):
        for expected in ({"amount_null": False}, {"note_contains": []}, {"intent_in": "record"}, {"amount": "zq9"},
                         {"category_index": True}, {"date": "zq9"}, {"zq9": 1}):
            with self.assertRaises(FixtureError) as caught:
                self.load(expected)
            self.assertNotIn("zq9", str(caught.exception))
        self.assertEqual(len(self.load({"amount": 3, "note_contains": "tea"})), 1)
