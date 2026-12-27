from benchmarks.testkit import OfflineTestCase
from kenledger_parse.scoring import score_case


def scenario(tag, intent, expectations, clean, wrong_fields, lost):
    answer = {"intent": intent, **clean}
    return (tag, {"intent": intent, "strict_intent_schema": True, **expectations},
            answer, {**answer, **wrong_fields}, set(lost.split()))


def book(tag, name, expectations, clean, wrong_fields, lost):
    return scenario(tag, "book_create", {"book_name": name, **expectations},
                    {"bookName": name, **clean}, wrong_fields, lost)


LANTERN_TARGET = {
    "dateISO": "2024-03-15", "note": "Paper Lantern Kit", "kind": "expense", "categoryIndex": 6,
}
LANTERN_REPLACEMENTS = [
    {"amount": 7, "kind": "expense", "note": "Wire frame"},
    {"amount": 3.25, "kind": "expense", "note": "Paper sleeve"},
    {"amount": 2, "kind": "expense", "note": "Cotton cord"},
]


COMET = {"amount": 5, "kind": "expense", "note": "Felt comet"}
MOON = {"amount": 7, "kind": "expense", "note": "Silver moon"}
STAR = {"amount": 3, "kind": "expense", "note": "Paper star"}
RECORD_FOREIGN_KEYS = ["records", "target", "replacements"]


