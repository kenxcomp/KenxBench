"""Fixture hand-off from kenotex-server.

The cases are not stored here. Each one embeds the system prompt the server
builds for that input, so the server repo stays the only source of the prompt:
its ignored cargo tests write the JSON, the runners in this directory read it.
A fixture file is a snapshot of the server checkout it was dumped from; dump
again after any prompt change.
"""
from __future__ import annotations

import json
import os
import sys

# (default path written by the cargo test, name of that test)
PARSE = ("/tmp/kenotex_eval_fixtures.json", "dump_siliconflow_eval_fixtures")


def load_cases(path: str, dump_test: str) -> list[dict]:
    if not os.path.exists(path):
        sys.exit(
            f"error: fixtures not found at {path}\n"
            f"  run in a kenotex-server checkout:\n"
            f"    cargo test --quiet {dump_test} -- --ignored --nocapture"
        )
    with open(path, encoding="utf-8") as f:
        return json.load(f)
