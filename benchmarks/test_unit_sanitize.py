"""Boundaries of the validator: scan patterns, folding and the closed shape."""
import copy
import json

from benchmarks import catalog, publish, sanitize
from benchmarks.metrics import Sample, aggregate, with_flags
from benchmarks.testkit import OfflineTestCase

MODELS = catalog.parse_catalog({"schema_version": 1, "models": [
    {"id": name, "label": f"Fern Model {name.title()} Extended", "provider": "Fern Lab", "api_model": f"lab/{name}",
     "protocol": "openai", "base_url": "https://api.fern.example", "api_key_env": "OPENAI_API_KEY",
     "pricing": {"input_usd_per_1m": 1, "output_usd_per_1m": 2, "as_of": "2031-01-02",
                 "source_url": "https://fern.example"}} for name in ("alpha", "beta")]})
CORPUS = sanitize.Corpus(prompts=("Invented rules: always answer with one envelope.",), inputs=("water the fern",),
                         outputs=('{"tasks": []}',))


def make_board():
    samples = [Sample(True, 200, 120, 100, 50, True, True, 1.0, 1.0, None)] * 2
    rows = with_flags({name: aggregate(samples, model.pricing) for name, model in MODELS.items()}, 85.0)
    return {
        "schema_version": 2, "generated_at": "2031-01-03T10:20:30Z", "harness_version": 1, "accuracy_threshold_pct": 85.0,
        "suites": [{"id": "kenotex_parse", "label": "Kenotex parse", "case_count": 1, "repeats": 2,
                    "fixture_digest": "0123456789ab"}],
        "models": [{"id": name, "label": model.label, "provider": model.provider, "api_model": model.api_model,
                    "protocol": "openai", "input_usd_per_1m": 1.0, "output_usd_per_1m": 2.0, "pricing_as_of": "2031-01-02",
                    "results": {"kenotex_parse": rows[name], "kenledger_parse": None}} for name, model in MODELS.items()],
    }


