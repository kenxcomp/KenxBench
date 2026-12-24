"""RE1: what git may hold, and what the committed files promise."""
import ast
import json
import re
import subprocess
import sys

from benchmarks import ROOT, publish
from benchmarks.catalog import Model, load_catalog
from benchmarks.sanitize import SanitizationError, validate
from benchmarks.testkit import OfflineTestCase

PACKAGES = ("benchmarks", "kenledger_parse")
MAX_LINES = 500


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=False)


def sources():
    return [path for name in PACKAGES for path in sorted((ROOT / name).glob("*.py"))]


class RepoContractTests(OfflineTestCase):
    def test_private_and_generated_files_are_ignored(self):
        for path in ("secrets/api_keys.env", "secrets/other.txt", "results/parse-1.json", "config/real.env",
                     "published/raw.json", "published/notes.md", "benchmarks/raw.json", "kenledger_parse/cases.json"):
            with self.subTest(path=path):
                self.assertEqual(git("check-ignore", "-q", "--no-index", path).returncode, 0)

    def test_public_files_are_not_ignored(self):
        for path in ("config/api_keys.example.env", "benchmarks/models.json", "published/SCHEMA.md",
                     "published/leaderboard.json", "published/leaderboard.md", "planning/cases.json"):
            with self.subTest(path=path):
                self.assertTrue((ROOT / path).is_file())
                self.assertEqual(git("check-ignore", "-q", "--no-index", path).returncode, 1)

    def test_git_tracks_no_private_file(self):
        listed = git("ls-files", "--", "secrets", "results", "*.env", "*.json", "*.jsonl", "published")
        self.assertEqual(listed.returncode, 0)
        allowed = {"config/api_keys.example.env", "benchmarks/models.json", "planning/cases.json",
                   "published/SCHEMA.md", "published/leaderboard.json", "published/leaderboard.md"}
        self.assertEqual(set(listed.stdout.split()) - allowed, set())

    def test_key_template_is_blank(self):
        lines = (ROOT / "config/api_keys.example.env").read_text(encoding="utf-8").splitlines()
        names = [line for line in lines if line and not line.startswith("#")]
        self.assertTrue(names)
        for line in names:
            self.assertRegex(line, r"\A[A-Z][A-Z0-9_]*=\Z")

    def test_every_provider_in_the_template_has_a_model(self):
        template = (ROOT / "config/api_keys.example.env").read_text(encoding="utf-8")
        self.assertEqual({model.api_key_env for model in load_catalog().values()},
                         set(re.findall(r"^([A-Z][A-Z0-9_]*)=", template, re.MULTILINE)))

    def test_committed_board_is_valid(self):
        self.assertEqual(publish.main(["--check"]), 0)

    def test_schema_example_passes_the_validator(self):
        text = (ROOT / "published/SCHEMA.md").read_text(encoding="utf-8")
        board = json.loads(re.search(r"```json\n(.*?)```", text, re.DOTALL).group(1))
        catalog = {
            entry["id"]: Model(entry["id"], entry["label"], entry["provider"], entry["api_model"], entry["protocol"],
                               "https://api.example.com/v1", "EXAMPLE_API_KEY", None)
            for entry in board["models"]
        }
        validate(board, publish.render_markdown(board), catalog=catalog, corpus=None, secrets=())
        board["models"][0]["results"]["kenotex_parse"]["pareto_optimal"] = False
        with self.assertRaises(SanitizationError):
            validate(board, "", catalog=catalog, corpus=None, secrets=())

    def test_schema_names_every_published_field(self):
        text = (ROOT / "published/SCHEMA.md").read_text(encoding="utf-8")
        board = json.loads(re.search(r"```json\n(.*?)```", text, re.DOTALL).group(1))
        model = board["models"][0]
        prose = text.split("## Example")[0]
        for name in {*board, *board["suites"][0], *model, *model["results"]["kenotex_parse"]}:
            with self.subTest(field=name):
                self.assertIn(f"`{name}`", prose)

    def test_sources_use_only_the_standard_library_and_python_3_10_syntax(self):
        allowed = set(sys.stdlib_module_names) | {"benchmarks", "kenledger_parse", "kenotex_parse"}
        for path in sources():
            with self.subTest(file=path.name):
                tree = ast.parse(path.read_text(encoding="utf-8"), feature_version=(3, 10))
                imported = set()
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        imported.update(alias.name.split(".")[0] for alias in node.names)
                    elif isinstance(node, ast.ImportFrom):
                        self.assertEqual(node.level, 0)
                        imported.add(node.module.split(".")[0])
                self.assertEqual(imported - allowed, set())

    def test_modules_stay_small_and_never_shadow_the_standard_library(self):
        for path in sources():
            with self.subTest(file=path.name):
                self.assertNotIn(path.stem, sys.stdlib_module_names)
                self.assertLess(len(path.read_text(encoding="utf-8").splitlines()), MAX_LINES)
