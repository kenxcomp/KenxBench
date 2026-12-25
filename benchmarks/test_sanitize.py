from dataclasses import replace
import json

from benchmarks import HARNESS_VERSION, SCHEMA_VERSION
from benchmarks.catalog import Model
from benchmarks.sanitize import Corpus, SanitizationError, dump_board, validate
from benchmarks.testkit import OfflineTestCase


MODEL = Model(
    "synthetic-orchard-parser", "Orchard", "Example Lab", "orchard-v1", "openai",
    "https://provider.example/v1", "TEST_TOKEN", None,
)
SUITE = "kenledger_parse"
MARKDOWN = """# Parse leaderboard

## KenLedger parse

| Model | Accuracy (%) |
| --- | ---: |
| Orchard | 90.00 |
"""
PROMPT = "Sort the imaginary scarlet apricot receipts by type"
INPUT = "One unusually large violet quince for the picnic"
OUTPUT = "Two imaginary cobalt lemons were placed in storage"
SHORT = "Plum"
LOADED = "loaded" + "-synthetic-material"
CORPUS = Corpus(prompts=(PROMPT,), inputs=(INPUT, SHORT), outputs=(OUTPUT,))


def clean_board():
    metrics = {
        "requests": 1, "successes": 1, "error_rate": 0,
        "accuracy_pct": 90, "p50_ms": 120, "avg_ms": 120, "p95_ms": 120,
        "usd_per_1k_requests": None, "usage_missing": False, "cost_estimated": False,
        "schema_valid_rate": 1, "bare_json_rate": 1, "leak_prevention_pass": None,
        "intent_accuracy_pct": None, "field_accuracy_pct": None,
        "hallucination_rate": None, "strict_schema_pass_rate": None,
        "meets_threshold": True, "pareto_optimal": None,
    }
    return {
        "schema_version": SCHEMA_VERSION, "generated_at": "2026-01-15T12:30:00Z",
        "harness_version": HARNESS_VERSION, "accuracy_threshold_pct": 85.0,
        "suites": [{"id": SUITE, "label": "KenLedger parse", "case_count": 1, "repeats": 1,
                    "fixture_digest": "abcdef123456"}],
        "models": [{
            "id": MODEL.id, "label": MODEL.label, "provider": MODEL.provider,
            "api_model": MODEL.api_model, "protocol": MODEL.protocol, "input_usd_per_1m": None,
            "output_usd_per_1m": None, "pricing_as_of": None,
            "results": {"kenotex_parse": None, SUITE: metrics},
        }],
    }


