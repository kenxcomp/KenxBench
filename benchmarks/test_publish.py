from contextlib import redirect_stderr, redirect_stdout
from dataclasses import asdict
from datetime import datetime, timezone
from io import StringIO
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from benchmarks import HARNESS_VERSION
from benchmarks.catalog import Model, Pricing, request_fingerprint
from benchmarks.providers import CallResult, HttpResponse
from benchmarks.raw_documents import RAW_SCHEMA_VERSION
from benchmarks.publish import main, render_markdown
from benchmarks.runner import main as run
from benchmarks.testkit import OfflineTestCase


NOW = datetime(2026, 1, 15, 12, 30, tzinfo=timezone.utc)
SUITE = "kenledger_parse"
PROMPT = "Distribute the synthetic marmalade samples among fictional ledgers."
INPUT = "Record a make-believe quince tart purchase."
OUTPUT = '{"intent":"record","note":"invented violet marzipan receipt"}'
KEY = "fixture" + "-private-catalog-test-value"
PRICING = Pricing(2, 5, "2026-01-15", "https://pricing.example/rates")
MODEL = Model(
    "orchard", "Orchard", "Example Lab", "orchard-v1", "openai",
    "https://provider.example/v1", "TEST_TOKEN", PRICING,
)
SECOND = Model(
    "bakery", "Bakery", "Example Lab", "bakery-v1", "openai",
    "https://provider.example/v1", "TEST_TOKEN", PRICING,
)


def counters(case_id):
    if case_id == "tart":
        return {"intent": [1, 1], "field": [1, 3], "null_guard": [1, 1], "strict_schema": [1, 1]}
    return {"intent": [0, 1], "field": [1, 3], "null_guard": [0, 1], "strict_schema": [0, 0]}


