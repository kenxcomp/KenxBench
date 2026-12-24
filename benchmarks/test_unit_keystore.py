"""Boundaries of the key file parser and its guards."""
import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path
from unittest import mock

from benchmarks import keystore
from benchmarks.testkit import OfflineTestCase

VALUE = "invented-value-123"


def git(root, *args):
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, env=env)


class ParseTest(OfflineTestCase):
    def test_accepted_lines(self):
        text = f"\n# note\r\nA_KEY={VALUE}\r\n B_KEY = '{VALUE}'\nC_KEY=\"$HOME #x\"\nD_KEY=\nE_KEY=''\nF_KEY=a#b=c"
        self.assertEqual(keystore.parse_env(text),
                         {"A_KEY": VALUE, "B_KEY": VALUE, "C_KEY": "$HOME #x", "F_KEY": "a#b=c"})

    def test_bad_lines_are_named_by_number_only(self):
        for bad in (VALUE, f"export A={VALUE}", f"A='{VALUE}", f"A={VALUE} # note", f"A={VALUE}\u00e9",
                    f"A={VALUE}\x07", f"1A={VALUE}", f"={VALUE}", f"OK={VALUE}", f"A='x'{VALUE}'"):
            with self.subTest(bad=bad), self.assertRaises(keystore.KeystoreError) as caught:
                keystore.parse_env(f"OK=\n\n{bad}\n")
            self.assertIn("line 3", str(caught.exception))
            self.assertNotIn(VALUE, str(caught.exception))

    def test_representations_hide_values(self):
        keys = keystore.Keys(A_KEY=VALUE)
        for text in (repr(keys), str(keys), f"{keys}", "%s" % keys, repr([keys])):
            self.assertIn("A_KEY", text)
            self.assertNotIn(VALUE, text)


class GuardTest(OfflineTestCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        git(self.root, "init", "-q")
        (self.root / ".gitignore").write_text("secrets/\n")
        (self.root / "config").mkdir()
        (self.root / keystore.TEMPLATE).write_text("A_KEY=\n")
        self.path = self.root / keystore.KEY_FILE

    def refuse(self, action, hint):
        with self.assertRaisesRegex(keystore.KeystoreError, hint) as caught:
            action(self.root)
        self.assertNotIn(VALUE, str(caught.exception))

    def write_key(self):
        keystore.init_secrets(self.root)
        self.path.write_text(f"A_KEY={VALUE}\n")

    def test_create_once_then_load(self):
        self.refuse(keystore.load_keys, "--init-secrets")
        self.assertTrue(keystore.init_secrets(self.root))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode), 0o700)
        self.path.write_text(f"\ufeffA_KEY={VALUE}\n", encoding="utf-8")
        self.assertFalse(keystore.init_secrets(self.root))
        self.assertEqual(keystore.load_keys(self.root), {"A_KEY": VALUE})

    def test_init_writes_nothing_when_a_guard_or_the_template_fails(self):
        (self.root / ".gitignore").write_text("")
        self.refuse(keystore.init_secrets, ".gitignore")
        (self.root / ".gitignore").write_text("secrets/\n")
        (self.root / keystore.TEMPLATE).unlink()
        self.refuse(keystore.init_secrets, "restore it")
        self.assertFalse(self.path.parent.exists())

    def test_links_are_refused(self):
        self.write_key()
        real = self.root / "elsewhere"
        self.path.rename(real)
        self.path.symlink_to(real)
        self.refuse(keystore.load_keys, "regular file")
        self.refuse(keystore.init_secrets, "regular file")
        shutil.rmtree(self.path.parent)
        self.path.parent.symlink_to(self.root / "config")
        self.refuse(keystore.init_secrets, "secrets")

    def test_open_permissions_and_tracked_file(self):
        self.write_key()
        self.path.chmod(0o640)
        self.refuse(keystore.load_keys, "chmod 600")
        self.path.chmod(0o600)
        git(self.root, "add", "-f", keystore.KEY_FILE)
        self.refuse(keystore.load_keys, "git rm --cached")

    def test_inherited_git_variables_do_not_redirect_the_guard(self):
        self.write_key()
        with mock.patch.dict(os.environ, {"GIT_DIR": "/nonexistent"}):
            self.assertEqual(list(keystore.load_keys(self.root)), ["A_KEY"])

    def test_git_that_cannot_run_stops_the_read(self):
        self.write_key()
        for error in (FileNotFoundError(), subprocess.TimeoutExpired("git", 1)):
            with mock.patch("benchmarks.keystore.subprocess.run", side_effect=error):
                self.refuse(keystore.load_keys, "git could not be run")

    def test_file_that_is_not_text(self):
        self.write_key()
        self.path.write_bytes(b"A_KEY=\xff\xfe\n")
        self.refuse(keystore.load_keys, "UTF-8")


class KeyFormatTest(OfflineTestCase):
    def test_formats(self):
        for text in ("sk-" + "a1" * 10, "AIza" + "b2" * 17, "Bearer " + "c3" * 8, "0f" * 16 + "." + "d4" * 8,
                     "-----BEGIN " + "PRIVATE KEY-----", "ghp_" + "e5" * 18, "eyJ" + "f6" * 9 + "." + "a7" * 9):
            self.assertTrue(keystore.looks_like_key(f'"{text}"'), text[:6])
        for text in ("task-list-of-the-whole-week", "0123456789ab", "deepseek-ai/DeepSeek-V3.2", "bearer of news"):
            self.assertFalse(keystore.looks_like_key(text), text)
