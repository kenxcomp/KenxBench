"""Boundaries of the KenLedger scorer and loader that the acceptance tests do not name."""
import itertools
import json
import math
import tempfile
from pathlib import Path

from benchmarks.testkit import OfflineTestCase
from kenledger_parse.fixtures import FixtureError, load_cases
from kenledger_parse.scoring import EXPECTATION_KEYS, ITEM_KEYS, diagnose, is_valid_draft, score_case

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
    "payment_method": ("paymentMethod", "Tin"),
}
NULLS = {"amount_null": "amount", "category_index_null": "categoryIndex", "date_null": "dateISO",
         "currency_null": "currency", "book_name_null": "bookName", "initial_account_name_null": "initialAccountName",
         "initial_account_kind_null": "initialAccountKind", "initial_balance_null": "initialBalance",
         "initial_is_debt_null": "initialIsDebt", "target_currency_null": "targetCurrency"}
PARTS = [{"kind": "expense", "amount": 12.3, "categoryIndex": 2, "note": "Blue Kettle", "dateISO": "2031-04-05"},
         {"kind": "income", "amount": 5, "paymentMethod": "Tin"}]
SPLIT = {"intent": "split_replace", "replacements": PARTS,
         "target": {"dateISO": "2031-04-02", "note": "Garden Shop", "kind": "expense", "categoryIndex": 4}}
SPECS = [{"kind": "income", "amount": 5.0, "payment_method": "Tin", "date_null": True},
         {"kind": "expense", "amount": 12.30, "note_contains": ["KETTLE", "blue"], "category_index_in": [1, 2],
          "date": "2031-04-05", "payment_method_null": True}]
SPLIT_KEYS = {"split_target_date": "2031-04-02", "split_target_note_contains": "garden",
              "split_target_kind": "expense", "split_target_category_index_in": [3, 4],
              "split_target_amount_null": True, "replacements_count": 2, "replacements_match": SPECS}
MULTI = {"intent": "multi_record", "records": PARTS}
RECORDS_KEYS = {"records_count": 2, "records_match": SPECS}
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
        self.assertEqual({*expected, *nulls, *STRICT, *SPLIT_KEYS, *RECORDS_KEYS}, EXPECTATION_KEYS)
        self.assertEqual(len(EXPECTATION_KEYS), 53)
        self.assertEqual(self.points(SPLIT, SPLIT_KEYS), (7.0, 7.0))
        self.assertEqual(self.points(MULTI, RECORDS_KEYS), (2.0, 2.0))
        self.assertEqual(self.points(full, expected), (31.0, 31.0))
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
                    **SPLIT_KEYS, **RECORDS_KEYS, "must_be_valid_object": True, "intent": "record",
                    "intent_in": ["record"], "category_index_in": [1], "note_contains": "x"}
        fields = {field for field, _ in FIELDS.values()} | set(NULLS.values()) | {"intent", "note"}
        for odd in ([], {"x": 1}, {1, 2}, 10**5000, math.nan, -math.inf, "\ud800", b"x", TooDeep()):
            for draft in (odd, dict.fromkeys(fields, odd), {"intent": odd}, {"intent": "record", 5: odd, None: odd}):
                self.points(draft if isinstance(draft, dict) else {"note": draft}, expected)
                diagnose(draft, expected)
            nested = dict.fromkeys(SPLIT["target"].keys() | {"amount", "paymentMethod", 5, None}, odd)
            for target, parts in ((odd, odd), (nested, [nested, nested]), (nested, [odd, odd]), ({5: odd}, [None, 3])):
                for draft in ({"intent": "split_replace", "target": target, "replacements": parts},
                              {"intent": "multi_record", "records": parts}):
                    self.points(draft, expected)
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