class PublishTests(OfflineTestCase):
    def setUp(self):
        super().setUp()
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True, capture_output=True)
        (self.root / ".gitignore").write_text(
            "secrets/\n*.env\nresults/\npublished/*\n"
            "!published/leaderboard.json\n!published/leaderboard.md\n", encoding="utf-8",
        )
        for name in ("benchmarks", "results", "published", "config"):
            (self.root / name).mkdir()
        (self.root / "config/api_keys.example.env").write_text("TEST_TOKEN=\n", encoding="utf-8")
        self.catalog = self.root / "benchmarks/models.json"
        self.write_catalog(asdict(MODEL), asdict(SECOND))
        self.board_path = self.root / "published/leaderboard.json"
        self.markdown_path = self.root / "published/leaderboard.md"
        self.old_files = (b"old board bytes\r\n", b"old markdown bytes\n")
        self.board_path.write_bytes(self.old_files[0])
        self.markdown_path.write_bytes(self.old_files[1])

    def write_catalog(self, *models):
        self.catalog.write_text(json.dumps({"schema_version": 1, "models": models}), encoding="utf-8")

    def raw(self, model=MODEL, *, suite=SUITE):
        result = CallResult(
            ok=True, http_status=200, latency_ms=120, input_tokens=100, output_tokens=20,
            text=OUTPUT, answer=json.loads(OUTPUT), bare_json=True,
        )
        return {
            "schema_version": RAW_SCHEMA_VERSION, "kind": "parse-raw", "harness_version": HARNESS_VERSION,
            "started_at": "2026-01-15T12:00:00Z", "complete": True, "partial": False, "repeats": 1,
            "suites": {suite: {"fixture_digest": "123456abcdef", "case_count": 2, "cases": [
                {"id": "tart", "system_prompt": PROMPT, "input": INPUT},
                {"id": "pie", "system_prompt": PROMPT, "input": "A fictional lime pie receipt."},
            ]}},
            "models": {model.id: {"request_fingerprint": request_fingerprint(model)}},
            "rows": [
                {"suite": suite, "model": model.id, "case_id": case_id, "round": 1,
                 "result": asdict(result), "schema_valid": True, "leak_pass": None,
                 "earned": earned, "possible": 10, "issues": [],
                 "checks": counters(case_id) if suite == SUITE else None}
                for case_id, earned in (("tart", 9), ("pie", 8))
            ],
        }

    def write_raw(self, name, document):
        path = self.root / "results" / name
        path.write_text(json.dumps(document), encoding="utf-8")
        return str(path.relative_to(self.root))

    def publish(self, *args):
        stderr = StringIO()
        with redirect_stdout(StringIO()), redirect_stderr(stderr):
            status = main(list(args), root=self.root, now=lambda: NOW)
        return status, stderr.getvalue()

    def published_bytes(self):
        return self.board_path.read_bytes(), self.markdown_path.read_bytes()

    def assert_refusal(self, *args, extra_private=()):
        status, stderr = self.publish(*args)
        self.assertEqual(status, 1)
        self.assertEqual(self.published_bytes(), self.old_files)
        for planted in (PROMPT, INPUT, "invented violet marzipan receipt", KEY, *extra_private):
            self.assertNotIn(planted, stderr)
            for document in self.published_bytes():
                self.assertNotIn(planted.encode(), document)

    def test_publish_rebuilds_sorted_board_from_raw_and_renders_matching_markdown(self):
        first = self.write_raw("one.json", self.raw())
        second = self.write_raw("two.json", self.raw(SECOND))
        self.assertEqual(self.publish(first, second, "--accuracy-threshold", "86")[0], 0)
        json_bytes, markdown_bytes = self.published_bytes()
        self.assertNotEqual(json_bytes, self.old_files[0])
        self.assertNotEqual(markdown_bytes, self.old_files[1])
        board = json.loads(json_bytes)
        self.assertEqual(board["accuracy_threshold_pct"], 86)
        self.assertIsNotNone(board["generated_at"])
        self.assertEqual([model["id"] for model in board["models"]], ["bakery", "orchard"])
        self.assertEqual([suite["id"] for suite in board["suites"]], [SUITE])
        markdown = markdown_bytes.decode("ascii")
        self.assertEqual(markdown, render_markdown(board))
        for model in board["models"]:
            metrics = model["results"][SUITE]
            self.assertEqual(metrics["accuracy_pct"], 85)
            self.assertEqual(metrics["usd_per_1k_requests"], 0.3)
            self.assertIs(metrics["pareto_optimal"], True)
            self.assertIs(metrics["meets_threshold"], False)
            self.assertIsNone(model["results"]["kenotex_parse"])
            self.assertIn(model["label"], markdown)
        for planted in (PROMPT, INPUT, "invented violet marzipan receipt", KEY):
            self.assertNotIn(planted.encode(), json_bytes)
            self.assertNotIn(planted.encode(), markdown_bytes)
        self.assertEqual(self.publish(first)[0], 0)
        rebuilt = json.loads(self.board_path.read_bytes())
        self.assertEqual([model["id"] for model in rebuilt["models"]], [MODEL.id])
        self.assertEqual(rebuilt["accuracy_threshold_pct"], 85)
        self.assertIs(rebuilt["models"][0]["results"][SUITE]["meets_threshold"], True)

    def test_fake_provider_run_can_publish_without_copying_raw_text(self):
        path = self.root / "results/fixtures.json"
        path.write_text(json.dumps([{
            "id": "tart", "system_prompt": PROMPT, "input": INPUT, "expected": {"intent": "record"},
        }]), encoding="utf-8")
        key = self.root / "secrets/api_keys.env"
        key.parent.mkdir(mode=0o700)
        key.write_text("TEST_TOKEN=" + KEY + "\n", encoding="utf-8")
        key.chmod(0o600)
        requests = []

        def transport(request, timeout):
            requests.append(request)
            payload = {
                "choices": [{"message": {"content": OUTPUT}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            }
            return HttpResponse(200, {}, json.dumps(payload).encode())

        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            status = run(
                ["--suite", SUITE, "--model", MODEL.id, "--repeats", "1",
                 "--fixtures", f"{SUITE}={path}"],
                root=self.root, transport=transport, clock=lambda: 1, sleep=lambda _: None,
            )
        self.assertEqual(status, 0)
        self.assertEqual(len(requests), 1)
        raw_paths = list((self.root / "results").glob("parse-*.json"))
        self.assertEqual(len(raw_paths), 1)
        self.assertEqual(self.publish(str(raw_paths[0].relative_to(self.root)))[0], 0)
        board, markdown = self.published_bytes()
        self.assertEqual(json.loads(board)["models"][0]["results"][SUITE]["accuracy_pct"], 100)
        for planted in (PROMPT, INPUT, "invented violet marzipan receipt", KEY):
            self.assertNotIn(planted.encode(), board)
            self.assertNotIn(planted.encode(), markdown)

    def test_incomplete_partial_and_corpusless_raw_files_are_refused_atomically(self):
        for variant in ("incomplete", "partial", "no cases", "missing prompt", "unknown case"):
            with self.subTest(variant=variant):
                document = self.raw()
                case = document["suites"][SUITE]["cases"][0]
                if variant == "incomplete":
                    document["complete"] = False
                elif variant == "partial":
                    document["partial"] = True
                elif variant == "no cases":
                    document["suites"][SUITE]["cases"] = []
                elif variant == "missing prompt":
                    del case["system_prompt"]
                elif variant == "unknown case":
                    document["rows"][0]["case_id"] = "unknown"
                self.assert_refusal(self.write_raw("refused.json", document))

    def test_duplicate_model_suite_and_incompatible_runs_are_refused_atomically(self):
        first = self.write_raw("first.json", self.raw())
        for variant in ("duplicate", "digest", "repeats", "harness version"):
            with self.subTest(variant=variant):
                document = self.raw(MODEL if variant == "duplicate" else SECOND)
                if variant == "digest":
                    document["suites"][SUITE]["fixture_digest"] = "fedcba987654"
                elif variant == "repeats":
                    document["repeats"] = 2
                    document["rows"].extend([dict(row, round=2) for row in document["rows"]])
                elif variant == "harness version":
                    document["harness_version"] += 1
                second = self.write_raw("second.json", document)
                self.assert_refusal(first, second)

    def test_changed_request_settings_cannot_publish_old_measurements(self):
        raw = self.write_raw("old-settings.json", self.raw())
        self.write_catalog(dict(asdict(MODEL), max_tokens=MODEL.max_tokens + 1))
        self.assert_refusal(raw)

    def test_full_raw_input_in_non_catalog_board_text_is_refused_atomically(self):
        document = self.raw()
        # Suite labels are fixed publication text and have no model-identity exemption.
        planted = "KenLedger parse"
        document["suites"][SUITE]["cases"][0]["input"] = planted
        self.assert_refusal(self.write_raw("collision.json", document), extra_private=(planted,))

    def test_loaded_key_in_catalog_is_rejected_and_guard_failure_is_also_fatal(self):
        raw = self.write_raw("run.json", self.raw())
        path = self.root / "secrets/api_keys.env"
        path.parent.mkdir(mode=0o700)
        path.write_text("TEST_TOKEN=" + KEY + "\n", encoding="utf-8")
        path.chmod(0o600)
        self.write_catalog(dict(asdict(MODEL), label=KEY))
        self.assert_refusal(raw)
        self.write_catalog(asdict(MODEL))
        path.chmod(0o644)
        self.assert_refusal(raw)

    def test_check_works_without_raw_files_ignores_price_updates_and_rejects_catalog_drift(self):
        raw = self.write_raw("run.json", self.raw())
        self.assertEqual(self.publish(raw)[0], 0)
        before = self.published_bytes()
        self.assertNotEqual(before[0], self.old_files[0])
        (self.root / raw).unlink()
        self.assertEqual(self.publish("--check")[0], 0)
        self.write_catalog(dict(asdict(MODEL), pricing=dict(asdict(PRICING), input_usd_per_1m=3)))
        self.assertEqual(self.publish("--check")[0], 0)
        self.write_catalog(dict(asdict(MODEL), label="Renamed Orchard"))
        self.assertEqual(self.publish("--check")[0], 1)
        self.write_catalog(asdict(SECOND))
        self.assertEqual(self.publish("--check")[0], 1)
        self.assertEqual(self.published_bytes(), before)

    def test_missing_arguments_report_usage_without_writing(self):
        self.assertEqual(self.publish()[0], 2)
        self.assertEqual(self.published_bytes(), self.old_files)

    def test_diagnostics_publish_as_json_and_four_ordered_formatted_columns(self):
        ledger = self.write_raw("ledger.json", self.raw())
        kenotex = self.write_raw("kenotex.json", self.raw(suite="kenotex_parse"))
        self.assertEqual(self.publish(ledger, kenotex)[0], 0)
        board_bytes, markdown = self.published_bytes()
        results = json.loads(board_bytes)["models"][0]["results"]
        expected = {"intent_accuracy_pct": 50.0, "field_accuracy_pct": 33.33,
                    "hallucination_rate": 0.5, "strict_schema_pass_rate": 1.0}
        self.assertEqual({key: results[SUITE].get(key) for key in expected}, expected)
        self.assertEqual({key: results["kenotex_parse"][key] for key in expected
                          if key in results["kenotex_parse"]}, dict.fromkeys(expected))
        headers = []
        data_rows = []
        for line in markdown.decode("ascii").splitlines():
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if "Bare JSON" in cells:
                headers.append(cells)
            if MODEL.label in cells:
                data_rows.append(cells)
        self.assertEqual(len(headers), 2)
        self.assertEqual(len(data_rows), 2)
        diagnostic_cells = []
        for header, data in zip(headers, data_rows):
            start = header.index("Bare JSON") + 1
            self.assertEqual(header[start:start + 4], ["Intent %", "Field %", "Hallucination", "Strict schema"])
            diagnostic_cells.append(tuple(data[start:start + 4]))
        self.assertCountEqual(diagnostic_cells, [
            ("50.00", "33.33", "0.5000", "1.0000"), ("-", "-", "-", "-"),
        ])

    def test_malformed_diagnostic_counters_are_refused_atomically(self):
        self.assertEqual(self.publish(self.write_raw("valid.json", self.raw()))[0], 0)
        self.board_path.write_bytes(self.old_files[0])
        self.markdown_path.write_bytes(self.old_files[1])
        variants = (
            ("missing member", None), ("null on KenLedger", None), ("object on Kenotex", counters("tart")),
            ("not an object", []), ("missing group", {"field": [1, 1]}),
            ("extra group", {**counters("tart"), "unexpected": [0, 0]}),
            *(("bad intent pair", {**counters("tart"), "intent": pair}) for pair in (
                {}, "[1,1]", None, [], [1], [1, 1, 1], [True, 1], [0, True], [0.0, 1],
                [0, 1.0], ["0", 1], [-1, 1], [0, -1], [2, 1],
            )),
            ("null pass exceeds field pass", {**counters("tart"), "field": [0, 3]}),
            ("null total exceeds field total", {**counters("tart"), "field": [1, 1], "null_guard": [1, 2]}),
            ("strict total exceeds one", {**counters("tart"), "strict_schema": [1, 2]}),
            *(("failed call earned a pass", dict.fromkeys(counters("tart"), [0, 1]) | {group: [1, 1]})
              for group in ("intent", "strict_schema")),
            ("failed call earned a field pass", {**dict.fromkeys(counters("tart"), [0, 1]), "field": [1, 1]}),
            ("failed call earned a guard pass",
             {**dict.fromkeys(counters("tart"), [0, 1]), "field": [1, 1], "null_guard": [1, 1]}),
        )
        for reason, checks in variants:
            with self.subTest(reason=reason, checks=checks):
                document = self.raw(suite="kenotex_parse" if reason == "object on Kenotex" else SUITE)
                row = document["rows"][0]
                if reason == "missing member":
                    del row["checks"]
                else:
                    row["checks"] = checks
                if reason.startswith("failed call"):
                    row.update(result=asdict(CallResult(ok=False, http_status=503, latency_ms=20,
                                                       error_kind="http_503")),
                               earned=0, schema_valid=False)
                self.assert_refusal(self.write_raw("malformed.json", document))

    def test_same_case_cannot_have_different_diagnostic_totals_between_models(self):
        first = self.write_raw("first.json", self.raw())
        second = self.raw(SECOND)
        second["rows"][0]["checks"]["intent"] = [1, 2]
        second["rows"][1]["checks"]["intent"] = [0, 0]
        # The overall total is still two. Only matching each case exposes the mismatch.
        self.assertEqual(self.publish(first)[0], 0)
        self.board_path.write_bytes(self.old_files[0])
        self.markdown_path.write_bytes(self.old_files[1])
        self.assert_refusal(first, self.write_raw("second.json", second))

    def test_v1_raw_and_harness_versions_are_refused(self):
        for key in ("schema_version", "harness_version"):
            with self.subTest(key=key):
                document = self.raw()
                document[key] = 1
                # Keep the row shape valid so only the header triggers the refusal.
                self.assertEqual(self.publish(self.write_raw("valid.json", self.raw()))[0], 0)
                self.board_path.write_bytes(self.old_files[0])
                self.markdown_path.write_bytes(self.old_files[1])
                self.assert_refusal(self.write_raw("old.json", document))
