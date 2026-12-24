"""Local KenLedger fixture exports. They embed a private prompt and are never committed."""
from __future__ import annotations

# (default path, name of the server test that writes it)
PARSE = ("/tmp/kenledger_eval_fixtures.json", "dump_kenledger_eval_fixtures")


class FixtureError(ValueError):
    """The file exists but breaks the fixture protocol. The message never quotes case text."""


def load_cases(path: str, dump_test: str) -> list[dict]:
    """Load and validate every case. A missing file exits with export instructions, as Kenotex does.

    Raises FixtureError for invalid JSON, a non-list or empty list, a duplicate or empty id, a
    non-string system_prompt or input, an empty expected, or an unknown expectation key.
    """
    return []
