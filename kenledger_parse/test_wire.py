from benchmarks.testkit import OfflineTestCase
from kenledger_parse.wire import INTENT_KEYS, purity_issue


RECORD = "amount kind categoryIndex note dateISO paymentMethod suggestRecurring"
ACCOUNT = "accountName accountKind balance isDebt creditLimit statementDay dueDay currency note"
TRANSFER = "amount currency dateISO note sourceBookName sourceAccountName"
WIRE_KEYS = {
    "record": RECORD,
    "cancel": RECORD,
    "correct": RECORD + " periods",
    "installment": RECORD + " periods",
    "recurring": "title amount currency cadence nextChargeDateISO anchorDay categoryIndex paymentMethod note",
    "account_create": ACCOUNT,
    "account_update": ACCOUNT,
    "cross_book_transfer": TRANSFER + " destinationBookName destinationAccountName",
    "compound_create_transfer": TRANSFER + " targetName targetKind targetCurrency initialAccountName",
    "book_create": "bookName currency initialAccountName initialAccountKind initialBalance initialIsDebt",
}


class WireTests(OfflineTestCase):
    def test_intent_table_matches_the_contract(self):
        self.assertEqual(INTENT_KEYS, {
            intent: frozenset(["intent", *keys.split()]) for intent, keys in WIRE_KEYS.items()
        })

    def test_declared_intent_permits_own_keys_and_refuses_every_foreign_key(self):
        universe = set(" ".join(WIRE_KEYS.values()).split()) | {"inventedExtra"}
        for intent, names in WIRE_KEYS.items():
            fields = set(names.split())
            for field in fields:
                with self.subTest(intent=intent, own=field):
                    for value in (None, "Orchard"):
                        draft = {"intent": intent, field: value}
                        if intent == "book_create" and field in {"initialAccountKind", "initialBalance", "initialIsDebt"}:
                            draft["initialAccountName"] = "Seed Jar"
                        self.assertIsNone(purity_issue(draft))
            for field in universe - fields:
                with self.subTest(intent=intent, foreign=field):
                    self.assertIsNotNone(purity_issue({"intent": intent, field: None}))
                    self.assertIsNotNone(purity_issue({"intent": intent, field: "Orchard"}))

    def test_unknown_missing_and_non_string_intents_have_no_schema(self):
        self.assertIsNone(purity_issue({"intent": "record"}))
        for draft in ({}, {"intent": "unknown"}, {"intent": ""}, {"intent": None},
                      {"intent": True}, {"intent": 7}, {"intent": []}, {"intent": {}}):
            with self.subTest(draft=draft):
                self.assertIsNotNone(purity_issue(draft))

    def test_book_account_dependencies_and_asset_debt(self):
        book = {"intent": "book_create"}
        for name in ({}, {"initialAccountName": None}, {"initialAccountName": ""},
                     {"initialAccountName": " \t"}, {"initialAccountName": 7}):
            for field, value in (
                ("initialAccountKind", "asset"), ("initialBalance", 0), ("initialIsDebt", False),
            ):
                with self.subTest(name=name, field=field):
                    for actual in (None, value):
                        self.assertIsNotNone(purity_issue({**book, **name, field: actual}))
                        self.assertIsNone(purity_issue({**book, "initialAccountName": "Jar", field: actual}))
        asset = {**book, "initialAccountName": "Jar", "initialAccountKind": "asset"}
        self.assertIsNotNone(purity_issue({**asset, "initialIsDebt": True}))
        self.assertIsNone(purity_issue({**asset, "initialIsDebt": False}))
        self.assertIsNone(purity_issue({**asset, "initialAccountKind": "credit", "initialIsDebt": True}))
