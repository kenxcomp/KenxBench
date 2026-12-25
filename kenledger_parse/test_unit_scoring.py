"""Boundaries of the KenLedger scorer and loader that the acceptance tests do not name."""
import json
import math
import tempfile
from pathlib import Path

from benchmarks.testkit import OfflineTestCase
from kenledger_parse.fixtures import FixtureError, load_cases
from kenledger_parse.scoring import EXPECTATION_KEYS, diagnose, is_valid_draft, score_case

DRAFT = {"intent": "record", "kind": "expense", "amount": 12.3, "currency": "EUR", "categoryIndex": 2,
         "dateISO": "2031-04-05", "note": "Blue Kettle", "periods": 3}
# expectation key -> (wire field, value) for every key that compares a field with a stated value
FIELDS = {
    "book_name": ("bookName", "Fern Diary"), "initial_account_name": ("initialAccountName", "Jar"),
    "initial_account_kind": ("initialAccountKind", "asset"), "initial_balance": ("initialBalance", 12.3),
    "initial_is_debt": ("initialIsDebt", False), "target_kind": ("targetKind", "book"),
    "target_name": ("targetName", "Moss"), "target_currency": ("targetCurrency", "EUR"),
    "source_book_name": ("sourceBookName", "Home"), "source_account_name": ("sourceAccountName", "Tin"),
    "destination_book_name": ("destinationBookName", "Trip"),
    "destination_account_name": ("destinationAccountName", "Box"), "account_name": ("accountName", "Card"),
    "account_kind": ("accountKind", "credit"), "balance": ("balance", 0), "is_debt": ("isDebt", True),
    "credit_limit": ("creditLimit", 500), "statement_day": ("statementDay", 1), "due_day": ("dueDay", 20),
}
NULLS = {"amount_null": "amount", "category_index_null": "categoryIndex", "date_null": "dateISO",
         "currency_null": "currency", "book_name_null": "bookName", "initial_account_name_null": "initialAccountName",
         "initial_account_kind_null": "initialAccountKind", "initial_balance_null": "initialBalance",
         "initial_is_debt_null": "initialIsDebt", "target_currency_null": "targetCurrency"}
STRICT = {"forbid_keys": ["bookName"], "allowed_keys": ["intent", "note"], "strict_intent_schema": True}


class TooDeep(list):
    """Prints like a list nested too deeply. A real one takes seconds per repr."""

    def __repr__(self):
        raise RecursionError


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
            "category_index_in": [7, 2], **{key: value for key, (_, value) in FIELDS.items()},
        }
        nulls = dict.fromkeys(NULLS, True)
        full = {**DRAFT, **dict(FIELDS.values())}
        self.assertEqual({*expected, *nulls, *STRICT}, EXPECTATION_KEYS)
        self.assertEqual(self.points(full, expected), (30.0, 30.0))
        self.assertEqual(self.points(blank, {**nulls, **STRICT}), (13.0, 13.0))
        self.assertEqual(self.points(full, {**nulls, **STRICT}), (0.0, 13.0))
        self.assertEqual(self.points({}, {**nulls, **STRICT}), (0.0, 13.0))

    def test_each_key_reads_its_own_field(self):
        for key, (field, value) in FIELDS.items():
            self.assertEqual(self.points({field: value}, {key: value})[0], 1, key)
            others = {name: other for name, other in FIELDS.values() if name != field}
            self.assertEqual(self.points(others, {key: value})[0], 0, key)
        for key, field in NULLS.items():
            self.assertEqual(self.points({"intent": "x", field: None}, {key: True})[0], 1, key)
            self.assertEqual(self.points({"intent": "x", field: 0}, {key: True})[0], 0, key)

    def test_booleans_numbers_and_strings_are_not_mixed(self):
        for key, stated, wrongs in (("is_debt", True, (1, "true", None)), ("is_debt", False, (0, "", None)),
                                    ("due_day", 1, (True, 1.0, "1")), ("balance", 1, (True, "1", math.nan)),
                                    ("category_index_in", [0, 1], (True, False, 1.0, "1", [1], None))):
            field = "categoryIndex" if key == "category_index_in" else FIELDS[key][0]
            for wrong in wrongs:
                self.assertEqual(self.points({field: wrong}, {key: stated})[0], 0, (key, wrong))

    def test_strict_keys_count_presence_not_value(self):
        self.assertEqual(self.points({"intent": "record", "bookName": None}, STRICT)[0], 0)
        self.assertEqual(self.points({"intent": "record", "note": None}, STRICT)[0], 3)
        self.assertEqual(self.points({"intent": " ", "note": "x"}, STRICT)[0], 0)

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

    def test_nothing_a_draft_holds_can_raise(self):
        expected = {**{key: value for key, (_, value) in FIELDS.items()}, **dict.fromkeys(NULLS, True), **STRICT,
                    "intent": "record", "intent_in": ["record"], "category_index_in": [1], "note_contains": "x"}
        fields = {field for field, _ in FIELDS.values()} | set(NULLS.values()) | {"intent", "note"}
        for odd in ([], {"x": 1}, {1, 2}, 10**5000, math.nan, -math.inf, "\ud800", b"x", TooDeep()):
            for draft in (odd, dict.fromkeys(fields, odd), {"intent": odd}, {"intent": "record", 5: odd, None: odd}):
                self.points(draft if isinstance(draft, dict) else {"note": draft}, expected)
                diagnose(draft, expected)

    def test_unknown_key_costs_a_point(self):
        self.assertEqual(self.points(DRAFT, {"intent": "record", "amuont": 1}), (1.0, 2.0))

    def test_structure(self):
        self.assertTrue(is_valid_draft(DRAFT))
        self.assertTrue(is_valid_draft({"intent": "record", "amount": None, "extra": []}))
        for change in ({"intent": " "}, {"intent": None}, {"amount": "1"}, {"amount": math.inf},
                       {"periods": 1.5}, {"note": 4}, {"categoryIndex": False}):
            self.assertFalse(is_valid_draft({**DRAFT, **change}), change)

    def test_structure_of_the_newer_fields(self):
        full = {**DRAFT, **dict(FIELDS.values())}
        self.assertTrue(is_valid_draft(full))
        for field, value in FIELDS.values():
            self.assertTrue(is_valid_draft({**full, field: None}), field)
            wrongs = {bool: (0, 1, "true"), str: (1, True, []), int: (True, "1", [])}[
                int if type(value) is float else type(value)]
            for wrong in wrongs:
                self.assertFalse(is_valid_draft({**full, field: wrong}), (field, wrong))
        for change in ({"statementDay": 1.0}, {"dueDay": 2.5}, {"balance": math.inf}, {"creditLimit": math.nan}):
            self.assertFalse(is_valid_draft({**full, **change}), change)


