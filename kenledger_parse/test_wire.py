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
    "multi_record": "records",
}


def split_draft():
    return {
        "intent": "split_replace", "target": {"note": "Paper lantern kit"},
        "replacements": [{"amount": 5, "kind": "expense"}, {"amount": 8, "kind": "income"}],
    }


def multi_draft():
    return {
        "intent": "multi_record",
        "records": [{"amount": 5, "kind": "expense"}, {"amount": 8, "kind": "income"}],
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
            if intent not in {"split_replace", "multi_record"}:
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
                        if intent == "split_replace":
                            draft = split_draft()
                        elif intent == "multi_record":
                            draft = multi_draft()
                        else:
                            draft = {"intent": intent}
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

    def test_kl15_multi_record_requires_exact_shape_and_pure_entries(self):
        base = multi_draft()
        expense, income = base["records"]
        optional = {"dateISO": "2024-03-15", "note": "Felt comet", "paymentMethod": "tokens"}
        for label, entries in (
            ("minimal two", base["records"]),
            ("full ten", [
                {**expense, **optional, "categoryIndex": 3},
                {**income, **optional, "categoryIndex": 4},
                {**optional, "amount": 0.5, "kind": "transfer"},
            ] + [{**expense, **optional, "categoryIndex": 3}] * 7),
            ("optional nulls", [
                {**item, **dict.fromkeys((*optional, "categoryIndex"))}
                for item in (expense, income)
            ]),
        ):
            with self.subTest(accepted=label):
                self.assertIsNone(purity_issue({**base, "records": entries}))

        self.assertIsNotNone(purity_issue({"intent": "multi_record"}))
        for records in (None, {}, "Comet", [], [expense], [expense] * 11, [expense, None]):
            with self.subTest(records=records):
                self.assertIsNotNone(purity_issue({**base, "records": records}))
        for field in ("target", "replacements", "suggestRecurring", "inventedCometKey"):
            for value in (None, "Comet"):
                with self.subTest(foreign=field, value=value):
                    self.assertIsNotNone(purity_issue({**base, field: value}))
                    self.assertIsNotNone(purity_issue({
                        **base, "records": [expense, {**income, field: value}],
                    }))

        for field in ("amount", "kind"):
            with self.subTest(missing=field):
                incomplete = {key: value for key, value in income.items() if key != field}
                self.assertIsNotNone(purity_issue({**base, "records": [expense, incomplete]}))
        for field, values in (
            ("amount", (None, 0, -1, True, "8", float("nan"), float("inf"))),
            ("kind", (None, "exchange", [], True)),
            ("dateISO", (7,)), ("categoryIndex", (True, 2.0, "2")),
            ("note", ([],)), ("paymentMethod", ({},)),
        ):
            for value in values:
                with self.subTest(field=field, value=value):
                    self.assertIsNotNone(purity_issue({
                        **base, "records": [expense, {**income, field: value}],
                    }))

    def test_kl15_transfer_category_presence_is_specific_to_multi_record(self):
        base = multi_draft()
        expense = base["records"][0]
        transfer = {"amount": 8, "kind": "transfer"}
        with self.subTest(category="absent"):
            self.assertIsNone(purity_issue({**base, "records": [expense, transfer]}))
        for category in (3, None):
            with self.subTest(category=category):
                entries = [expense, {**transfer, "categoryIndex": category}]
                self.assertIsNotNone(purity_issue({**base, "records": entries}))
                self.assertIsNone(purity_issue({**split_draft(), "replacements": entries}))

    def test_kl15_records_are_foreign_to_all_older_intents(self):
        for intent in WIRE_KEYS.keys() - {"multi_record"}:
            base = split_draft() if intent == "split_replace" else {"intent": intent}
            with self.subTest(intent=intent):
                self.assertIsNone(purity_issue(base))
                for records in (None, multi_draft()["records"]):
                    self.assertIsNotNone(purity_issue({**base, "records": records}))