class SplitReplaceTest(OfflineTestCase):
    def earns(self, key, value, **draft):
        return score_case({**SPLIT, **draft}, {key: value}, "c")[0] == 1

    def matches(self, specs, parts):
        return self.earns("replacements_match", specs, replacements=parts)

    def test_target_keys_need_a_target_object(self):
        flat = {**SPLIT["target"], **PARTS[0]}
        for target in (None, [], "Garden Shop", 3, [SPLIT["target"]]):
            for key, value in SPLIT_KEYS.items():
                if key.startswith("split_target"):
                    self.assertFalse(self.earns(key, value, **flat, target=target), (key, target))

    def test_target_amount_null(self):
        for intent, target, passes in (("split_replace", {}, True), ("split_replace", {"amount": None}, True),
                                       (" ", {}, False), (None, {}, False), ("split_replace", {"amount": 0}, False)):
            self.assertIs(self.earns("split_target_amount_null", True, intent=intent, target=target), passes, target)

    def test_target_values_are_strict(self):
        for key, field, wrongs in (("split_target_category_index_in", "categoryIndex", (True, 4.0, "4", [4], None)),
                                   ("split_target_date", "dateISO", ("2031-04-03", 20310402, None)),
                                   ("split_target_kind", "kind", ("income", "Expense", ["expense"], None)),
                                   ("split_target_note_contains", "note", ("Shed", ["garden"], None))):
            value = [1, 4] if key == "split_target_category_index_in" else SPLIT_KEYS[key]
            for wrong in wrongs:
                self.assertFalse(self.earns(key, value, target={field: wrong}), (key, wrong))

    def test_count_needs_a_list(self):
        for parts in (None, "ab", {"a": 1, "b": 2}, 2, PARTS[:1], PARTS * 2):
            self.assertFalse(self.earns("replacements_count", 2, replacements=parts), parts)
        self.assertTrue(self.earns("replacements_count", 2, replacements=[None, 3]))

    def test_every_item_key_can_cost_the_match(self):
        self.assertEqual({key for spec in SPECS for key in spec}, ITEM_KEYS)
        for index, change in ((0, {"kind": "expense"}), (0, {"amount": 5.01}), (0, {"payment_method": "tin"}),
                              (1, {"note_contains": ["kettle", "red"]}), (1, {"category_index_in": [1]}),
                              (1, {"date": "2031-04-06"})):
            specs = [dict(spec) for spec in SPECS]
            specs[index].update(change)
            self.assertFalse(self.matches(specs, PARTS), change)
        self.assertFalse(self.matches(SPECS, [PARTS[0], {**PARTS[1], "dateISO": ""}]))
        self.assertFalse(self.matches(SPECS, [{**PARTS[0], "paymentMethod": "Tin"}, PARTS[1]]))
        self.assertTrue(self.matches(SPECS, [{**PARTS[0], "paymentMethod": None}, {**PARTS[1], "dateISO": None}]))
        self.assertFalse(self.matches([{"kind": "income"}, {"kind": "expense", "zebra": 1}], PARTS))

    def test_match_is_one_to_one(self):
        tea, jam = {"kind": "expense", "note": "tea"}, {"kind": "expense", "note": "jam"}
        self.assertFalse(self.matches([{"note_contains": "tea"}] * 2, [tea, jam]))
        self.assertTrue(self.matches([{"note_contains": "tea"}] * 2, [tea, tea]))
        self.assertFalse(self.matches([{"kind": "expense"}] * 2, [tea]))
        self.assertFalse(self.matches([{"kind": "expense"}] * 2, [tea, jam, tea]))
        for stray in (None, "tea", ["tea"], {}):
            self.assertFalse(self.matches([{"kind": "expense"}, {"date_null": True, "kind": "expense"}], [tea, stray]))

    def test_match_where_the_first_free_entry_is_wrong(self):
        # Spec i fits entries i and i + 1 and the last fits only entry 0, so every earlier choice has to move.
        parts = [{"categoryIndex": index} for index in range(6)]
        specs = [{"category_index_in": [index, index + 1]} for index in range(5)] + [{"category_index_in": [0]}]
        for order in (parts, parts[::-1]):
            self.assertTrue(self.matches(specs, order))
            self.assertTrue(self.matches(specs[::-1], order))
        self.assertFalse(self.matches(specs[:-2] + [{"category_index_in": [0]}] * 2, parts))

    def test_agrees_with_trying_every_order(self):
        # Every way three specs can each fit a subset of three entries.
        subsets = [[index for index in range(3) if bits >> index & 1] for bits in range(8)]
        parts = [{"categoryIndex": index} for index in range(3)]
        for choice in itertools.product(subsets, repeat=3):
            wanted = any(all(entry in fits for entry, fits in zip(order, choice))
                         for order in itertools.permutations(range(3)))
            specs = [{"category_index_in": fits} for fits in choice]
            self.assertIs(self.matches(specs, parts), wanted, choice)

    def test_many_ambiguous_entries_finish(self):
        # Trying every order would never end here, and one stack frame per moved spec would overflow.
        count = 1200
        parts = [{"kind": "expense", "categoryIndex": min(index, 1)} for index in range(count)]
        same = [{"kind": "expense"}] * (count - 2)
        self.assertTrue(self.matches(same + [{"kind": "expense"}, {"category_index_in": [0]}], parts))
        self.assertFalse(self.matches(same + [{"category_index_in": [0]}] * 2, parts))

    def test_structure(self):
        self.assertTrue(is_valid_draft(SPLIT))
        for change in ({"target": {}}, {"replacements": []}, {"replacements": [{"amount": -1, "kind": "gift"}]},
                       {"target": {"note": None, "zebra": 1}}, {"replacements": [{"note": None, "zebra": []}] * 11}):
            self.assertTrue(is_valid_draft({**SPLIT, **change}), change)
        for change in ({"target": None}, {"target": []}, {"replacements": None}, {"replacements": {}},
                       {"replacements": [PARTS[0], None]}, {"replacements": [PARTS[0], {"amount": math.nan}]},
                       {"target": {"categoryIndex": True}}, {"target": {"paymentMethod": 1}}, {"amount": "1"}):
            self.assertFalse(is_valid_draft({**SPLIT, **change}), change)
        self.assertTrue(is_valid_draft({**DRAFT, "target": 3, "replacements": "x"}))


