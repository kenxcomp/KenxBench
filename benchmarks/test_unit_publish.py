"""Raw file checks and file handling of the publisher."""
import contextlib
import copy
import io
import json
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from benchmarks import publish, sanitize
from benchmarks.catalog import load_catalog
from benchmarks.metrics import DIAGNOSTIC_FIELDS
from benchmarks.test_runner import MODELS, catalog_entry, make_root, run, write_catalog
from benchmarks.testkit import OfflineTestCase

NOW = datetime(2031, 1, 3, 10, 20, 30, tzinfo=timezone.utc)


class PublishCase(OfflineTestCase):
    """One real run through a fake transport; every test gets its own copy of the raw document."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = make_root(folder.name)
        assert run(cls.root, "--repeats", "2")[0] == 0
        (cls.raw_path,) = (cls.root / "results").glob("parse-*.json")
        cls.raw = json.loads(cls.raw_path.read_text())
        cls.catalog = load_catalog(cls.root / "benchmarks" / "models.json")

    def setUp(self):
        super().setUp()
        self.doc = copy.deepcopy(self.raw)


class BuildTest(PublishCase):
    def refuse(self, *docs, catalog=None):
        with self.assertRaises(publish.PublishError) as caught:
            publish.build_board(list(docs), catalog or self.catalog)
        self.assertNotIn("fern tomorrow", str(caught.exception))

    def test_board(self):
        board = publish.build_board([self.doc], self.catalog, generated_at="2031-01-03T10:20:30Z")
        self.assertEqual([model["id"] for model in board["models"]], ["alpha", "beta"])
        self.assertEqual([suite["id"] for suite in board["suites"]], ["kenotex_parse", "kenledger_parse"])
        alpha, beta = (model["results"]["kenotex_parse"] for model in board["models"])
        self.assertEqual((alpha["usd_per_1k_requests"], beta["usd_per_1k_requests"]), (0.2, 0.3))
        self.assertEqual((alpha["pareto_optimal"], beta["pareto_optimal"]), (True, False))
        self.assertEqual((alpha["accuracy_pct"], alpha["leak_prevention_pass"], alpha["requests"]), (100.0, True, 4))

    def test_empty_board(self):
        board = publish.build_board([], self.catalog, generated_at="2031-01-03T10:20:30Z")
        self.assertEqual((board["suites"], board["models"], board["generated_at"]), ([], [], None))

    def test_two_files_join_but_must_agree(self):
        first, second = self.split()
        board = publish.build_board([first, second], self.catalog)
        self.assertEqual(board["models"], publish.build_board([self.doc], self.catalog)["models"])
        self.refuse(first, first)
        for change in ({"harness_version": 1}, {"repeats": 1}):
            self.refuse(first, {**second, **change})
        second["suites"]["kenotex_parse"]["fixture_digest"] = "0" * 12
        self.refuse(first, second)

    def split(self):
        parts = []
        for model in ("alpha", "beta"):
            part = copy.deepcopy(self.raw)
            part["models"] = {model: part["models"][model]}
            part["rows"] = [row for row in part["rows"] if row["model"] == model]
            parts.append(part)
        return parts

    def test_rows_must_cover_the_plan_exactly(self):
        rows = self.doc["rows"]
        for changed in (rows[1:], rows + rows[:1], rows[1:] + rows[1:2], [], {}, None,
                        rows[1:] + [{**rows[0], "round": 3}], rows[1:] + [{**rows[0], "case_id": "ghost"}]):
            self.refuse({**self.doc, "rows": changed})

    def test_malformed_documents(self):
        for doc in (None, [], "x", {}, {**self.doc, "extra": 1}, {key: self.doc[key] for key in list(self.doc)[1:]}):
            self.refuse(doc)
        for name, value in (("complete", False), ("complete", 1), ("partial", True), ("kind", "x"), ("repeats", True),
                            ("schema_version", 1), ("harness_version", 1), ("suites", {}), ("suites", {"ghost": {}}),
                            ("suites", {"kenotex_parse": None}), ("models", {}), ("models", []), ("models", {"alpha": 1}),
                            ("models", {"ghost": {"request_fingerprint": "0" * 12}})):
            self.refuse({**self.doc, name: value})

    def test_malformed_rows(self):
        for name, value in (("earned", -1), ("earned", 99), ("earned", "1"), ("possible", 0), ("possible", 7),
                            ("schema_valid", 1), ("leak_pass", 0), ("leak_pass", True), ("round", "1"), ("suite", []),
                            ("result", {}), ("issues", None), ("extra", 1)):
            doc = copy.deepcopy(self.raw)
            doc["rows"][0][name] = value
            self.refuse(doc)
        for name, value in (("ok", 1), ("ok", False), ("latency_ms", None), ("latency_ms", 1.5), ("input_tokens", None),
                            ("output_tokens", -1), ("text", None), ("answer", []), ("bare_json", None), ("error_kind", "x")):
            doc = copy.deepcopy(self.raw)
            doc["rows"][0]["result"][name] = value
            self.refuse(doc)

    def test_diagnostics(self):
        ledger = [row for row in self.doc["rows"] if row["suite"] == "kenledger_parse" and row["model"] == "alpha"]
        ledger[0]["checks"]["intent"] = [0, 1]
        for row in self.doc["rows"]:
            if row["suite"] == "kenledger_parse":
                row.update(earned=3.0, possible=4.0)
                row["checks"].update(field=[2, 3], null_guard=[1, 2])
        board = publish.build_board([self.doc], self.catalog)
        results = board["models"][0]["results"]
        self.assertEqual([results["kenledger_parse"][name] for name in DIAGNOSTIC_FIELDS], [50.0, 66.67, 0.5, None])
        self.assertEqual([results["kenotex_parse"][name] for name in DIAGNOSTIC_FIELDS], [None] * 4)
        self.assertIn("| 50.00 | 66.67 | 0.5000 | - |", publish.render_markdown(board))
        ledger[0]["checks"]["field"] = [2, 4]
        self.refuse(self.doc)

    def test_changed_request_settings(self):
        changed = {**self.catalog, "alpha": self.catalog["beta"]}
        self.refuse(self.doc, catalog=changed)

    def test_threshold_range(self):
        for bad in (-1, 101, float("nan"), True):
            with self.assertRaises(publish.PublishError):
                publish.build_board([], self.catalog, threshold=bad)


class CorpusTest(PublishCase):
    def test_everything_private_is_collected(self):
        result = self.doc["rows"][0]["result"]
        result["answer"] = {"tasks": [{"note": "line one\nline two"}]}
        result["error_detail"] = "quoted body"
        corpus = publish.collect_corpus([self.doc])
        self.assertEqual(len(corpus.prompts), 2)
        self.assertIn("tea for 4 coins", corpus.inputs)
        self.assertLessEqual({"line one\nline two", "quoted body", result["text"]}, set(corpus.outputs))

    def test_missing_case_text(self):
        for name, value in (("input", None), ("input", ""), ("system_prompt", 5)):
            doc = copy.deepcopy(self.raw)
            doc["suites"]["kenotex_parse"]["cases"][0][name] = value
            with self.assertRaises(publish.PublishError):
                publish.collect_corpus([doc])
        del self.doc["suites"]["kenotex_parse"]["cases"][0]
        with self.assertRaises(publish.PublishError):
            publish.collect_corpus([self.doc])


class MainTest(PublishCase):
    def setUp(self):
        super().setUp()
        self.board = self.root / publish.BOARD_JSON
        self.markdown = self.root / publish.BOARD_MARKDOWN
        write_catalog(self.root, MODELS)
        for path in (self.board, self.markdown):
            path.unlink(missing_ok=True)

    def main(self, *args):
        self.err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(self.err):
            return publish.main([str(arg) for arg in args], root=self.root, now=lambda: NOW)

    def published(self):
        return self.board.read_bytes(), self.markdown.read_bytes()

    def test_publish_then_check(self):
        self.assertEqual(self.main(self.raw_path, "--accuracy-threshold", "90"), 0, self.err.getvalue())
        board = json.loads(self.board.read_text())
        self.assertEqual((board["generated_at"], board["accuracy_threshold_pct"]), ("2031-01-03T10:20:30Z", 90.0))
        self.assertEqual(self.markdown.read_text(), publish.render_markdown(board))
        self.assertEqual(sorted(path.name for path in self.board.parent.iterdir()), ["leaderboard.json", "leaderboard.md"])
        self.assertEqual(self.main("--check"), 0, self.err.getvalue())

    def test_check_after_catalog_edits(self):
        self.main(self.raw_path)
        cheaper = {**MODELS[0]["pricing"], "input_usd_per_1m": 0.5}
        write_catalog(self.root, [catalog_entry("alpha", pricing=cheaper), MODELS[1]])
        self.assertEqual(self.main("--check"), 0, self.err.getvalue())
        write_catalog(self.root, [catalog_entry("alpha", label="Renamed"), MODELS[1]])
        self.assertEqual(self.main("--check"), 1)

    def test_check_sees_what_json_parsing_drops(self):
        self.main(self.raw_path)
        text = self.board.read_text()
        self.board.write_text(text.replace('"protocol"', '"label": "hidden words", "protocol"', 1))
        self.assertEqual(self.main("--check"), 1)
        self.board.write_text(text)
        self.markdown.write_text(self.markdown.read_text() + "note\n")
        self.assertEqual(self.main("--check"), 1)
        self.markdown.unlink()
        self.assertEqual(self.main("--check"), 1)

    def test_usage_errors(self):
        for args in ([], ["--check", self.raw_path], ["--accuracy-threshold", "101", self.raw_path], ["--force"]):
            self.assertEqual(self.main(*args), 2)

    def test_refusals_leave_the_old_board(self):
        self.main(self.raw_path)
        old = self.published()
        broken = self.root / "results" / "broken.json"
        broken.write_text("{")
        self.assertEqual(self.main(broken), 1)
        self.assertEqual(self.main(self.root / "absent.json"), 1)
        self.assertEqual(self.main(self.raw_path, self.raw_path), 1)
        key_file = self.root / "secrets" / "api_keys.env"
        key_file.chmod(0o644)
        self.addCleanup(key_file.chmod, 0o600)
        self.assertEqual(self.main(self.raw_path, "--accuracy-threshold", "10"), 1)
        self.assertEqual(self.published(), old)

    def test_a_loaded_key_in_the_catalog_blocks_the_export(self):
        write_catalog(self.root, [catalog_entry("alpha", label="invented-openai-key"), MODELS[1]])
        self.assertEqual(self.main(self.raw_path), 1)
        self.assertIn("secret at json", self.err.getvalue())
        self.assertFalse(self.board.exists())

    def test_failure_between_the_two_files_restores_the_first(self):
        real, calls = os.replace, []

        def fails_second(source, target):
            calls.append(target)
            if len(calls) == 2:
                raise OSError("disk")
            real(source, target)

        for had_board in (False, True):
            if had_board:
                self.main(self.raw_path)
                old = self.published()
            calls.clear()
            with mock.patch.object(publish.os, "replace", side_effect=fails_second):
                self.assertEqual(self.main(self.raw_path, "--accuracy-threshold", "10"), 1)
            if had_board:
                self.assertEqual(self.published(), old)
                self.assertEqual(len(list(self.board.parent.iterdir())), 2)
            else:
                self.assertEqual(list(self.board.parent.iterdir()), [])

    def test_overlapping_publishers_never_mix_their_files(self):
        real, waiting = os.replace, []

        def starts_a_rival(source, target):
            real(source, target)
            if not waiting:  # the first publisher has replaced only the JSON
                rival = threading.Thread(target=publish.main, args=([str(self.raw_path), "--accuracy-threshold", "10"],),
                                         kwargs={"root": self.root, "now": lambda: NOW})
                waiting.append(rival)
                rival.start()
                rival.join(0.3)
                self.assertTrue(rival.is_alive())

        with mock.patch.object(publish.os, "replace", side_effect=starts_a_rival):
            self.assertEqual(self.main(self.raw_path), 0, self.err.getvalue())
            waiting[0].join(10)
        board = json.loads(self.board.read_text())
        self.assertEqual(board["accuracy_threshold_pct"], 10.0)
        self.assertEqual(self.main("--check"), 0, self.err.getvalue())

    def test_an_answer_with_the_pricing_date_can_be_published(self):
        priced = MODELS[0]["pricing"]["as_of"]
        self.doc["rows"][0]["result"]["text"] = json.dumps({"tasks": [{"deadline": priced, "recurrence": None}]})
        path = self.root / "results" / "dated.json"
        path.write_text(json.dumps(self.doc))
        self.addCleanup(path.unlink)
        self.assertEqual(self.main(path), 0, self.err.getvalue())

    def test_full_disk_leaves_no_scratch_file(self):
        with mock.patch.object(publish.os, "fsync", side_effect=OSError("disk")):
            self.assertEqual(self.main(self.raw_path), 1)
        self.assertEqual(list(self.board.parent.iterdir()), [])


class MarkdownTest(PublishCase):
    def test_null_values_and_absent_suites(self):
        for row in self.doc["rows"]:
            row["result"].update(input_tokens=None, output_tokens=None)
        board = publish.build_board([self.doc], self.catalog, generated_at="2031-01-03T10:20:30Z")
        board["models"][0]["results"]["kenledger_parse"] = None
        text = publish.render_markdown(board)
        self.assertEqual(text.count("| Label alpha |"), 1)
        self.assertNotIn("None", text)
        sanitize.validate(publish.build_board([], {}), publish.render_markdown(publish.build_board([], {})),
                          catalog={}, corpus=None, secrets=())
