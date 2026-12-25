"""Unified parse benchmark. See DESIGN.md."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HARNESS_VERSION = 2  # bump when requests, scoring or metrics change
SCHEMA_VERSION = 2  # shape of published/leaderboard.json