class ValidateTest(OfflineTestCase):
    def violations(self, board=None, markdown=None, corpus=CORPUS, secrets=()):
        board = make_board() if board is None else board
        try:
            sanitize.validate(board, publish.render_markdown(make_board()) if markdown is None else markdown,
                              catalog=MODELS, corpus=corpus, secrets=secrets)
        except sanitize.SanitizationError as error:
            self.assertTrue({rule for rule, _ in error.violations} <= set(sanitize.RULES))
            return error.violations
        return []

    def changed(self, path, value):
        board = make_board()
        target = board
        for step in path[:-1]:
            target = target[step]
        target[path[-1]] = value
        return board

    def test_clean_boards_pass(self):
        self.assertEqual(self.violations(), [])
        self.assertEqual(self.violations(corpus=None), [])
        empty = publish.build_board([], MODELS)
        self.assertEqual(self.violations(empty, publish.render_markdown(empty), corpus=sanitize.Corpus()), [])

    def test_shape(self):
        row = ("models", 0, "results", "kenotex_parse")
        for path, value in (
            (("extra",), 1), (("schema_version",), 1), (("harness_version",), 99), (("generated_at",), None),
            (("accuracy_threshold_pct",), 101), (("models",), {}), (("models",), []), (("suites", 0), "x"),
            (("suites", 0, "case_count"), 0), (("models", 0, "extra"), 1), (("models", 0, "label"), 5),
            (("models", 0, "input_usd_per_1m"), None), (("models", 0, "results"), {}), ((*row, "extra"), 1),
            ((*row, "accuracy_pct"), 100.5), ((*row, "accuracy_pct"), float("nan")), ((*row, "requests"), 2.0),
            ((*row, "p50_ms"), None), ((*row, "successes"), 3), ((*row, "usage_missing"), 0),
            ((*row, "usd_per_1k_requests"), 10**12), ((*row, "cost_estimated"), True),
            (("models", 0, "results", "kenledger_parse"), make_board()["models"][0]["results"]["kenotex_parse"]),
        ):
            rules = {rule for rule, _ in self.violations(self.changed(path, value))}
            self.assertIn("shape", rules, path)
        for board in ([], "x", 5, {}):
            self.assertIn(("shape", "$"), self.violations(board))
        self.assertIn(("shape", "markdown"), self.violations(markdown=7))

    def test_diagnostics(self):
        ledger_only = make_board()
        ledger_only["suites"][0].update(id="kenledger_parse", label="KenLedger parse")
        for model in ledger_only["models"]:
            model["results"] = {"kenotex_parse": None, "kenledger_parse": model["results"]["kenotex_parse"]}
        row = ledger_only["models"][0]["results"]["kenledger_parse"]
        for name, high in (("intent_accuracy_pct", 100), ("field_accuracy_pct", 100), ("hallucination_rate", 1),
                           ("strict_schema_pass_rate", 1)):
            where = f"$.models[0].results.kenledger_parse.{name}"
            for value in (0.0, high / 3, high, None):
                row[name] = value
                self.assertEqual(self.violations(ledger_only), [], (name, value))
            for value in (-0.01, high + 0.01, True, "1", float("nan")):
                row[name] = value
                self.assertIn(("shape", where), self.violations(ledger_only), (name, value))
            row[name] = None
            for value in (0.0, high):  # a suite without counters cannot have measured anything
                found = self.violations(self.changed(("models", 0, "results", "kenotex_parse", name), value))
                self.assertEqual(found, [("shape", f"$.models[0].results.kenotex_parse.{name}")])

    def test_unknown_key_name_is_not_repeated(self):
        found = self.violations(self.changed(("models", 0, "zebra-text"), 1))
        self.assertIn(("shape", "$.models[0]"), found)
        self.assertNotIn("zebra", str(found))

    def test_provenance(self):
        for path, value in ((("models", 0, "label"), "Other"), (("models", 0, "id"), "ghost"),
                            (("models", 0, "provider"), "Fern"), (("suites", 0, "label"), "Other"),
                            (("suites", 0, "fixture_digest"), "0123456789AB"), (("generated_at",), "2031-02-30T00:00:00Z"),
                            (("generated_at",), "yesterday"), (("models", 0, "pricing_as_of"), "2031-13-01")):
            where = "$" + "".join(f"[{step}]" if isinstance(step, int) else f".{step}" for step in path)
            self.assertIn(("provenance", where), self.violations(self.changed(path, value)))

    def test_flags_are_recomputed(self):
        path = ("models", 1, "results", "kenotex_parse", "pareto_optimal")
        self.assertEqual(self.violations(self.changed(path, None)),
                         [("flags", "$.models[1].results.kenotex_parse.pareto_optimal")])
        found = self.violations(self.changed(("models", 0, "results", "kenotex_parse", "meets_threshold"), False))
        self.assertEqual([rule for rule, _ in found], ["flags"])

    def test_a_later_catalog_price_does_not_matter(self):
        self.assertEqual(self.violations(self.changed(("models", 0, "input_usd_per_1m"), 9.0)), [])

    def test_content_rules_in_both_files(self):
        planted = {
            "non_ascii": ("\u4e70\u83dc", "caf\u00e9", "a\tb"),
            "secret": ("sk-" + "a1b2" * 6, "Bearer " + "q9" * 8, "loaded value"),
            "network": ("https://fern.example", "HTTP://x", "10.0.0.7.", "localhost:80", "db.internal", "nas.local",
                        "fe80::1", "at ::1", "[2001:db8::7]:80"),
            "path": ("/Users/someone", "see (/etc/x)", "~/notes", "~root/x", "C:\\temp", "d:/temp", "\\\\host\\share",
                     "\n/srv/data"),
            "corpus": ("WATER  the\nfern", "always answer with ONE envelope"),
        }
        clean = publish.render_markdown(make_board())
        for rule, texts in planted.items():
            for text in texts:
                with self.subTest(rule=rule, text=text):
                    self.assertIn((rule, "markdown"), self.violations(markdown=clean + text, secrets=["loaded value"]))
                    found = self.violations(self.changed(("models", 0, "label"), text), secrets=["loaded value"])
                    self.assertIn((rule, "json"), found)
                    self.assertNotIn(text, str(sanitize.SanitizationError(found)))

    def test_run_length_boundary(self):
        clean = publish.render_markdown(make_board())
        corpus = sanitize.Corpus(prompts=("zq" * 10,))
        self.assertEqual(self.violations(markdown=clean + "zq" * 9 + "z", corpus=corpus), [])
        self.assertEqual(self.violations(markdown=clean + "zq" * 10, corpus=corpus), [("corpus", "markdown")])

    def test_short_inputs_and_table_rules_do_not_block(self):
        corpus = sanitize.Corpus(prompts=("| --- | --- | --- | --- | --- |",), inputs=("ms",))
        self.assertEqual(self.violations(corpus=corpus), [])

    def test_the_boards_own_wording_does_not_block(self):
        task = {"tasks": [{"deadline": "2031-01-02", "recurrence": None}]}  # the pricing date of every model
        for indent in (None, 2):
            corpus = sanitize.Corpus(outputs=(json.dumps(task, indent=indent),))
            self.assertEqual(self.violations(corpus=corpus), [])
        for word in ("2031", "rate", "cost", "model", "null", "true", "Usage missing", "pareto_optimal"):
            with self.subTest(word=word):
                found = []
                try:
                    sanitize.validate(make_board(), publish.render_markdown(make_board()), catalog=MODELS, secrets=(),
                                      corpus=sanitize.Corpus(inputs=(word,)), fixed_text=publish._FIXED_TEXT)
                except sanitize.SanitizationError as error:
                    found = error.violations
                self.assertEqual(found, [])

    def test_own_wording_excuses_neither_other_inputs_nor_a_broken_shape(self):
        clean = publish.render_markdown(make_board())
        corpus = sanitize.Corpus(inputs=("2031 rent",))
        self.assertEqual(self.violations(markdown=clean + "2031 rent", corpus=corpus), [("corpus", "markdown")])
        found = self.violations(self.changed(("models", 0, "label"), "2031"), corpus=sanitize.Corpus(inputs=("2031",)))
        self.assertIn(("corpus", "json"), found)
        digest = sanitize.Corpus(inputs=("0123456789ab",))
        self.assertEqual(self.violations(corpus=digest), [("corpus", "json")])

    def test_a_model_may_state_its_own_name(self):
        named = sanitize.Corpus(outputs=("I am Fern Model Alpha Extended",))
        self.assertEqual(self.violations(corpus=named), [])

    def test_results_need_a_corpus(self):
        self.assertIn(("corpus", "json"), self.violations(corpus=sanitize.Corpus()))

    def test_validation_changes_nothing(self):
        board = make_board()
        before = copy.deepcopy(board)
        self.violations(board)
        self.assertEqual(board, before)
