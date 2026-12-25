"""Validation of raw result files before anything is built from them. Rules: DESIGN.md, Published board."""
from __future__ import annotations

import re
from dataclasses import fields

from benchmarks import HARNESS_VERSION
from benchmarks.metrics import CHECK_GROUPS
from benchmarks.providers import CallResult
from benchmarks.suites import SUITES

RAW_SCHEMA_VERSION = 2

_DOCUMENT_KEYS = {"schema_version", "kind", "harness_version", "started_at", "complete", "partial",
                  "repeats", "suites", "models", "rows"}
_ROW_KEYS = {"suite", "model", "case_id", "round", "result", "schema_valid", "leak_pass",
             "earned", "possible", "issues", "checks"}
_RESULT_KEYS = {item.name for item in fields(CallResult)}


class PublishError(ValueError):
    """The raw files cannot form a fair board. The message never quotes case text."""


def require(condition: object, where: str, rule: str) -> None:
    if not condition:
        raise PublishError(f"{where}: {rule}")


def _is_count(value: object, low: int = 0) -> bool:
    return type(value) is int and value >= low


def _is_points(value: object) -> bool:
    return type(value) in (int, float) and 0 <= value <= 1e6


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _has_keys(value: object, keys: set[str]) -> bool:
    return isinstance(value, dict) and set(value) == keys


def _check_header(doc: object, where: str) -> None:
    require(_has_keys(doc, _DOCUMENT_KEYS), where, "is not a raw result file of this harness")
    require(type(doc["schema_version"]) is int and doc["schema_version"] == RAW_SCHEMA_VERSION
            and doc["kind"] == "parse-raw",
            where, "has an unknown raw format")
    require(type(doc["harness_version"]) is int and doc["harness_version"] == HARNESS_VERSION, where,
            "was written by another harness version; run it again")
    require(isinstance(doc["started_at"], str), where, "started_at must be a string")
    require(doc["complete"] is True, where, "the run did not finish")
    require(doc["partial"] is False, where, "the run covers only some of the cases")
    require(_is_count(doc["repeats"], 1), where, "repeats must be a positive integer")


def _check_suites(suites: object, where: str) -> None:
    require(isinstance(suites, dict) and suites and set(suites) <= set(SUITES), where, "names no or unknown suites")
    for suite_id, entry in suites.items():
        place = f"{where}, {suite_id}"
        require(_has_keys(entry, {"fixture_digest", "case_count", "cases"}), place, "malformed suite entry")
        digest, cases = entry["fixture_digest"], entry["cases"]
        require(isinstance(digest, str) and re.fullmatch("[0-9a-f]{12}", digest), place, "malformed digest")
        require(isinstance(cases, list) and cases, place, "case texts are missing")
        for case in cases:
            require(_has_keys(case, {"id", "system_prompt", "input"}) and all(map(_is_text, case.values())),
                    place, "a case text is missing")
        require(len({case["id"] for case in cases}) == len(cases), place, "a case appears twice")
        require(type(entry["case_count"]) is int and entry["case_count"] == len(cases), place,
                "case_count does not match the cases")


def _check_models(models: object, where: str) -> None:
    require(isinstance(models, dict) and models, where, "names no models")
    for entry in models.values():
        require(_has_keys(entry, {"request_fingerprint"}) and isinstance(entry["request_fingerprint"], str),
                where, "malformed model entry")


def _is_result(result: object) -> bool:
    if not _has_keys(result, _RESULT_KEYS):
        return False
    tokens = (result["input_tokens"], result["output_tokens"])
    if result["ok"] is True:
        # Without its text a successful answer could not be compared with the board.
        outcome = result["error_kind"] is None and isinstance(result["answer"], dict) and _is_text(result["text"])
    else:
        outcome = result["ok"] is False and _is_text(result["error_kind"]) and result["answer"] is None
    return (
        outcome
        and (result["http_status"] is None or _is_count(result["http_status"]))
        and _is_count(result["latency_ms"]) and _is_count(result["attempts"], 1)
        and (tokens == (None, None) or all(map(_is_count, tokens)))
        and isinstance(result["bare_json"], bool)
        and all(result[name] is None or isinstance(result[name], str) for name in ("text", "error_detail"))
    )


def _is_counter(value: object) -> bool:
    """[passed, total]"""
    return isinstance(value, list) and len(value) == 2 and all(map(_is_count, value)) and value[0] <= value[1]


def _is_checks(checks: object, row: dict) -> bool:
    """Need a row whose score and call result are already valid."""
    if not _has_keys(checks, set(CHECK_GROUPS)) or not all(map(_is_counter, checks.values())):
        return False
    (guards_passed, guards), (fields_passed, every_field) = checks["null_guard"], checks["field"]
    # Every guard is also a field check, so its passes and its failures must both be found there.
    # The other groups are disjoint, and each of their checks is worth at least one point of the row.
    passed, total = (sum(checks[name][index] for name in CHECK_GROUPS if name != "null_guard") for index in (0, 1))
    return (
        guards_passed <= fields_passed and guards - guards_passed <= every_field - fields_passed
        and checks["strict_schema"][1] <= 1
        and passed <= row["earned"] and total <= row["possible"]
        and (row["result"]["ok"] or passed == 0)
    )


def _check_rows(doc: dict, where: str) -> None:
    require(isinstance(doc["rows"], list), where, "rows must be a list")
    seen = set()
    for number, row in enumerate(doc["rows"], start=1):
        place = f"{where}, row {number}"
        require(_has_keys(row, _ROW_KEYS), place, "malformed row")
        require(all(isinstance(row[name], str) for name in ("suite", "model", "case_id")) and _is_count(row["round"], 1),
                place, "malformed identity")
        require(row["suite"] in doc["suites"], place, "names a suite that the file does not cover")
        require(_is_result(row["result"]), place, "malformed call result")
        require(isinstance(row["schema_valid"], bool)
                and (row["leak_pass"] is None or isinstance(row["leak_pass"], bool)), place, "malformed gate")
        require(_is_points(row["earned"]) and _is_points(row["possible"])
                and row["earned"] <= row["possible"] and row["possible"] > 0, place, "malformed score")
        require(isinstance(row["issues"], list), place, "malformed issues")
        require(row["checks"] is None if SUITES[row["suite"]].diagnose is None
                else _is_checks(row["checks"], row), place, "malformed check counters")
        seen.add((row["model"], row["suite"], row["case_id"], row["round"]))
    wanted = {
        (model, suite, case["id"], round_number)
        for model in doc["models"] for suite, entry in doc["suites"].items()
        for case in entry["cases"] for round_number in range(1, doc["repeats"] + 1)
    }
    require(seen == wanted and len(doc["rows"]) == len(wanted), where,
            "rows are not exactly one per model, suite, case and round")


def check_documents(raw_docs: list[dict]) -> None:
    for number, doc in enumerate(raw_docs, start=1):
        where = f"raw file {number}"
        _check_header(doc, where)
        _check_suites(doc["suites"], where)
        _check_models(doc["models"], where)
        _check_rows(doc, where)
