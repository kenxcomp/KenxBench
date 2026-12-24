import builtins
from contextlib import ExitStack
import io
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from benchmarks.keystore import KEY_FILE, TEMPLATE, KeystoreError, init_secrets, load_keys, parse_env
from benchmarks.testkit import OfflineTestCase


class KeystoreTests(OfflineTestCase):
    def setUp(self):
        super().setUp()
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / KEY_FILE
        self.value = "invented" + "-red-fixture-value"
        self.template = self.root / TEMPLATE
        self.template.parent.mkdir()
        self.template.write_bytes(b"TEST_TOKEN=\n")
        self.ignore = self.root / ".gitignore"

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)

    def ignored_repo(self):
        self.git("init", "-q")
        self.ignore.write_text("secrets/\n*.env\n", encoding="utf-8")

    def write_key(self, mode=0o600):
        self.path.parent.mkdir(exist_ok=True)
        self.path.write_text(f"TEST_TOKEN={self.value}\n", encoding="utf-8")
        self.path.chmod(mode)

    def test_init_copies_blank_template_with_private_modes_and_never_overwrites(self):
        self.ignored_repo()
        self.assertIs(init_secrets(self.root), True)
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(self.path.read_bytes(), self.template.read_bytes())
        self.write_key()
        before = self.path.read_bytes()
        self.assertIs(init_secrets(self.root), False)
        self.assertEqual(self.path.read_bytes(), before)

    def test_load_uses_literal_file_values_without_environment_fallback(self):
        self.ignored_repo()
        self.write_key()
        with patch.dict(os.environ, {"TEST_TOKEN": "external-value", "OTHER_TOKEN": "external-only"}):
            keys = load_keys(self.root)
        self.assertEqual(dict(keys), {"TEST_TOKEN": self.value})
        self.assertNotIn(self.value, repr(keys))
        self.assertNotIn(self.value, str(keys))

    def test_parse_accepts_matching_quotes_and_keeps_shell_syntax_literal(self):
        literal = "$HOME/$(example)"
        keys = parse_env(f"# sample\n\nFIRST='{literal}'\nSECOND=\"{self.value}\"\nBLANK=\n")
        self.assertEqual(dict(keys), {"FIRST": literal, "SECOND": self.value})
        for representation in (repr(keys), str(keys)):
            self.assertNotIn(self.value, representation)
            self.assertNotIn(literal, representation)

    def test_parse_error_identifies_the_line_without_the_value(self):
        with self.assertRaises(KeystoreError) as caught:
            parse_env(f"GOOD=\n\n{self.value}\n")
        self.assertRegex(str(caught.exception), r"\b3\b")
        self.assertNotIn(self.value, str(caught.exception))

    def assert_refuses_key(self):
        def guard(open_file):
            def checked(path, *args, **kwargs):
                if isinstance(path, (str, bytes, os.PathLike)):
                    candidate = Path(os.fsdecode(path))
                    self.assertNotIn(candidate, (self.path, Path(KEY_FILE)),
                                     "key file opened before its guards passed")
                return open_file(path, *args, **kwargs)
            return checked

        with ExitStack() as guards:
            for module in (builtins, io, os):
                guards.enter_context(patch.object(module, "open", guard(module.open)))
            with self.assertRaises(KeystoreError) as caught:
                load_keys(self.root)
        self.assertNotIn(self.value, str(caught.exception))

    def test_tracked_key_is_refused_even_if_ignore_rules_cover_it(self):
        self.ignored_repo()
        self.write_key()
        self.git("add", "-f", KEY_FILE)
        self.assert_refuses_key()

    def test_unignored_key_is_refused(self):
        self.git("init", "-q")
        self.write_key()
        self.assert_refuses_key()

    def test_symlink_is_refused_even_when_its_target_is_private(self):
        self.ignored_repo()
        self.write_key()
        target = self.path.with_name("target.env")
        self.path.rename(target)
        self.path.symlink_to(target)
        self.assert_refuses_key()

    def test_group_readable_key_is_refused(self):
        self.ignored_repo()
        self.write_key(0o640)
        self.assert_refuses_key()

    def test_non_git_directory_refuses_key(self):
        self.write_key()
        self.assert_refuses_key()

    def test_unignored_destination_is_refused_before_init_writes(self):
        self.git("init", "-q")
        with self.assertRaises(KeystoreError):
            init_secrets(self.root)
        self.assertFalse(self.path.exists())

    def test_missing_ignored_key_points_to_init_command(self):
        self.ignored_repo()
        with self.assertRaises(KeystoreError) as caught:
            load_keys(self.root)
        self.assertIn("--init-secrets", str(caught.exception))
