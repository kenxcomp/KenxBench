"""Local API keys: creation, guards, reading. Rules: DESIGN.md, Keys."""
from __future__ import annotations

from pathlib import Path

KEY_FILE = "secrets/api_keys.env"
TEMPLATE = "config/api_keys.example.env"


class KeystoreError(RuntimeError):
    """A guard failed. The message says how to fix it and never contains file content."""


class Keys(dict):
    """Name to key, non-blank only. repr and str show names, never values."""


def parse_env(text: str) -> Keys:
    """Parse NAME=value lines, comments and blank lines. KeystoreError names the bad line number."""
    return Keys()


def init_secrets(root: Path) -> bool:
    """Create the key file from the template. True if created, False if one already existed."""
    return False


def load_keys(root: Path) -> Keys:
    """Run every guard, then read. A missing file is a KeystoreError that mentions --init-secrets."""
    return Keys()
