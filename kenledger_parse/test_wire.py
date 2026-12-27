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
    "split_replace": "target replacements",
}


def split_draft():
    return {
        "intent": "split_replace", "target": {"note": "Paper lantern kit"},
        "replacements": [{"amount": 5, "kind": "expense"}, {"amount": 8, "kind": "income"}],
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
            if intent != "split_replace":
                for field in fields:
                    with self.subTest(intent=intent, own=field):
                        for value in (None, "Orchard"):
                            draft = {"intent": intent, field: value}
                            if intent == "book_create" and field in {"initialAccountKind", "initialBalance", "initialIsDebt"}:
                                draft["initialAccountName"] = "Seed Jar"
                            self.assertIsNone(purity_issue(draft))
            for field in universe - fields:
                for value in (None, "Orchard"):
                    with self.subTest(intent=intent, foreign=field, value=value):
                        draft = split_draft() if intent == "split_replace" else {"intent": intent}
                        self.assertIsNotNone(purity_issue({**draft, field: value}))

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

    def test_kl8_accepts_minimal_full_and_optional_null_fields(self):
        full = {
            "amount": 5, "kind": "transfer", "dateISO": "2024-03-15",
            "categoryIndex": 3, "note": "Lantern frame", "paymentMethod": "tokens",
        }
        optional = dict.fromkeys(("dateISO", "categoryIndex", "note", "paymentMethod"))
        for label, draft in (
            ("minimal two", split_draft()),
            ("full ten", {
                **split_draft(), "target": {**full, "amount": -5, "kind": "exchange"},
                "replacements": [full] * 10,
            }),
            ("positive fractional amount", {
                **split_draft(), "replacements": [{**full, "amount": 0.5}, full],
            }),
            ("optional nulls", {
                **split_draft(), "target": {**optional, "kind": None, "amount": 0},
                "replacements": [{**full, **optional}, full],
            }),
        ):
            with self.subTest(case=label):
                self.assertIsNone(purity_issue(draft))

    def test_kl8_rejects_impure_split_drafts(self):
        base = split_draft()
        first, second = base["replacements"]
        for field, bad_values in (
            ("target", (None, [], "Lantern", {}, {"amount": None, "note": None})),
            ("replacements", (None, {}, "Lantern", [], [first], [first] * 11, [first, None])),
        ):
            with self.subTest(missing=field):
                self.assertIsNotNone(purity_issue({k: v for k, v in base.items() if k != field}))
            for value in bad_values:
                with self.subTest(field=field, value=value):
                    self.assertIsNotNone(purity_issue({**base, field: value}))

        for value in (None, "Invented lantern mark"):
            for draft in (
                {**base, "lanternExtra": value},
                {**base, "target": {**base["target"], "lanternExtra": value}},
                {**base, "replacements": [first, {**second, "lanternExtra": value}]},
            ):
                with self.subTest(draft=draft):
                    self.assertIsNotNone(purity_issue(draft))

        for field, bad_values in (
            ("amount", (None, 0, -5, True, "5", float("nan"), float("inf"))),
            ("kind", (None, "exchange", [], True)),
        ):
            with self.subTest(missing_entry_field=field):
                incomplete = {k: v for k, v in second.items() if k != field}
                self.assertIsNotNone(purity_issue({**base, "replacements": [first, incomplete]}))
            for value in bad_values:
                with self.subTest(entry_field=field, value=value):
                    self.assertIsNotNone(purity_issue({
                        **base, "replacements": [first, {**second, field: value}],
                    }))

        for field, value in (
            ("dateISO", 7), ("categoryIndex", True), ("categoryIndex", 2.0),
            ("note", []), ("paymentMethod", {}), ("kind", 7),
            ("amount", True), ("amount", "5"), ("amount", float("nan")), ("amount", float("inf")),
        ):
            with self.subTest(target_field=field, value=value):
                self.assertIsNotNone(purity_issue({
                    **base, "target": {"note": "Paper lantern kit", field: value},
                }))
            if field not in {"amount", "kind"}:
                with self.subTest(entry_field=field, value=value):
                    self.assertIsNotNone(purity_issue({
                        **base, "replacements": [first, {**second, field: value}],
                    }))
