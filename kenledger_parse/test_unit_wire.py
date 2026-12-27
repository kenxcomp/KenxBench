"""Boundaries of the wire tables and the purity check."""
import math

from benchmarks.testkit import OfflineTestCase
from kenledger_parse.scoring import _FIELD_TYPES
from kenledger_parse.wire import INTENT_KEYS, REPLACEMENT_FIELDS, TARGET_FIELDS, has_field_types, purity_issue

BOOK = {"intent": "book_create", "bookName": "Fern Diary"}
PART = {"amount": 4, "kind": "expense"}
SPLIT = {"intent": "split_replace", "target": {"note": "Blue Kettle"}, "replacements": [PART, PART]}
MULTI = {"intent": "multi_record", "records": [PART, PART]}


class WireTest(OfflineTestCase):
    def test_every_intent_accepts_its_own_null_keys_and_no_other(self):
        every_key = frozenset().union(*INTENT_KEYS.values())
        for intent, allowed in INTENT_KEYS.items():
            draft = {**dict.fromkeys(allowed), "intent": intent}
            if intent == "book_create":
                draft["initialAccountName"] = "Jar"  # its dependent keys may not be present without it
            draft = {"split_replace": SPLIT, "multi_record": MULTI}.get(intent, draft)  # may not hold null parts
            self.assertIsNone(purity_issue(draft), intent)
            for key in (every_key | {"zebra", ""}) - allowed:
                self.assertIsNotNone(purity_issue({**draft, key: None}), (intent, key))

    def test_every_scored_field_belongs_to_some_intent(self):
        self.assertEqual(_FIELD_TYPES.keys() - frozenset().union(*INTENT_KEYS.values()), set())

    def test_unknown_intents(self):
        for intent in (None, "", "Record", " record", 1, True, ["record"], {"record": 1}):
            self.assertIsNotNone(purity_issue({"intent": intent}), intent)
        self.assertIsNotNone(purity_issue({}))

    def test_initial_account_needs_a_name(self):
        for name in ({}, {"initialAccountName": None}, {"initialAccountName": " \t"}, {"initialAccountName": 5}):
            self.assertIsNone(purity_issue({**BOOK, **name}))
            for key in ("initialAccountKind", "initialBalance", "initialIsDebt"):
                self.assertIsNotNone(purity_issue({**BOOK, **name, key: None}), (name, key))

    def test_only_a_true_debt_on_an_asset_is_refused(self):
        named = {**BOOK, "initialAccountName": "Jar"}
        for debt, kind, pure in ((True, "asset", False), (False, "asset", True), (None, "asset", True),
                                 (1, "asset", True), (True, "credit", True), (True, None, True)):
            draft = {**named, "initialIsDebt": debt, "initialAccountKind": kind}
            self.assertIs(purity_issue(draft) is None, pure, draft)


class SplitReplaceTest(OfflineTestCase):
    def refuse(self, **change):
        issue = purity_issue({**SPLIT, **change})
        self.assertIsNotNone(issue, change)
        self.assertNotIn("zq9", issue)

    def test_own_optional_keys_may_be_null(self):
        blank_target, blank_part = dict.fromkeys(TARGET_FIELDS), dict.fromkeys(REPLACEMENT_FIELDS)
        self.assertIsNone(purity_issue({**SPLIT, "target": {**blank_target, "amount": 0},
                                        "replacements": [{**blank_part, **PART}, PART]}))
        self.refuse(target=blank_target)
        self.refuse(target={})

    def test_number_of_replacements(self):
        for count in range(13):
            pure = purity_issue({**SPLIT, "replacements": [PART] * count}) is None
            self.assertIs(pure, 2 <= count <= 10, count)

    def test_both_containers_are_required(self):
        for key in ("target", "replacements"):
            self.assertIsNotNone(purity_issue({name: value for name, value in SPLIT.items() if name != key}), key)
            for wrong in (None, "zq9", 3, True, [], (PART, PART)):
                self.refuse(**{key: wrong})
        self.refuse(replacements={"0": PART, "1": PART})

    def test_foreign_keys_count_even_when_null(self):
        for key in ("zq9", "replacements", "intent", 5, None):
            self.refuse(target={**SPLIT["target"], key: None})
            self.refuse(replacements=[PART, {**PART, key: None}])
        self.refuse(zq9=None)

    def test_every_replacement_is_checked(self):
        for wrong in (None, "zq9", [PART], {}, {"amount": 4}, {"kind": "income"}):
            self.refuse(replacements=[PART, wrong])
            self.refuse(replacements=[wrong, PART])
        for amount in (None, 0, 0.0, -1, True, "4", math.nan, math.inf, [4], {"x": 4}):
            self.refuse(replacements=[PART, {**PART, "amount": amount}])
        for kind in (None, "", "Expense", "zq9", 1, ["expense"], {"expense": 1}):
            self.refuse(replacements=[PART, {**PART, "kind": kind}])
        for amount in (0.01, 10**5000):
            self.assertIsNone(purity_issue({**SPLIT, "replacements": [PART, {**PART, "amount": amount}]}))

    def test_nested_types(self):
        wrongs = {**dict.fromkeys(("kind", "note", "dateISO", "paymentMethod"), (1, True, ["zq9"], {"zq9": 1})),
                  "categoryIndex": (1.0, "1", False, [1]), "amount": ("1", True, math.nan, -math.inf, [1])}
        self.assertEqual(wrongs.keys(), TARGET_FIELDS.keys() | REPLACEMENT_FIELDS.keys())
        for field, values in wrongs.items():
            for wrong in values:
                self.assertFalse(has_field_types({field: wrong}, TARGET_FIELDS), (field, wrong))
                self.refuse(target={**SPLIT["target"], field: wrong})
                self.refuse(replacements=[{**PART, field: wrong}, PART])

    def test_field_types_ignore_missing_null_and_unlisted_fields(self):
        for record in ({}, {"note": None}, {"zebra": 1, 5: []}, {"amount": -2, "note": ""}):
            self.assertTrue(has_field_types(record, TARGET_FIELDS), record)


