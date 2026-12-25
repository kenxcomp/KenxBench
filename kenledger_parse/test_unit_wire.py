"""Boundaries of the wire tables and the purity check."""
from benchmarks.testkit import OfflineTestCase
from kenledger_parse.scoring import _FIELD_TYPES
from kenledger_parse.wire import INTENT_KEYS, purity_issue

BOOK = {"intent": "book_create", "bookName": "Fern Diary"}


class WireTest(OfflineTestCase):
    def test_every_intent_accepts_its_own_null_keys_and_no_other(self):
        every_key = frozenset().union(*INTENT_KEYS.values())
        for intent, allowed in INTENT_KEYS.items():
            draft = {**dict.fromkeys(allowed), "intent": intent}
            if intent == "book_create":
                draft["initialAccountName"] = "Jar"  # its dependent keys may not be present without it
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
