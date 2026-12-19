"""Regression tests for ``scoring.score_case``.

Run::

    python3 -m unittest discover -s kenotex_parse -p "test_*.py"
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scoring import score_case  # noqa: E402


class ScoreCaseEmptyEnvelopeTest(unittest.TestCase):
    """Empty envelopes were silently earning credit.

    The previous ``score_case`` skipped per-first-task field checks entirely
    when ``tasks`` was empty (so the denominator shrank — empty envelopes
    looked partially correct), and ``all_types``/``deadline_all`` used
    ``all(...)`` over an empty iterator which is vacuously True (so empty
    envelopes earned free credit on multi-task expectations). Both behaviors
    distorted exactly the failure mode the eval is supposed to catch.
    """

    def test_empty_envelope_per_first_task_checks_count_as_failed(self) -> None:
        # A per-first-task spec. The
        # denominator must include all of them; an empty envelope earns 0.
        envelope: dict = {"tasks": []}
        expected = {
            "task_count": 1,
            "type": "todo",
            "deadline_null": True,
            "startDate_null": True,
        }
        earned, total, _ = score_case(envelope, expected, "case_id")
        self.assertEqual(earned, 0.0)
        self.assertEqual(total, 4.0)

    def test_empty_envelope_does_not_earn_vacuous_all_types(self) -> None:
        # A multi-task spec: ``all_types`` over empty tasks
        # used to vacuously evaluate True; the empty envelope must score 0.
        envelope: dict = {"tasks": []}
        expected = {"task_count": 2, "all_types": ["todo"]}
        earned, total, _ = score_case(envelope, expected, "case_id")
        self.assertEqual(earned, 0.0)
        self.assertEqual(total, 2.0)

    def test_empty_envelope_does_not_earn_vacuous_deadline_all(self) -> None:
        # A multi-task spec with a shared date.
        envelope: dict = {"tasks": []}
        expected = {
            "task_count": 2,
            "all_types": ["event"],
            "deadline_all": "2026-05-09",
        }
        earned, total, _ = score_case(envelope, expected, "case_id")
        self.assertEqual(earned, 0.0)
        self.assertEqual(total, 3.0)

    def test_non_empty_match_still_earns_per_first_task(self) -> None:
        # Sanity: a correct envelope on a per-first-task case still scores
        # full marks after the refactor.
        envelope = {
            "tasks": [
                {
                    "type": "todo",
                    "deadline": None,
                    "startDate": None,
                }
            ]
        }
        expected = {
            "task_count": 1,
            "type": "todo",
            "deadline_null": True,
            "startDate_null": True,
        }
        earned, total, _ = score_case(envelope, expected, "case_id")
        self.assertEqual(earned, 4.0)
        self.assertEqual(total, 4.0)

    def test_non_empty_match_still_earns_multi_task_checks(self) -> None:
        # Sanity: a correct multi-task envelope still earns ``all_types``
        # and ``deadline_all`` after the vacuous-truth fix.
        envelope = {
            "tasks": [
                {"type": "event", "deadline": "2026-05-09T15:00:00"},
                {"type": "event", "deadline": "2026-05-09T17:00:00"},
            ]
        }
        expected = {
            "task_count": 2,
            "all_types": ["event"],
            "deadline_all": "2026-05-09",
        }
        earned, total, _ = score_case(envelope, expected, "case_id")
        self.assertEqual(earned, 3.0)
        self.assertEqual(total, 3.0)

    def test_leak_prevention_empty_envelope_loses_per_first_task_too(self) -> None:
        # C3_leak_prevention case: must_not_empty + type_in + task_count.
        # Old code only deducted must_not_empty (2 pts) and task_count (1 pt)
        # because per-first-task block was guarded by ``if tasks:``. Now
        # type_in is also in the denominator, so a leak-prevention empty
        # envelope scores 0/4 instead of 0/3 — the regression weight grows.
        envelope: dict = {"tasks": []}
        expected = {
            "task_count": 1,
            "type_in": ["note", "todo"],
            "must_not_empty": True,
        }
        earned, total, issues = score_case(envelope, expected, "case_id")
        self.assertEqual(earned, 0.0)
        self.assertEqual(total, 4.0)
        self.assertTrue(any("LEAK_PREVENTION_FAIL" in i for i in issues))


class ScoreCaseMalformedEnvelopeTest(unittest.TestCase):
    """Malformed task envelopes were either underweighted
    in the summary (``{"tasks": "..."}`` returned 0/1 as a non-error case) or
    crashed the whole eval (``{"tasks": ["string"]}`` reached ``str.get``).
    Both are treated as full-weight failures whose denominator equals the
    case's normal score_max — same as if the model had returned ``[]``.
    """

    def _expected_max(self, expected: dict) -> float:
        # Mirrors the sentinel call score_case uses to size the denominator
        # on malformed envelopes.
        _, total, _ = score_case({"tasks": []}, expected, "case_id")
        return total

    def test_tasks_string_treated_as_full_weight_failure(self) -> None:
        envelope: dict = {"tasks": "this is not a list"}
        expected = {
            "task_count": 1,
            "type": "todo",
            "deadline_null": True,
            "startDate_null": True,
        }
        earned, total, issues = score_case(envelope, expected, "case_id")
        self.assertEqual(earned, 0.0)
        self.assertEqual(total, self._expected_max(expected))
        self.assertEqual(total, 4.0)
        self.assertTrue(any("not array" in i for i in issues))

    def test_tasks_missing_treated_as_full_weight_failure(self) -> None:
        envelope: dict = {}
        expected = {"task_count": 2, "all_types": ["todo"]}
        earned, total, issues = score_case(envelope, expected, "case_id")
        self.assertEqual(earned, 0.0)
        self.assertEqual(total, 2.0)
        self.assertTrue(any("not array" in i for i in issues))

    def test_tasks_list_of_strings_does_not_crash(self) -> None:
        # Regression: previously t0.get(...) on a string would
        # AttributeError and abort the whole eval mid-run.
        envelope: dict = {"tasks": ["task1", "task2"]}
        expected = {
            "task_count": 2,
            "type": "todo",
            "all_types": ["todo"],
        }
        earned, total, issues = score_case(envelope, expected, "case_id")
        self.assertEqual(earned, 0.0)
        self.assertEqual(total, self._expected_max(expected))
        self.assertTrue(any("non-dict elements" in i for i in issues))

    def test_tasks_mixed_dict_and_string_does_not_crash(self) -> None:
        envelope: dict = {"tasks": [{"type": "todo"}, "garbage"]}
        expected = {"task_count": 2, "all_types": ["todo"]}
        earned, total, issues = score_case(envelope, expected, "case_id")
        self.assertEqual(earned, 0.0)
        self.assertEqual(total, 2.0)
        self.assertTrue(any("non-dict elements" in i for i in issues))


class ScoreCaseFieldTypeCoercionTest(unittest.TestCase):
    """Non-string values for string-like fields used to
    crash the eval mid-suite. ``int.startswith`` and ``list.startswith`` both
    raise ``AttributeError``, so a single ``{"deadline": 20260509}`` or a
    list-valued ``content`` aborted scoring of every subsequent case. Each
    string-like check now requires ``isinstance(..., str)`` before string
    methods run, with the ill-typed value reported via repr in the issue.
    """

    def test_deadline_int_does_not_crash_and_fails_check(self) -> None:
        envelope = {"tasks": [{"type": "todo", "deadline": 20260509}]}
        expected = {"task_count": 1, "type": "todo", "deadline": "2026-05-09"}
        earned, total, issues = score_case(envelope, expected, "case_id")
        # task_count + type pass, deadline fails because 20260509 is not a str.
        self.assertEqual(earned, 2.0)
        self.assertEqual(total, 3.0)
        self.assertTrue(any("deadline expected=" in i for i in issues))
        self.assertTrue(any("20260509" in i for i in issues))

    def test_content_non_string_does_not_crash_and_fails_check(self) -> None:
        envelope = {"tasks": [{"type": "note", "content": ["bullet1", "bullet2"]}]}
        expected = {"task_count": 1, "type": "note", "content_has_bullets": True}
        earned, total, issues = score_case(envelope, expected, "case_id")
        # task_count + type pass, content_has_bullets fails on non-string.
        self.assertEqual(earned, 2.0)
        self.assertEqual(total, 3.0)
        self.assertTrue(any("content_has_bullets violated" in i for i in issues))


class ScoreCaseDescriptionTest(unittest.TestCase):
    """`description_non_empty`: free-form text is expected back as a todo whose
    `description` keeps the original wording."""

    def test_long_description_earns_the_point(self) -> None:
        envelope = {"tasks": [{"type": "todo", "description": "x" * 60}]}
        expected = {"type": "todo", "description_non_empty": True,
                    "description_min_chars": 40}
        earned, total, issues = score_case(envelope, expected, "case_id")
        self.assertEqual((earned, total), (2.0, 2.0))
        self.assertEqual(issues, [])

    def test_placeholder_shorter_than_min_chars_fails(self) -> None:
        """A one-word placeholder does not count as keeping the original text."""
        envelope = {"tasks": [{"type": "todo", "description": "brainstorm"}]}
        expected = {"type": "todo", "description_non_empty": True,
                    "description_min_chars": 40}
        earned, total, issues = score_case(envelope, expected, "case_id")
        self.assertEqual((earned, total), (1.0, 2.0))
        self.assertTrue(any("description_non_empty violated" in i for i in issues))

    def test_missing_or_non_string_description_does_not_crash(self) -> None:
        for desc in (None, ["a", "b"], 42, "   "):
            envelope = {"tasks": [{"type": "todo", "description": desc}]}
            expected = {"description_non_empty": True}
            earned, total, issues = score_case(envelope, expected, "case_id")
            self.assertEqual((earned, total), (0.0, 1.0), f"description={desc!r}")
            self.assertTrue(any("description_non_empty violated" in i for i in issues))

    def test_empty_envelope_fails_the_check(self) -> None:
        """An empty envelope must not earn the point through t0={}."""
        earned, total, issues = score_case(
            {"tasks": []}, {"description_non_empty": True}, "case_id")
        self.assertEqual((earned, total), (0.0, 1.0))

    def test_key_absent_is_not_scored(self) -> None:
        """A case that does not declare the key gains no extra point."""
        earned, total, _ = score_case(
            {"tasks": [{"type": "todo"}]}, {"type": "todo"}, "case_id")
        self.assertEqual(total, 1.0)

    def test_deadline_all_with_int_does_not_crash(self) -> None:
        envelope = {
            "tasks": [
                {"type": "event", "deadline": 20260509},
                {"type": "event", "deadline": "2026-05-09T17:00"},
            ]
        }
        expected = {"task_count": 2, "all_types": ["event"], "deadline_all": "2026-05-09"}
        earned, total, issues = score_case(envelope, expected, "case_id")
        # task_count + all_types pass, deadline_all fails (one int leg).
        self.assertEqual(earned, 2.0)
        self.assertEqual(total, 3.0)
        self.assertTrue(any("deadline_all expected=" in i for i in issues))


if __name__ == "__main__":
    unittest.main()