SCENARIOS = (
    book("A1", "Fern Journal",
         {"currency_null": True, "initial_account_name_null": True, "initial_account_kind_null": True,
          "initial_balance_null": True, "initial_is_debt_null": True},
         {}, {"currency": "EUR"}, "currency_null"),
    book("A2", "Paper Boats", {"currency": "CAD", "initial_account_name_null": True},
         {"currency": "CAD"}, {"currency": "USD"}, "currency"),
    book("A3", "Mint Stationery",
         {"initial_account_name": "Mint Jar", "initial_account_kind": "asset",
          "initial_balance_null": True, "currency_null": True},
         {"initialAccountName": "Mint Jar", "initialAccountKind": "asset"},
         {"initialBalance": 0}, "initial_balance_null"),
    book("A4", "Bee Almanac",
         {"currency": "USD", "initial_account_name": "Wax Tin", "initial_account_kind": "asset",
          "initial_balance": 13.25},
         {"currency": "USD", "initialAccountName": "Wax Tin", "initialAccountKind": "asset",
          "initialBalance": 13.25},
         {"initialBalance": "13.25"}, "initial_balance"),
    book("A5", "Silver Kites",
         {"initial_account_name": "Kite Card", "initial_account_kind": "credit",
          "initial_balance": 19, "initial_is_debt": True},
         {"initialAccountName": "Kite Card", "initialAccountKind": "credit",
          "initialBalance": 19, "initialIsDebt": True},
         {"initialIsDebt": False}, "initial_is_debt"),
    scenario("A6", "book_create",
             {"book_name_null": True, "currency_null": True, "initial_account_name_null": True},
             {}, {"bookName": "Untitled"}, "book_name_null"),
    book("B1", "Pottery Supplies", {"initial_account_name_null": True, "initial_account_kind_null": True},
         {}, {"initialAccountName": "Pottery", "initialAccountKind": "asset"},
         "initial_account_name_null initial_account_kind_null"),
    book("B2", "Oslo Postcards", {"currency_null": True}, {}, {"currency": "NOK"}, "currency_null"),
    book("B3", "Cash Drawer Tales", {"initial_account_name_null": True, "initial_account_kind_null": True},
         {}, {"initialAccountName": "Cash Drawer", "initialAccountKind": "asset"},
         "initial_account_name_null initial_account_kind_null"),
    book("B4", "Tiny Loom", {"initial_account_name_null": True, "initial_balance_null": True},
         {}, {"initialAccountName": "Default", "initialBalance": 0},
         "initial_account_name_null initial_balance_null"),
    book("B5", "Amber Maps",
         {"initial_account_name": "Map Tin", "initial_balance_null": True, "initial_is_debt_null": True},
         {"initialAccountName": "Map Tin"}, {"initialBalance": 0, "initialIsDebt": False},
         "initial_balance_null initial_is_debt_null"),
    book("B6", "Studio 24", {"initial_account_name_null": True, "initial_balance_null": True},
         {}, {"initialBalance": 24}, "initial_balance_null strict_intent_schema"),
    book("B7", "Juniper", {"initial_account_name": "Juniper", "currency_null": True},
         {"initialAccountName": "Juniper"}, {"initialAccountName": None}, "initial_account_name"),
    book("B8", "Iris Workshop",
         {"initial_account_name": "Iris Cash", "initial_account_kind": "asset", "initial_balance": 12},
         {"initialAccountName": "Iris Cash", "initialAccountKind": "asset", "initialBalance": 12,
          "initialIsDebt": False},
         {"initialIsDebt": True}, "strict_intent_schema"),
    scenario("C1", "account_create",
             {"account_name": "Paint Jar", "account_kind": "asset", "forbid_keys": ["bookName"]},
             {"accountName": "Paint Jar", "accountKind": "asset"}, {"bookName": None},
             "forbid_keys strict_intent_schema"),
    scenario("C2", "compound_create_transfer",
             {"target_kind": "book", "target_name": "Clay Shelf", "amount": 8,
              "source_account_name": "Kiln Tin", "target_currency_null": True},
             {"targetKind": "book", "targetName": "Clay Shelf", "amount": 8,
              "sourceAccountName": "Kiln Tin"},
             {"targetCurrency": "EUR"}, "target_currency_null"),
    scenario("C3", "cross_book_transfer",
             {"amount": 17, "source_book_name": "Velvet", "destination_book_name": "Linen",
              "destination_account_name": "Thread Tin", "forbid_keys": ["targetName"]},
             {"amount": 17, "sourceBookName": "Velvet", "destinationBookName": "Linen",
              "destinationAccountName": "Thread Tin"},
             {"targetName": "Linen"}, "forbid_keys strict_intent_schema"),
    scenario("C4", "account_update",
             {"account_name": "Studio Card", "credit_limit": 320, "statement_day": 7, "due_day": 22,
              "forbid_keys": ["amount"]},
             {"accountName": "Studio Card", "creditLimit": 320, "statementDay": 7, "dueDay": 22},
             {"creditLimit": None, "amount": 320}, "credit_limit forbid_keys strict_intent_schema"),
    scenario("C5", "record", {"kind": "expense", "amount": 5, "forbid_keys": ["bookName"]},
             {"kind": "expense", "amount": 5, "note": "Pencil for Fern Journal"},
             {"intent": "cancel"}, "intent"),
    scenario("D1", "record", {"kind": "expense", "amount": 7, "category_index_in": [21]},
             {"kind": "expense", "amount": 7, "categoryIndex": 21},
             {"categoryIndex": 20}, "category_index_in"),
    scenario("D2", "record", {"category_index_in": [41, 42]}, {"categoryIndex": 42},
             {"categoryIndex": 43}, "category_index_in"),
    scenario("D3", "record", {"amount": 4, "allowed_keys": ["intent", "amount", "note"]},
             {"amount": 4}, {"targetName": None}, "allowed_keys strict_intent_schema"),
    book("D4", "Bronze Leaves", {"forbid_keys": ["amount", "dateISO", "categoryIndex"]},
         {}, {"amount": None, "dateISO": None, "categoryIndex": None},
         "forbid_keys strict_intent_schema"),
    scenario("E1", "split_replace",
             {"split_target_date": "2024-03-15", "split_target_note_contains": ["paper", "lantern kit"],
              "split_target_kind": "expense", "split_target_category_index_in": [6],
              "split_target_amount_null": True, "replacements_count": 3,
              "replacements_match": [
                  {"amount": 2, "note_contains": "cord"},
                  {"amount": 7, "note_contains": "frame"},
                  {"amount": 3.25, "note_contains": "sleeve"},
              ]},
             {"target": LANTERN_TARGET, "replacements": LANTERN_REPLACEMENTS},
             {"target": {**LANTERN_TARGET, "amount": 19}, "replacements": LANTERN_REPLACEMENTS[:2]},
             "split_target_amount_null replacements_count replacements_match"),
    scenario("E2", "correct", {"amount": 6, "forbid_keys": ["target", "replacements"]},
             {"amount": 6, "note": "Tin whistle"}, {"target": None, "replacements": None},
             "forbid_keys strict_intent_schema"),
    scenario("E3", "cancel", {"forbid_keys": ["target", "replacements"]},
             {"note": "Felt moon"}, {"target": None, "replacements": None},
             "forbid_keys strict_intent_schema"),
    scenario("F1", "multi_record",
             {"records_count": 3, "records_match": [
                 {"amount": 5, "note_contains": "comet"}, {"amount": 7, "note_contains": "moon"},
                 {"amount": 3, "note_contains": "star"},
             ]},
             {"records": [COMET, MOON, STAR]}, {"records": [COMET, MOON]},
             "records_count records_match"),
    scenario("F2", "record",
             {"kind": "expense", "amount": 12, "payment_method": "tokens", "category_index_in": [6],
              "forbid_keys": RECORD_FOREIGN_KEYS},
             {"kind": "expense", "amount": 12, "paymentMethod": "tokens", "categoryIndex": 6},
             {"records": None}, "forbid_keys strict_intent_schema"),
    scenario("F3", "multi_record",
             {"records_count": 2, "records_match": [
                 {"amount": 8, "note_contains": "comet"}, {"amount": 7, "note_contains": "moon"},
             ]},
             {"records": [{**COMET, "amount": 8}, MOON]},
             {"records": [COMET, {**MOON, "amount": 8}]}, "records_match"),
    scenario("F4", "multi_record",
             {"records_count": 3, "records_match": [
                 {"amount": 5, "note_contains": "comet"}, {"amount": 7, "note_contains": "moon"},
                 {"amount": 3, "note_contains": "star"},
             ]},
             {"records": [COMET, MOON, STAR]}, {"records": [STAR]},
             "records_count records_match strict_intent_schema"),
    scenario("F5", "record",
             {"kind": "expense", "amount": 3, "payment_method": "tokens", "forbid_keys": RECORD_FOREIGN_KEYS},
             {"kind": "expense", "amount": 3, "paymentMethod": "tokens"},
             dict.fromkeys(RECORD_FOREIGN_KEYS), "forbid_keys strict_intent_schema"),
    scenario("F6", "split_replace",
             {"split_target_date": "2024-03-15", "split_target_note_contains": "lantern kit",
              "split_target_amount_null": True, "replacements_count": 3, "replacements_match": [
                  {"amount": 7, "note_contains": "frame"}, {"amount": 3.25, "note_contains": "sleeve"},
                  {"amount": 2, "note_contains": "cord"},
              ], "forbid_keys": ["records"]},
             {"target": LANTERN_TARGET, "replacements": LANTERN_REPLACEMENTS},
             {"records": None}, "forbid_keys strict_intent_schema"),
)


class ScenarioTests(OfflineTestCase):
    def test_kl21_all_32_groups_award_full_clean_credit_and_exact_wrong_answer_losses(self):
        tags = {f"{prefix}{index}" for prefix, count in (("A", 6), ("B", 8), ("C", 5), ("D", 4), ("E", 3), ("F", 6))
                for index in range(1, count + 1)}
        self.assertEqual(len(SCENARIOS), 32)
        self.assertEqual({tag for tag, *_ in SCENARIOS}, tags)
        for tag, expected, clean, wrong, lost in SCENARIOS:
            with self.subTest(group=tag, answer="clean"):
                self.assertEqual(score_case(clean, expected, tag)[:2], (len(expected), len(expected)))
            with self.subTest(group=tag, answer="wrong"):
                self.assertEqual(score_case(wrong, expected, tag)[:2], (len(expected) - len(lost), len(expected)))
            for key, value in expected.items():
                with self.subTest(group=tag, answer="wrong", key=key):
                    self.assertEqual(score_case(wrong, {key: value}, tag)[:2], (int(key not in lost), 1))