class SanitizeTests(OfflineTestCase):
    def assert_refused(self, board, markdown=MARKDOWN, *, planted=None, model=MODEL, corpus=CORPUS):
        with self.assertRaises(SanitizationError) as caught:
            validate(board, markdown, catalog={model.id: model}, corpus=corpus, secrets=(LOADED,))
        if planted is not None:
            self.assertNotIn(planted, str(caught.exception))
            self.assertNotIn(planted, repr(caught.exception.violations))
            for rule, where in caught.exception.violations:
                self.assertNotIn(planted, rule)
                self.assertNotIn(planted, where)

    def test_clean_board_passes_when_raw_answer_names_its_own_catalog_id(self):
        board = clean_board()
        corpus = replace(CORPUS, outputs=(OUTPUT, "Selected " + MODEL.id))
        markdown = MARKDOWN + "\nModel ID " + MODEL.id + "\n"
        self.assert_accepted(board, markdown=markdown, corpus=corpus)
        encoded = dump_board(board)
        self.assertTrue(encoded.startswith('{\n  "'))
        self.assertTrue(encoded.endswith("\n"))
        self.assertEqual(json.loads(encoded), board)

    def test_json_shape_provenance_and_recomputed_flags_refuse_tampering(self):
        for mutation in ("unknown key", "free label", "Pareto", "threshold", "NaN", "infinity",
                         "out of range", "boolean request count", "missing key"):
            with self.subTest(mutation=mutation):
                board = clean_board()
                model = board["models"][0]
                result = model["results"][SUITE]
                planted = None
                if mutation == "unknown key":
                    planted = "unexpectedPrivateField"
                    result[planted] = 7
                elif mutation == "free label":
                    planted = "Uncatalogued Orchard Tag"
                    model["label"] = planted
                elif mutation == "Pareto":
                    result["pareto_optimal"] = True
                elif mutation == "threshold":
                    result["meets_threshold"] = False
                elif mutation == "NaN":
                    result["p50_ms"] = float("nan")
                elif mutation == "infinity":
                    result["avg_ms"] = float("inf")
                elif mutation == "out of range":
                    result["accuracy_pct"] = 101
                elif mutation == "boolean request count":
                    result["requests"] = True
                elif mutation == "missing key":
                    del result["bare_json_rate"]
                self.assert_refused(board, planted=planted)

    def test_content_violations_are_refused_and_redacted_on_each_surface(self):
        specimens = (
            ("non ASCII", "虚构杏子"),
            ("key format", "sk-" + "aB42" * 10),
            ("bearer token", "Bearer " + "ordinary.synthetic.token"),
            ("private key header", "-----BEGIN " + "PRIVATE KEY-----"),
            ("loaded key", LOADED),
            ("URL", "https://" + "unlisted.example/orchard"),
            ("IP address", ".".join(("192", "0", "2", "18"))),
            ("localhost", "local" + "host"),
            ("local name", "orchard." + "local"),
            ("internal name", "orchard." + "internal"),
            ("LAN name", "orchard." + "lan"),
            ("Unix path", "/synthetic/orchard/receipt"),
            ("home path", "~/synthetic/orchard"),
            ("Windows path", "C:" + r"\synthetic\orchard\receipt"),
            ("prompt run", PROMPT[5:25]),
            ("input run", INPUT[5:25]),
            ("output run", OUTPUT[5:25]),
            ("folded prompt run", "   ".join(PROMPT[5:25].upper().split(" "))),
            ("folded input run", "  ".join(INPUT[5:25].upper().split(" "))),
            ("folded output run", "\t".join(OUTPUT[5:25].upper().split(" "))),
            ("whole short input", SHORT),
        )
        for label, planted in specimens:
            with self.subTest(rule=label, surface="Markdown"):
                self.assert_refused(clean_board(), MARKDOWN + "\n" + planted + "\n", planted=planted)
            with self.subTest(rule=label, surface="JSON"):
                board = clean_board()
                board["models"][0]["label"] = planted
                self.assert_refused(board, planted=planted)

    def test_catalog_provenance_does_not_authorize_a_loaded_secret_or_internal_name(self):
        for planted in (
            LOADED, "orchard." + "internal", "local" + "host", "sk-" + "X2b9" * 10,
            "Bearer " + "ordinary.synthetic.token", "-----BEGIN " + "PRIVATE KEY-----",
            "https://" + "unlisted.example/orchard", ".".join(("192", "0", "2", "18")),
            "/synthetic/orchard/receipt",
        ):
            with self.subTest(planted=planted):
                board = clean_board()
                board["models"][0]["label"] = planted
                self.assert_refused(board, planted=planted, model=replace(MODEL, label=planted))

    def test_corpus_scan_rejects_collisions_with_otherwise_valid_json_fields(self):
        board = clean_board()
        date = board["generated_at"]
        digest = board["suites"][0]["fixture_digest"]
        for source, corpus, planted in (
            ("prompt", Corpus(prompts=(f"Sample starts at {date}.",)), date),
            ("input", Corpus(inputs=(digest,)), digest),
            ("output", Corpus(outputs=(f"Recorded at {date.lower()}.",)), date),
        ):
            with self.subTest(source=source):
                self.assert_refused(board, corpus=corpus, planted=planted)

    def assert_accepted(self, board, *, markdown=MARKDOWN, corpus=CORPUS):
        try:
            validate(board, markdown, catalog={MODEL.id: MODEL}, corpus=corpus, secrets=(LOADED,))
        except SanitizationError as error:
            self.fail(f"Valid board rejected: {error}")

    def test_diagnostic_fields_are_required_nullable_and_range_checked(self):
        fields = {
            "intent_accuracy_pct": 100, "field_accuracy_pct": 100,
            "hallucination_rate": 1, "strict_schema_pass_rate": 1,
        }
        for key, high in fields.items():
            for value in (None, 0, high, high / 3):
                with self.subTest(key=key, accepted=value):
                    board = clean_board()
                    precision = 2 if high == 100 else 4
                    board["models"][0]["results"][SUITE][key] = None if value is None else round(value, precision)
                    self.assert_accepted(board)
            for value in (-0.01, high + 0.01, True, False, "0", [], {}, float("nan"), float("inf")):
                with self.subTest(key=key, refused=value):
                    board = clean_board()
                    board["models"][0]["results"][SUITE][key] = value
                    self.assert_refused(board)
            with self.subTest(key=key, missing=True):
                board = clean_board()
                del board["models"][0]["results"][SUITE][key]
                self.assert_refused(board)

    def test_kenotex_diagnostics_must_all_be_null_even_with_a_legacy_harness(self):
        board = clean_board()
        board["harness_version"] = 1
        board["suites"][0].update(id="kenotex_parse", label="Kenotex parse")
        results = board["models"][0]["results"]
        results["kenotex_parse"], results[SUITE] = results[SUITE], None
        self.assert_accepted(board)
        for key in ("intent_accuracy_pct", "field_accuracy_pct", "hallucination_rate", "strict_schema_pass_rate"):
            with self.subTest(key=key):
                results["kenotex_parse"][key] = 0
                self.assert_refused(board)
                results["kenotex_parse"][key] = None

    def test_schema_version_one_is_refused_even_with_valid_v1_shape(self):
        board = clean_board()
        board["schema_version"] = 1
        board["harness_version"] = 1
        for key in ("intent_accuracy_pct", "field_accuracy_pct", "hallucination_rate", "strict_schema_pass_rate"):
            del board["models"][0]["results"][SUITE][key]
        self.assert_refused(board)