class MultiRecordTest(OfflineTestCase):
    def earns(self, key, value, **draft):
        return score_case({**MULTI, **draft}, {key: value}, "c")[0] == 1

    def test_each_list_key_reads_its_own_list(self):
        for name, other in (("records", "replacements"), ("replacements", "records")):
            for key, value in ((f"{name}_count", 2), (f"{name}_match", SPECS)):
                self.assertEqual(score_case({"intent": "x", name: PARTS}, {key: value}, "c")[0], 1, key)
                self.assertEqual(score_case({"intent": "x", other: PARTS}, {key: value}, "c")[0], 0, key)

    def test_count_and_match_need_a_list_of_that_length(self):
        for records in (None, "ab", {"a": 1, "b": 2}, 2, [], PARTS[:1], PARTS * 2):
            for key, value in RECORDS_KEYS.items():
                self.assertFalse(self.earns(key, value, records=records), (key, records))

    def test_match_ignores_the_order_and_moves_a_loose_spec(self):
        self.assertTrue(self.earns("records_match", SPECS, records=PARTS[::-1]))
        for specs in ([{"date_null": True}] * 2, [{"kind": "income"}] * 2):
            self.assertFalse(self.earns("records_match", specs), specs)
        # Both entries fit the loose spec, and the strict one needs the entry that comes first.
        self.assertTrue(self.earns("records_match", [{"amount": 5}, {"kind": "income"}],
                                   records=[PARTS[1], {**PARTS[1], "kind": "expense"}][::-1]))
        self.assertTrue(self.earns("records_match", [{"amount": 5}, {"kind": "income"}],
                                   records=[PARTS[1], {**PARTS[1], "kind": "expense"}]))

    def test_structure(self):
        self.assertTrue(is_valid_draft(MULTI))
        # Counts, required fields, amounts, kind names, foreign keys and the transfer rule belong to the purity check.
        for records in ([], PARTS[:1], PARTS * 6, [{}], [{"amount": -1, "kind": "gift"}], [{"note": None, "zebra": []}],
                        [{"amount": 4, "kind": "transfer", "categoryIndex": 3}]):
            self.assertTrue(is_valid_draft({**MULTI, "records": records}), records)
        for records in (None, {}, "x", 3, [PARTS[0], None], [PARTS[0], [PARTS[1]]], [{"amount": math.nan}],
                        [{"categoryIndex": True}], [{"paymentMethod": 1}], [{"kind": ["expense"]}]):
            self.assertFalse(is_valid_draft({**MULTI, "records": records}), records)
        self.assertFalse(is_valid_draft({"intent": "multi_record"}))
        self.assertTrue(is_valid_draft({**DRAFT, "records": "x"}))
        self.assertTrue(is_valid_draft({**SPLIT, "records": 3}))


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
        values = {**{key: value for key, (_, value) in FIELDS.items()}, **STRICT, **SPLIT_KEYS, **RECORDS_KEYS,
                  "note_contains": "x", "intent_in": ["x"], "category_index_in": [1]}
        for key in EXPECTATION_KEYS:
            groups = diagnose(None, {key: values.get(key, True)})
            wanted = 0 if key == "must_be_valid_object" else 1
            self.assertEqual(sum(groups[name][1] for name in ("intent", "field", "strict_schema")), wanted, key)
            self.assertEqual(groups["null_guard"][1], int(key.endswith("_null")), key)

    def test_split_groups(self):
        self.assertEqual(diagnose(SPLIT, SPLIT_KEYS),
                         {"intent": (0, 0), "field": (7, 7), "null_guard": (1, 1), "strict_schema": (0, 0)})
        copied_total = {**SPLIT, "target": {**SPLIT["target"], "amount": 17.3}}
        self.assertEqual(diagnose(copied_total, SPLIT_KEYS)["null_guard"], (0, 1))
        self.assertEqual(diagnose(None, SPLIT_KEYS)["field"], (0, 7))

    def test_record_groups(self):
        expected = {"payment_method": "Tin", **RECORDS_KEYS}
        for draft, passed in (({**MULTI, "paymentMethod": "Tin"}, 3), (MULTI, 2), (SPLIT, 0), (None, 0)):
            self.assertEqual(diagnose(draft, expected),
                             {"intent": (0, 0), "field": (passed, 3), "null_guard": (0, 0), "strict_schema": (0, 0)})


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

    def test_split_values(self):
        self.assertEqual(len(self.load(SPLIT_KEYS)), 1)
        bad = {
            "split_target_date": ("2031-4-2", "zq9", None), "split_target_note_contains": ("", [], ["zq9", ""], 3),
            "split_target_kind": ("", None, ["zq9"]), "split_target_category_index_in": ([], [1, True], [1.0], 1),
            "split_target_amount_null": (False, 1, None), "replacements_count": (1, 0, -2, True, 2.0, "zq9", None),
            "replacements_match": ([], {}, "zq9", None, [{}], [SPECS[0], {}], [SPECS[0], "zq9"], [{"zq9": 1}],
                                   [{"intent": "zq9"}], [{"book_name": "zq9"}], [{"payment_method_null": False}],
                                   [{"date": "2031-04-05", "date_null": True}],
                                   [{"payment_method": "zq9", "payment_method_null": True}]),
        }
        self.assertEqual(bad.keys(), SPLIT_KEYS.keys())
        for key, values in bad.items():
            for value in values:
                with self.assertRaises(FixtureError, msg=(key, value)) as caught:
                    self.load({key: value})
                self.assertIn(key, str(caught.exception))
                self.assertNotIn("zq9", str(caught.exception))

    def test_record_values(self):
        self.assertEqual(len(self.load({"payment_method": "Tin", **RECORDS_KEYS})), 1)
        bad = {"payment_method": ("", None, 3, ["zq9"]), "records_count": (1, 0, -2, True, 2.0, "zq9", None),
               "records_match": ([], {}, "zq9", None, [{}], [SPECS[0], "zq9"], [{"zq9": 1}], [{"book_name": "zq9"}],
                                 [{"payment_method": "zq9", "payment_method_null": True}])}
        for key, values in bad.items():
            for value in values:
                with self.assertRaises(FixtureError, msg=(key, value)) as caught:
                    self.load({key: value})
                self.assertIn(f"expected.{key}", str(caught.exception))
                self.assertNotIn("zq9", str(caught.exception))

    def test_item_values_follow_the_rule_of_the_same_key(self):
        for item in ({"kind": ""}, {"kind": 1}, {"amount": True}, {"amount": math.nan}, {"amount": "5"},
                     {"payment_method": ""}, {"payment_method": None}, {"note_contains": []}, {"note_contains": [""]},
                     {"category_index_in": []}, {"category_index_in": [False]}, {"date": "05.04.2031"},
                     {"date_null": False}, {"payment_method_null": 1}):
            for key in ("replacements_match", "records_match"):
                with self.assertRaises(FixtureError, msg=(key, item)):
                    self.load({key: [SPECS[0], item]})

    def test_item_only_key_stays_unknown_for_the_whole_answer(self):
        self.assertEqual(ITEM_KEYS - EXPECTATION_KEYS, {"payment_method_null"})
        with self.assertRaises(FixtureError):
            self.load({"payment_method_null": True})