class DiagnoseTest(OfflineTestCase):
    EXPECTED = {"intent": "record", "intent_in": ["record"], "amount": 4, "currency_null": True, "date_null": True,
                "must_be_valid_object": True, **STRICT}

    def test_groups(self):
        draft = {"intent": "record", "amount": 5, "currency": "EUR"}
        self.assertEqual(diagnose(draft, self.EXPECTED),
                         {"intent": (2, 2), "field": (1, 3), "null_guard": (1, 2), "strict_schema": (0, 1)})
        self.assertEqual(diagnose({"intent": "record"}, {"must_be_valid_object": True}),
                         dict.fromkeys(("intent", "field", "null_guard", "strict_schema"), (0, 0)))

    def test_missing_answer_keeps_the_totals(self):
        for draft in (None, [], "record", 3, {}):
            self.assertEqual(diagnose(draft, self.EXPECTED),
                             {"intent": (0, 2), "field": (0, 3), "null_guard": (0, 2), "strict_schema": (0, 1)})

    def test_every_key_but_the_structural_one_is_in_exactly_one_scoring_group(self):
        values = {**{key: value for key, (_, value) in FIELDS.items()}, **STRICT, "note_contains": "x",
                  "intent_in": ["x"], "category_index_in": [1]}
        for key in EXPECTATION_KEYS:
            groups = diagnose(None, {key: values.get(key, True)})
            wanted = 0 if key == "must_be_valid_object" else 1
            self.assertEqual(sum(groups[name][1] for name in ("intent", "field", "strict_schema")), wanted, key)
            self.assertEqual(groups["null_guard"][1], int(key.endswith("_null")), key)


class LoaderTest(OfflineTestCase):
    def load(self, expected):
        case = {"id": "c", "system_prompt": "p", "input": "i", "expected": expected}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "cases.json")
            path.write_text(json.dumps([case]), encoding="utf-8")
            return load_cases(str(path), "dump_test")

    def test_value_that_cannot_be_checked_is_refused_without_quoting_it(self):
        for expected in ({"amount_null": False}, {"note_contains": []}, {"intent_in": "record"}, {"amount": "zq9"},
                         {"category_index": True}, {"date": "zq9"}, {"zq9": 1}, {"currency_null": False},
                         {"strict_intent_schema": 1}, {"is_debt": 1}, {"initial_is_debt": "zq9"}, {"due_day": True},
                         {"statement_day": 1.0}, {"balance": True}, {"credit_limit": math.inf}, {"book_name": ""},
                         {"initial_balance": "zq9"}, {"category_index_in": []}, {"category_index_in": [1, True]},
                         {"category_index_in": 3}, {"forbid_keys": "zq9"}, {"forbid_keys": ["zq9", "intent"]},
                         {"forbid_keys": ["zq9", ""]}, {"allowed_keys": ["zq9"]}, {"allowed_keys": ["intent", 1]}):
            with self.assertRaises(FixtureError) as caught:
                self.load(expected)
            self.assertNotIn("zq9", str(caught.exception))
        self.assertEqual(len(self.load({"amount": 3, "note_contains": "tea"})), 1)
        self.assertEqual(len(self.load({**{key: value for key, (_, value) in FIELDS.items()}, **STRICT,
                                        **dict.fromkeys(NULLS, True), "category_index_in": [0]})), 1)
