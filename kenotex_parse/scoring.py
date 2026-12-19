"""Field-level scorer shared by every Kenotex parse benchmark runner.

One `expected` spec per fixture case; each declared check is worth 1 point
(`must_not_empty` is worth 2). The denominator is fixed by the spec, so an empty
or malformed envelope fails its checks instead of skipping them.

Expectation keys: task_count, type, type_in, deadline, time, deadline_null,
startDate_null, recurrence_null, recurrence_frequency, recurrence_dayOfMonth,
content_has_bullets, description_non_empty (+ description_min_chars), all_types,
deadline_all, must_not_empty. Add a key here once; all runners pick it up.
"""
from __future__ import annotations


def score_case(envelope: dict, expected: dict, case_id: str) -> tuple[float, float, list[str]]:
    """Score one case. Returns (earned, max, issues). Each check = 1pt."""
    earned, total = 0.0, 0.0
    issues: list[str] = []

    tasks = envelope.get("tasks")
    if not isinstance(tasks, list):
        # Malformed envelope (e.g. {"tasks": "..."}): the model produced a
        # well-formed JSON object but populated `tasks` with a non-list. Score
        # as a full-weight failure with the case's expected score_max so
        # garbage outputs don't get folded into the summary at an artificial
        # 1-point underweight that hides bad models. The recursive sentinel
        # call only descends one level — `{"tasks": []}` always satisfies
        # both the `isinstance(..., list)` check and the per-element dict
        # check below, so it cannot loop.
        _, expected_max, _ = score_case({"tasks": []}, expected, case_id)
        return (
            0.0,
            max(expected_max, 1.0),
            [
                f"envelope.tasks missing or not array (got {type(tasks).__name__})"
            ],
        )

    if any(not isinstance(t, dict) for t in tasks):
        # Malformed envelope (e.g. {"tasks": ["string-instead-of-object"]}):
        # downstream `t.get(...)` calls would `AttributeError` and crash the
        # whole eval. Same full-weight failure treatment as the non-list
        # case above.
        bad_types = [type(t).__name__ for t in tasks if not isinstance(t, dict)]
        _, expected_max, _ = score_case({"tasks": []}, expected, case_id)
        return (
            0.0,
            max(expected_max, 1.0),
            [
                f"envelope.tasks contained non-dict elements: {bad_types[:3]}"
            ],
        )

    # Hard rule: leak-prevention case must NOT be empty
    if expected.get("must_not_empty"):
        total += 2  # weighted: critical regression
        if len(tasks) >= 1:
            earned += 2
        else:
            issues.append("CRITICAL: empty envelope on leak-prevention case (LEAK_PREVENTION_FAIL)")

    # Task count
    expected_count = expected.get("task_count")
    if expected_count is not None:
        total += 1
        if len(tasks) == expected_count:
            earned += 1
        else:
            issues.append(f"task_count expected={expected_count} got={len(tasks)}")

    # Per-first-task fields. The denominator (`total`) for these expectations
    # is fixed by the case spec — an empty envelope cannot duck out of those
    # checks by skipping them, it just fails them. `t0` falls back to `{}` so
    # `.get(...)` reads return None and the field comparisons resolve to a
    # well-formed "got=None" issue message.
    t0 = tasks[0] if tasks else {}

    if "type" in expected:
        total += 1
        actual_type = t0.get("type") or t0.get("itemType")
        if tasks and actual_type == expected["type"]:
            earned += 1
        else:
            issues.append(f"type expected={expected['type']} got={actual_type}")

    if "type_in" in expected:
        total += 1
        actual_type = t0.get("type") or t0.get("itemType")
        if tasks and actual_type in expected["type_in"]:
            earned += 1
        else:
            issues.append(f"type expected_in={expected['type_in']} got={actual_type}")

    if "deadline" in expected:
        total += 1
        actual = t0.get("deadline")
        if tasks and isinstance(actual, str) and actual.startswith(expected["deadline"]):
            earned += 1
        else:
            issues.append(f"deadline expected={expected['deadline']} got={actual!r}")

    if "time" in expected:
        total += 1
        if tasks and t0.get("time") == expected["time"]:
            earned += 1
        else:
            issues.append(f"time expected={expected['time']} got={t0.get('time')}")

    if expected.get("deadline_null"):
        total += 1
        if tasks and t0.get("deadline") in (None, ""):
            earned += 1
        else:
            issues.append(f"deadline_null violated: {t0.get('deadline')}")

    if expected.get("startDate_null"):
        total += 1
        if tasks and t0.get("startDate") in (None, ""):
            earned += 1
        else:
            issues.append(f"startDate_null violated: {t0.get('startDate')}")

    if expected.get("recurrence_null"):
        total += 1
        if tasks and t0.get("recurrence") in (None, {}, ""):
            earned += 1
        else:
            issues.append(f"recurrence_null violated: {t0.get('recurrence')}")

    if "recurrence_frequency" in expected:
        total += 1
        rec = t0.get("recurrence") or {}
        if tasks and isinstance(rec, dict) and rec.get("frequency") == expected["recurrence_frequency"]:
            earned += 1
        else:
            issues.append(f"recurrence.frequency expected={expected['recurrence_frequency']} got={rec.get('frequency') if isinstance(rec, dict) else rec}")

    if "recurrence_dayOfMonth" in expected:
        total += 1
        rec = t0.get("recurrence") or {}
        if tasks and isinstance(rec, dict) and rec.get("dayOfMonth") == expected["recurrence_dayOfMonth"]:
            earned += 1
        else:
            issues.append(f"recurrence.dayOfMonth expected={expected['recurrence_dayOfMonth']} got={rec.get('dayOfMonth') if isinstance(rec, dict) else rec}")

    if expected.get("content_has_bullets"):
        total += 1
        content = t0.get("content")
        has_bullets = isinstance(content, str) and (
            "- " in content or "\n-" in content or content.startswith("-")
        )
        if tasks and has_bullets:
            earned += 1
        else:
            issues.append(
                f"content_has_bullets violated, content={repr(content)[:80]}"
            )

    # Free-form text (a brainstorm, a meeting fragment) is expected back as a todo
    # whose `description` keeps the original wording. `content_has_bullets` predates
    # that contract and checks `content`, which a correct model no longer fills.
    # `description_min_chars` rejects a one-word placeholder.
    if expected.get("description_non_empty"):
        total += 1
        desc = t0.get("description")
        min_chars = expected.get("description_min_chars", 1)
        ok = isinstance(desc, str) and len(desc.strip()) >= min_chars
        if tasks and ok:
            earned += 1
        else:
            issues.append(
                f"description_non_empty violated (min={min_chars}), "
                f"description={repr(desc)[:80]}"
            )

    # Multi-task per-task type checks. `all([])` is vacuously True, so
    # without the `tasks and …` guard an empty envelope would silently earn
    # full credit on multi-task expectations — exactly the failure mode the
    # eval is meant to catch.
    if "all_types" in expected:
        total += 1
        all_t = expected["all_types"]
        actual_types = [t.get("type") or t.get("itemType") for t in tasks]
        if tasks and all(t in all_t for t in actual_types):
            earned += 1
        else:
            issues.append(f"all_types expected each in {all_t} got={actual_types}")

    if "deadline_all" in expected:
        total += 1
        deadlines = [t.get("deadline") for t in tasks]
        if tasks and all(
            isinstance(d, str) and d.startswith(expected["deadline_all"])
            for d in deadlines
        ):
            earned += 1
        else:
            issues.append(
                f"deadline_all expected={expected['deadline_all']} got={deadlines!r}"
            )

    return (earned, total, issues)