class MultiRecordTest(OfflineTestCase):
    def refuse(self, records):
        issue = purity_issue({**MULTI, "records": records})
        self.assertIsNotNone(issue, records)
        self.assertNotIn("zq9", issue)

    def test_records_must_be_a_list_of_2_to_10(self):
        for count in range(13):
            pure = purity_issue({**MULTI, "records": [PART] * count}) is None
            self.assertIs(pure, 2 <= count <= 10, count)
        for wrong in (None, "zq9", 3, True, {"0": PART, "1": PART}, (PART, PART)):
            self.refuse(wrong)
        self.assertIsNotNone(purity_issue({"intent": "multi_record"}))

    def test_entries_follow_the_rules_of_a_replacement(self):
        wrongs = [None, "zq9", [PART], {}, {**PART, "zq9": None}, {**PART, "suggestRecurring": None}, {**PART, 5: None},
                  *({**PART, "amount": wrong} for wrong in (None, 0, -1, True, "4", math.nan, math.inf, [4])),
                  *({**PART, "kind": wrong} for wrong in (None, "", "zq9", 1, ["expense"], {"expense": 1})),
                  *({**PART, field: wrong} for field in ("note", "dateISO", "paymentMethod") for wrong in (1, ["zq9"])),
                  *({**PART, "categoryIndex": wrong} for wrong in (1.0, "1", False))]
        for wrong in wrongs:
            for order in ([PART, wrong], [wrong, PART]):
                self.refuse(order)
                split = purity_issue({**SPLIT, "replacements": order})
                self.assertEqual(split.replace("replacement", "record"), purity_issue({**MULTI, "records": order}))
        self.assertIsNone(purity_issue({**MULTI, "records": [{**dict.fromkeys(REPLACEMENT_FIELDS), **PART}] * 2}))
        self.assertIsNone(purity_issue({**MULTI, "records": [PART, {**PART, "amount": 10**5000}]}))

    def test_only_a_transfer_of_multi_record_may_not_hold_a_category(self):
        for kind, index, pure in (("transfer", 3, False), ("transfer", None, False), ("expense", 3, True),
                                  ("expense", None, True), ("income", 3, True), ("income", None, True)):
            entry = {"amount": 4, "kind": kind, "categoryIndex": index}
            for order in ([PART, entry], [entry, PART]):
                self.assertIs(purity_issue({**MULTI, "records": order}) is None, pure, entry)
                self.assertIsNone(purity_issue({**SPLIT, "replacements": order}), entry)
        self.assertIsNone(purity_issue({**MULTI, "records": [PART, {"amount": 4, "kind": "transfer"}]}))

    def test_the_transfer_rule_comes_after_the_shared_rules(self):
        transfer = {"amount": 4, "kind": "transfer", "categoryIndex": 3}
        self.assertEqual(purity_issue({**MULTI, "records": [transfer, None]}),
                         purity_issue({**MULTI, "records": [PART, None]}))
