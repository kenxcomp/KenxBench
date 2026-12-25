"""Fail-closed validator for the published board. Rules: DESIGN.md, Validator."""
from __future__ import annotations

import ipaddress
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Callable, Iterable, Mapping

from benchmarks import HARNESS_VERSION, SCHEMA_VERSION
from benchmarks.catalog import Model
from benchmarks.keystore import looks_like_key
from benchmarks.metrics import DIAGNOSTIC_FIELDS, FLAG_FIELDS, MEASURED_FIELDS, with_flags
from benchmarks.suites import SUITES, Suite

# shape: keys, types, ranges. provenance: a string from nowhere allowed. flags: Pareto or threshold
# not reproducible. The rest are content scan rules.
RULES = ("shape", "provenance", "flags", "non_ascii", "secret", "network", "path", "corpus")

MAX_NUMBER = 1e9
RUN_CHARS = 20
MIN_INPUT_CHARS = 4

_BOARD_KEYS = {"schema_version", "generated_at", "harness_version", "accuracy_threshold_pct", "suites", "models"}
_SUITE_KEYS = {"id", "label", "case_count", "repeats", "fixture_digest"}
_CATALOG_TEXT = ("label", "provider", "api_model", "protocol")
_PRICE_KEYS = ("input_usd_per_1m", "output_usd_per_1m", "pricing_as_of")
_MODEL_KEYS = {"id", *_CATALOG_TEXT, *_PRICE_KEYS, "results"}


class SanitizationError(Exception):
    """violations: (rule, where) pairs, where is a JSON path such as "$.models[0].label",
    "json" or "markdown". Neither str() nor violations contains the offending text."""

    def __init__(self, violations: list[tuple[str, str]]):
        self.violations = violations
        super().__init__("; ".join(f"{rule} at {where}" for rule, where in violations))


@dataclass(frozen=True)
class Corpus:
    """Private text that must not surface."""
    prompts: tuple[str, ...] = field(default=(), repr=False)
    inputs: tuple[str, ...] = field(default=(), repr=False)
    outputs: tuple[str, ...] = field(default=(), repr=False)


