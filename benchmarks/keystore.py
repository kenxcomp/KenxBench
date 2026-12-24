"""Local API keys: creation, guards, reading. Rules: DESIGN.md, Keys."""
from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path

KEY_FILE = "secrets/api_keys.env"
TEMPLATE = "config/api_keys.example.env"
GIT_TIMEOUT_SECS = 15

# Shapes of provider keys and other credentials. The catalog and the board must never contain one.
_KEY_FORMATS = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"sk-[A-Za-z0-9_-]{12,}"  # OpenAI, Anthropic, DeepSeek, DashScope, Moonshot, SiliconFlow, OpenRouter
    r"|AIza[A-Za-z0-9_-]{16,}|AQ\.[A-Za-z0-9_-]{20,}"  # Google
    r"|xai-[A-Za-z0-9_-]{16,}"
    r"|(?:AKIA|ASIA)[A-Z0-9]{12,}|LTAI[A-Za-z0-9]{12,}|AKLT[A-Za-z0-9]{12,}"  # cloud access keys
    r"|gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}|xox[a-z]-[A-Za-z0-9-]{10,}"
    r"|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"  # JWT
    r"|(?=[a-fA-F]*[0-9])[0-9a-fA-F]{32,}"  # Zhipu and other bare hexadecimal keys
    r"|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"  # Volcengine
    r"|(?i:bearer)\s+[A-Za-z0-9._~+/=-]{6,}"
    r")|-----BEGIN [A-Z ]*PRIVATE KEY"
)


class KeystoreError(RuntimeError):
    """A guard failed. The message says how to fix it and never contains file content."""


class Keys(dict):
    """Name to key, non-blank only. repr and str show names, never values."""

    def __repr__(self) -> str:
        return f"Keys({', '.join(sorted(self))})"

    __str__ = __repr__


def looks_like_key(text: str) -> bool:
    return _KEY_FORMATS.search(text) is not None


def _parse_value(raw: str) -> str | None:
    """Return the value, or None if it is malformed."""
    quoted = raw[:1] in ("'", '"')
    if quoted:
        if len(raw) < 2 or raw[-1] != raw[0] or raw[0] in raw[1:-1]:
            return None
        raw = raw[1:-1]
    # Values end up in an HTTP header: printable ASCII only. An unquoted space is most likely an
    # inline comment, which would silently become part of the key.
    if not re.fullmatch(r"[\x20-\x7e]*", raw) or (not quoted and " " in raw):
        return None
    return raw.strip()


def parse_env(text: str) -> Keys:
    """Parse NAME=value lines, comments and blank lines. KeystoreError names the bad line number."""
    keys, seen = Keys(), set()
    for number, line in enumerate(text.split("\n"), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, separator, raw = line.partition("=")
        name = name.strip()
        value = _parse_value(raw.strip())
        if not separator or value is None or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise KeystoreError(f"{KEY_FILE} line {number}: expected NAME=value, with a comment on its own line")
        if name in seen:
            raise KeystoreError(f"{KEY_FILE} line {number}: this name is already set above; remove one of the two")
        seen.add(name)
        if value:
            keys[name] = value
    return keys


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    # An inherited GIT_DIR or GIT_INDEX_FILE (set inside hooks) would answer for another repository.
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    try:
        return subprocess.run(["git", "-C", str(root), *args], env=env, capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=GIT_TIMEOUT_SECS, check=False)
    except (OSError, subprocess.SubprocessError):
        raise KeystoreError("git could not be run; install it and try again") from None


def require_git_private(root: Path, relative: str) -> None:
    """Refuse unless git confirms that the path is untracked and ignored."""
    tracked = _git(root, "ls-files", "--", relative)
    if tracked.returncode != 0:
        raise KeystoreError(f"git cannot tell whether {relative} is tracked; run from a git checkout of this repo")
    if tracked.stdout.strip():
        raise KeystoreError(f"{relative} is tracked by git; run: git rm --cached {relative}, "
                            "then replace every key it held")
    if _git(root, "check-ignore", "-q", "--", relative).returncode != 0:
        raise KeystoreError(f"git does not ignore {relative}; restore the rule for it in .gitignore")


def _require_real_directory(root: Path) -> None:
    folder = root / Path(KEY_FILE).parent
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        raise KeystoreError(f"{Path(KEY_FILE).parent}/ must be a real directory; remove it and run --init-secrets")


def _require_private_file(info: os.stat_result) -> None:
    if not stat.S_ISREG(info.st_mode):
        raise KeystoreError(f"{KEY_FILE} must be a regular file, not a link; remove it and run --init-secrets")
    if info.st_uid != os.getuid():
        raise KeystoreError(f"{KEY_FILE} belongs to another user; remove it and run --init-secrets")
    if stat.S_IMODE(info.st_mode) & 0o077:
        raise KeystoreError(f"{KEY_FILE} is open to other users; run: chmod 600 {KEY_FILE}")


def init_secrets(root: Path) -> bool:
    """Create the key file from the template. True if created, False if one already existed."""
    require_git_private(root, KEY_FILE)
    _require_real_directory(root)
    target = root / KEY_FILE
    if os.path.lexists(target):
        if target.is_symlink() or not target.is_file():
            raise KeystoreError(f"{KEY_FILE} exists but is not a regular file; remove it first")
        return False
    try:
        template = (root / TEMPLATE).read_bytes()
    except OSError:
        raise KeystoreError(f"{TEMPLATE} cannot be read; restore it from git") from None
    try:
        target.parent.mkdir(mode=0o700, exist_ok=True)
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "wb") as file:
            file.write(template)
    except FileExistsError:
        return False
    except OSError:
        raise KeystoreError(f"{KEY_FILE} cannot be created; check the folder and free space") from None
    return True


def load_keys(root: Path) -> Keys:
    """Run every guard, then read. A missing file is a KeystoreError that mentions --init-secrets."""
    target = root / KEY_FILE
    if not os.path.lexists(target):
        raise KeystoreError(f"{KEY_FILE} does not exist; run: python3 -m benchmarks.runner --init-secrets")
    require_git_private(root, KEY_FILE)
    _require_real_directory(root)
    try:
        _require_private_file(target.lstat())
        descriptor = os.open(target, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "rb") as file:
            _require_private_file(os.fstat(file.fileno()))  # the file may have been swapped since lstat
            data = file.read()
    except OSError:
        raise KeystoreError(f"{KEY_FILE} cannot be opened; check its owner and permissions") from None
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise KeystoreError(f"{KEY_FILE} is not UTF-8 text; save it again as plain text") from None
    return parse_env(text)
