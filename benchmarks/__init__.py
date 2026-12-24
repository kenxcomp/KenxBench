"""Unified parse benchmark. See DESIGN.md."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HARNESS_VERSION = 1  # bump when requests, scoring or metrics change
SCHEMA_VERSION = 1  # shape of published/leaderboard.json