def dump_board(board: dict) -> str:
    """The exact text written to leaderboard.json: 2-space indent, trailing newline, no NaN."""
    # Not escaping non-ASCII text keeps it visible to the content scan, which then refuses it.
    return json.dumps(board, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


# ---- layer 1: closed shape ----

def _is_number(value: object, high: float = MAX_NUMBER) -> bool:
    return type(value) in (int, float) and 0 <= value <= high


def _is_count(value: object, low: int = 0) -> bool:
    return type(value) is int and low <= value <= MAX_NUMBER


def _is_bool(value: object) -> bool:
    return isinstance(value, bool)


def _or_null(check: Callable[[object], bool]) -> Callable[[object], bool]:
    return lambda value: value is None or check(value)


def _is_rate(value: object) -> bool:
    return _is_number(value, 1)


def _is_percentage(value: object) -> bool:
    return _is_number(value, 100)


_METRIC_TYPES: dict[str, Callable[[object], bool]] = {
    "requests": lambda value: _is_count(value, 1),
    "successes": _is_count,
    "error_rate": _is_rate,
    "accuracy_pct": _is_percentage,
    "p50_ms": _or_null(_is_count),
    "avg_ms": _or_null(_is_count),
    "p95_ms": _or_null(_is_count),
    "usd_per_1k_requests": _or_null(_is_number),
    "usage_missing": _is_bool,
    "cost_estimated": _is_bool,
    "schema_valid_rate": _is_rate,
    "bare_json_rate": _is_rate,
    "leak_prevention_pass": _or_null(_is_bool),
    "intent_accuracy_pct": _or_null(_is_percentage),
    "field_accuracy_pct": _or_null(_is_percentage),
    "hallucination_rate": _or_null(_is_rate),
    "strict_schema_pass_rate": _or_null(_is_rate),
    "meets_threshold": _is_bool,
    "pareto_optimal": _or_null(_is_bool),
}


def _is_date(value: str) -> bool:
    try:
        return re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is not None and bool(date.fromisoformat(value))
    except ValueError:
        return False


def _is_timestamp(value: str) -> bool:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value):
        return False
    try:
        return bool(datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        return False


class _ShapeCheck:
    """Collects violations. A path only ever names known keys and list positions."""

    def __init__(self, catalog: Mapping[str, Model]):
        self.catalog = catalog
        self.violations: list[tuple[str, str]] = []
        self.proven: set[str] = set()  # catalog strings found where they belong

    def require(self, condition: object, where: str, rule: str = "shape") -> bool:
        if not condition:
            self.violations.append((rule, where))
        return bool(condition)

    def has_keys(self, value: object, keys: Iterable[str], where: str) -> bool:
        return self.require(isinstance(value, dict) and set(value) == set(keys), where)

    def text(self, value: object, is_allowed: Callable[[str], bool], where: str) -> bool:
        return self.require(isinstance(value, str), where) and self.require(is_allowed(value), where, "provenance")

    def board(self, board: object) -> None:
        if not self.has_keys(board, _BOARD_KEYS, "$"):
            return
        version = board["schema_version"]
        self.require(type(version) is int and version == SCHEMA_VERSION, "$.schema_version")
        self.require(_is_count(board["harness_version"], 1) and board["harness_version"] <= HARNESS_VERSION,
                     "$.harness_version")
        self.require(_is_number(board["accuracy_threshold_pct"], 100), "$.accuracy_threshold_pct")
        if not self.require(isinstance(board["suites"], list), "$.suites") \
                or not self.require(isinstance(board["models"], list), "$.models"):
            return
        if board["generated_at"] is not None:
            self.text(board["generated_at"], _is_timestamp, "$.generated_at")
        self.require((board["generated_at"] is None) == (not board["models"]), "$.generated_at")
        self.require(bool(board["suites"]) == bool(board["models"]), "$.suites")
        suite_ids = self.suites(board["suites"])
        self.models(board["models"], suite_ids)

    def suites(self, entries: list) -> list[str]:
        ids: list[str] = []
        for index, entry in enumerate(entries):
            where = f"$.suites[{index}]"
            if not self.has_keys(entry, _SUITE_KEYS, where):
                continue
            if self.text(entry["id"], SUITES.__contains__, f"{where}.id"):
                ids.append(entry["id"])
                self.text(entry["label"], SUITES[entry["id"]].label.__eq__, f"{where}.label")
            self.require(_is_count(entry["case_count"], 1), f"{where}.case_count")
            self.require(_is_count(entry["repeats"], 1), f"{where}.repeats")
            self.text(entry["fixture_digest"], lambda text: re.fullmatch("[0-9a-f]{12}", text) is not None,
                      f"{where}.fixture_digest")
        self.require(len(set(ids)) == len(ids), "$.suites")
        return ids

    def models(self, entries: list, suite_ids: list[str]) -> None:
        ids, used = [], set()
        for index, entry in enumerate(entries):
            where = f"$.models[{index}]"
            if not self.has_keys(entry, _MODEL_KEYS, where):
                continue
            if self.text(entry["id"], self.catalog.__contains__, f"{where}.id"):
                ids.append(entry["id"])
                self.catalog_text(entry, self.catalog[entry["id"]], where)
            else:  # without a known model no other string of the entry has a source
                self.violations.extend(("provenance", f"{where}.{name}") for name in _CATALOG_TEXT)
            self.pricing(entry, where)
            if self.has_keys(entry["results"], SUITES, f"{where}.results"):
                present = {name for name, row in entry["results"].items() if row is not None}
                used |= present
                self.require(present and present.issubset(suite_ids), f"{where}.results")
                for name in SUITES:
                    if name in present:
                        self.metrics(entry["results"][name], entry, SUITES[name], f"{where}.results.{name}")
        self.require(len(set(ids)) == len(ids), "$.models")
        self.require(used == set(suite_ids), "$.suites")

    def catalog_text(self, entry: dict, model: Model, where: str) -> None:
        self.proven.add(model.id)
        for name in _CATALOG_TEXT:
            if self.text(entry[name], getattr(model, name).__eq__, f"{where}.{name}"):
                self.proven.add(entry[name])

    def pricing(self, entry: dict, where: str) -> None:
        # Only the form: a price edited in the catalog must not invalidate a board already published.
        for name in _PRICE_KEYS[:2]:
            self.require(_or_null(_is_number)(entry[name]), f"{where}.{name}")
        if entry["pricing_as_of"] is not None:
            self.text(entry["pricing_as_of"], _is_date, f"{where}.pricing_as_of")
        self.require(len({entry[name] is None for name in _PRICE_KEYS}) == 1, f"{where}.pricing_as_of")

    def metrics(self, row: object, model: dict, suite: Suite, where: str) -> None:
        if not self.has_keys(row, MEASURED_FIELDS + FLAG_FIELDS, where):
            return
        if not all([self.require(is_valid(row[name]), f"{where}.{name}") for name, is_valid in _METRIC_TYPES.items()]):
            return
        self.require(row["successes"] <= row["requests"], f"{where}.successes")
        if suite.diagnose is None:
            for name in DIAGNOSTIC_FIELDS:
                self.require(row[name] is None, f"{where}.{name}")
        for name in ("p50_ms", "avg_ms", "p95_ms"):
            self.require((row[name] is None) == (row["successes"] == 0), f"{where}.{name}")
        cost = row["usd_per_1k_requests"]
        self.require(cost is None or model["input_usd_per_1m"] is not None, f"{where}.usd_per_1k_requests")
        self.require(row["cost_estimated"] == (row["usage_missing"] and cost is not None), f"{where}.cost_estimated")


def _flag_violations(board: dict) -> list[tuple[str, str]]:
    """Recompute the flags of a board whose shape is already valid."""
    violations = []
    for suite in SUITES:
        rows = {entry["id"]: entry["results"][suite] for entry in board["models"] if entry["results"][suite]}
        expected = with_flags(rows, board["accuracy_threshold_pct"])
        violations.extend(
            ("flags", f"$.models[{index}].results.{suite}.{name}")
            for index, entry in enumerate(board["models"]) if entry["id"] in rows
            for name in FLAG_FIELDS if entry["results"][suite][name] is not expected[entry["id"]][name]
        )
    return violations


# ---- layer 2: content scan ----

_NETWORK = re.compile(
    r"[a-z][a-z0-9+.-]*://|(?<![a-z0-9])www\.|(?<![a-z0-9])localhost(?![a-z0-9])"
    r"|(?<![0-9])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![0-9])"
    r"|[a-z0-9_-]+\.(?:local|internal|lan)(?![a-z0-9])",
    re.IGNORECASE,
)
_IPV6_CANDIDATE = re.compile(r"[0-9A-Fa-f:]{3,}")
_PATH = re.compile(
    r"(?<![A-Za-z0-9._~/-])/[A-Za-z0-9._-]"  # a slash that does not continue a name such as vendor/model
    r"|/(?:Users|home|tmp|var|etc|private|root|opt|usr|mnt|Volumes)/"
    r"|~[A-Za-z0-9._-]*/"
    r"|(?<![A-Za-z0-9])[A-Za-z]:[\\/]"
    r"|\\\\[A-Za-z0-9]"
)


def _has_ipv6(text: str) -> bool:
    for run in _IPV6_CANDIDATE.findall(text):
        for candidate in {run, run[1:], run[:-1], run[1:-1]} - {"::"}:  # a colon around it may be punctuation
            try:
                ipaddress.IPv6Address(candidate)
            except ValueError:
                continue
            return True
    return False


def _fold(text: str) -> str:
    return " ".join(text.casefold().split())


def _has_secret(text: str, secrets: list[str]) -> bool:
    return looks_like_key(text) or any(form in text for secret in secrets for form in (secret, json.dumps(secret)[1:-1]))


class _CorpusScan:
    def __init__(self, corpus: Corpus, proven: set[str]):
        self.inputs = {text for text in map(_fold, corpus.inputs) if len(text) >= MIN_INPUT_CHARS}
        self.texts = {_fold(text) for text in (*corpus.prompts, *corpus.inputs, *corpus.outputs)}
        names = sorted({_fold(name) for name in proven}, key=len, reverse=True)
        self.names = re.compile(rf"(?<![a-z0-9])(?:{'|'.join(map(re.escape, names))})(?![a-z0-9])") if names else None

    def _without_names(self, text: str) -> str:
        # A separator instead of nothing, so that removal cannot join its neighbors into a match.
        return self.names.sub("\0", _fold(text)) if self.names else _fold(text)

    def is_input(self, value: str) -> bool:
        return _fold(value) in self.inputs

    def holds_input(self, text: str, own_text: Iterable[str] = ()) -> bool:
        """An input that is itself a piece of own_text, such as "rate", would match every board and is skipped."""
        text, own = self._without_names(text), [_fold(phrase) for phrase in own_text]
        return any(private in text and not any(private in phrase for phrase in own) for private in self.inputs)

    def shares_run(self, text: str) -> bool:
        text = self._without_names(text)
        runs = {text[start:start + RUN_CHARS] for start in range(len(text) - RUN_CHARS + 1)}
        # A run without any letter or digit, such as a table rule, says nothing about its source.
        runs = {run for run in runs if any(char.isalnum() for char in run)}
        return bool(runs) and any(private[start:start + RUN_CHARS] in runs
                   for private in self.texts for start in range(len(private) - RUN_CHARS + 1))


def _scan(where: str, text: str, secrets: list[str]) -> list[tuple[str, str]]:
    found = {
        "non_ascii": re.search(r"[^\n\x20-\x7e]", text) is not None,
        "secret": _has_secret(text, secrets),
        "network": _NETWORK.search(text) is not None or _has_ipv6(text),
        "path": _PATH.search(text) is not None,
    }
    return [(rule, where) for rule in RULES if found.get(rule)]


def string_leaves(value: object) -> list[str]:
    """Every string in a decoded JSON value, object keys included."""
    found, pending = [], [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            found.append(item)
        elif isinstance(item, dict):
            pending.extend([*item, *item.values()])
        elif isinstance(item, (list, tuple)):
            pending.extend(item)
    return found


def _board_texts(board: object) -> list[str] | None:
    """The JSON file and every string that it escapes, or None if the board is not JSON."""
    try:
        text = dump_board(board)
    except (TypeError, ValueError, RecursionError):
        return None
    # JSON escapes could hide a line break or a quote from the scan, so such strings are also read plain.
    return [text, *(item for item in string_leaves(board) if json.dumps(item, ensure_ascii=False) != f'"{item}"')]


def _own_values(board: dict) -> list[str]:
    """What a board with a valid shape says beyond catalog names. Everything else in it is a key, number or ID."""
    values = [board["generated_at"], *(suite[name] for suite in board["suites"] for name in ("label", "fixture_digest")),
              *(model["pricing_as_of"] for model in board["models"])]
    return [value for value in values if value is not None]


def _corpus_violations(scan: _CorpusScan, board: object, parts: list[str], markdown: object, *,
                       shape_is_valid: bool, fixed_text: Iterable[str]) -> list[tuple[str, str]]:
    if shape_is_valid:
        # Every key and the JSON syntax are fixed. Compared as text, they would match ordinary answers:
        # `": "2031-01-02", "re` is part of the board and of any task with that deadline and a recurrence.
        values = _own_values(board)
        in_json = any(scan.is_input(value) or scan.shares_run(value) for value in values)
        own_text = [*fixed_text, *values]
    else:
        in_json = any(scan.holds_input(part) or scan.shares_run(part) for part in parts)
        own_text = []
    in_markdown = isinstance(markdown, str) and (scan.holds_input(markdown, own_text) or scan.shares_run(markdown))
    return [("corpus", where) for where, found in (("json", in_json), ("markdown", in_markdown)) if found]


def validate(board: object, markdown: str, *, catalog: Mapping[str, Model],
             corpus: Corpus | None, secrets: Iterable[str], fixed_text: Iterable[str] = ()) -> None:
    """Raise SanitizationError unless both layers pass. corpus=None is for --check only.

    fixed_text: wording that the Markdown of every board contains, such as column names.
    """
    shape = _ShapeCheck(catalog)
    shape.board(board)
    violations = shape.violations
    shape_is_valid = not violations
    if shape_is_valid:
        violations.extend(_flag_violations(board))

    secrets = [secret for secret in secrets if secret]
    parts = _board_texts(board)
    if parts is None:
        violations.append(("shape", "json"))
        parts = []
    violations.extend(item for part in parts for item in _scan("json", part, secrets))
    if isinstance(markdown, str):
        violations.extend(_scan("markdown", markdown, secrets))
    else:
        violations.append(("shape", "markdown"))
    if corpus is not None:
        scan = _CorpusScan(corpus, shape.proven)
        if not any(scan.texts) and not (isinstance(board, dict) and board.get("models") == []):
            violations.append(("corpus", "json"))  # results without the text to compare them with
        violations.extend(_corpus_violations(scan, board, parts, markdown,
                                             shape_is_valid=shape_is_valid, fixed_text=fixed_text))
    if violations:
        raise SanitizationError(list(dict.fromkeys(violations)))
