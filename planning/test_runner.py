import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from . import review, runner
from .scoring import prompt
from .test_scoring import BRAIN, DATA, GUIDED, example

ANSWERS = {prompt(c): example(c) for c in DATA}


def candidate(path, payload):
    rows = ANSWERS[payload["messages"][0]["content"]]
    return {"choices": [{"message": {"content": json.dumps(rows)}}],
            "usage": {"prompt_tokens": 15, "completion_tokens": 23}}


def embed(path, payload):
    texts = payload["input"]
    return {"data": [{"index": i, "embedding": [i + 1, 1]} for i in reversed(range(len(texts)))],
            "usage": {"prompt_tokens": 10}}


class Runner(unittest.TestCase):
    def test_full_run(self):
        result = runner.run(DATA, "candidate", candidate, embed_model="encoder", embed=embed)
        self.assertEqual(len(result["rows"]), 60)
        for group in result["summary"].values():
            self.assertEqual(group["quality"]["contract"]["mean"], 1)
            self.assertEqual(group["quality"]["contract"]["sd"], 0)
            n = group["quality"]["n"]
            self.assertEqual(group["diagnostics"]["n"], n)
            self.assertEqual(group["generation"]["completion_tokens"]["reported_total"], 23 * n)
            self.assertEqual(group["embedding"]["prompt_tokens"]["reported_total"], 10 * n)

    def test_missing_round(self):
        rows = [{"round": 1, "votes": {"agree": 0}}, {"round": 2}]
        rows.extend([{"round": 3, "votes": {"agree": 1}}] * 8)
        summary = runner.aggregate(rows, "votes")
        self.assertEqual(summary["round_counts"], [1, 0, 8])
        self.assertEqual(summary["agree"]["mean"], 8 / 9)
        self.assertEqual(summary["agree"]["per_round"], [0, None, 1])

    def test_generation_errors_stay_in_denominator(self):
        with patch("builtins.print") as printer:
            def failed(*args):
                raise TimeoutError("private error detail")
            result = runner.run([BRAIN], "m", failed, repeats=1, embed=embed)
            printer.assert_not_called()
        group = result["summary"]["brainstorm/all"]
        self.assertEqual(group["quality"]["contract"]["mean"], 0)
        self.assertIsNone(group["quality"]["contract"]["sd"])
        self.assertEqual(group["generation"]["errors"], {"TimeoutError": 1})
        self.assertIsNone(group["generation"]["prompt_tokens"]["reported_total"])
        self.assertNotIn("private error detail", json.dumps(result))
        self.assertEqual(group["embedding"]["calls"], 0)

    def test_bad_embedding_does_not_change_checks(self):
        def invalid(*args):
            return {"data": [{"index": 0, "embedding": [1]}] * 5}
        row = runner.attempt(BRAIN, "m", candidate, "encoder", invalid)
        self.assertEqual(row["quality"]["contract"], 1)
        self.assertNotIn("diagnostics", row)
        self.assertEqual(row["embedding"]["error"], "invalid_embeddings")

    def test_encoder_drift_suppresses_incompatible_averages(self):
        versions = iter(["a", "b"])

        def drifting(*args):
            return dict(embed(*args), model=next(versions))

        result = runner.run([GUIDED], "m", candidate, repeats=2, embed_model="alias", embed=drifting)
        group = result["summary"]["guided/all"]
        self.assertEqual(group["diagnostics"]["n"], 0)
        self.assertEqual(group["embedding"]["errors"], {"inconsistent_encoder": 2})
        self.assertEqual(group["quality"]["n"], 2)

    def test_cli_to_blind_scoring(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as output:
            run, a, b = [str(Path(tmp) / f"{n}.json") for n in ("run", "a", "b")]
            args = ["runner", "--model", "hidden-name", "--out", run, "--embed-model", "encoder"]
            with patch("sys.argv", args), patch.object(runner, "client", side_effect=[candidate, embed]):
                runner.main()
            self.assertEqual(os.stat(run).st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                runner.new_file(Path(run))
            with patch("sys.argv", ["review", run, "--prepare", a, b]):
                review.main()
            for i, path in enumerate((a, b)):
                text = Path(path).read_text()
                self.assertNotIn("hidden-name", text)
                sheet = json.loads(text)
                self.assertEqual(len(sheet), 60)
                for item in sheet.values():
                    item["ratings"] = dict.fromkeys(item["ratings"], 2 * i)
                Path(path).write_text(json.dumps(sheet))
            output.seek(0)
            output.truncate()
            with patch("sys.argv", ["review", run, "--score", a, b]):
                review.main()
            report = json.loads(output.getvalue())["hidden-name"]["brainstorm/all"]
            self.assertEqual(report["agreement"]["breadth"]["mean"], 0)
            self.assertEqual(report["reviewed"]["breadth"]["mean"], 1)

    def test_blind_comparison(self):
        good = runner.run([GUIDED], "first", candidate)
        bad = runner.run([GUIDED], "second", lambda *_: {})
        runs = [good, bad]
        sheets = [review.packet(runs), review.packet(runs)]
        with self.assertRaises(ValueError):
            review.evaluate(runs, sheets)
        for sheet in sheets:
            for item in sheet.values():
                item["ratings"] = dict.fromkeys(item["ratings"], 2)
        graded = review.evaluate(runs, sheets)
        self.assertEqual(graded["first"]["guided/all"]["agreement"]["coverage"]["mean"], 1)
        self.assertEqual(graded["second"]["guided/all"]["reviewed"]["n"], 0)
        self.assertEqual(graded["second"]["guided/all"]["all_attempts"]["coverage"]["mean"], 0)
        sheets[0].popitem()
        with self.assertRaises(ValueError):
            review.evaluate(runs, sheets)
        with self.assertRaises(ValueError):
            review.packet([good, good])
        with self.assertRaises(ValueError):
            review.packet([good, runner.run([BRAIN], "other", candidate)])
