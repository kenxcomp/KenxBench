"""Deterministic checks for two synthetic tasks. No provider or server dependencies."""
import json
import re
import unicodedata
from collections import Counter
from datetime import date, timedelta
from itertools import combinations, permutations
from math import hypot, isfinite
from pathlib import Path

CASES = Path(__file__).with_name("cases.json")
IDEAS = 5


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def parse(raw):
    obj = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(obj, list) or not obj:
        raise ValueError("expected a nonempty array")
    return obj


def deadline(case):
    return date.fromisoformat(case["start"]) + timedelta(days=case["days"])


def track(case):
    if case["suite"] == "brainstorm":
        return "brainstorm"
    return "guided" if "milestones" in case else "open"


def prompt(case):
    zh = case["lang"] == "zh"
    if case["suite"] == "decompose":
        start, days = case["start"], case["days"]
        guided = track(case) == "guided"
        zh_task = "按执行顺序安排这些成果，每个 key 恰好一次。" if guided else "自主拆成 3 到 6 步。"
        en_task = ("Schedule the outcomes, each key exactly once." if guided
                   else "Break this goal into 3 to 6 steps of your choosing.")
        instruction = (
            f"从 {start}（第0天）开始，截止日为第{days}天。{zh_task}"
            "每项写一个不同的具体动作和可检查的产出。前置成果必须排在依赖它的成果之前，允许同日完成。"
            "日期不能超出范围，按日期升序，最后一项恰在截止日完成。"
            if zh else
            f"Starting on {start} (day 0), finish on day {days}. {en_task} "
            "Give a distinct concrete action and verifiable deliverable per outcome. "
            "Order prerequisites before dependents, even on the same day. Use nondecreasing dates "
            "within the window and end exactly on the deadline."
        )
        shape = '[{"action":"…","due":"YYYY-MM-DD"}]'
        if guided:
            labels = {m["key"]: m["label"] for m in case["milestones"]}
            instruction += (" 无序成果清单 " if zh else " Unordered outcomes ") + json.dumps(labels, ensure_ascii=False)
            shape = '[{"key":"…","action":"…","due":"YYYY-MM-DD"}]'
    else:
        minutes = case["minutes"]
        instruction = (
            f"给出{IDEAS}个思路不同且实用的方案。每个写明想法、具体第一步和这一步预计所需的分钟数"
            f"（1 到 {minutes} 的整数）。" if zh else
            f"Give {IDEAS} distinct, useful approaches. For each give the idea, a concrete first "
            f"action and its estimated duration in whole minutes (1 to {minutes})."
        )
        shape = '[{"idea":"…","first":"…","minutes":1}]'
    output = "只返回中文内容的 JSON 数组，字段严格如下 " if zh else (
        "Return only a JSON array in English with exactly these fields "
    )
    return "\n".join((case["task"], instruction, output + shape))


def _normal(text):
    return "".join(ch for ch in unicodedata.normalize("NFKC", text).casefold() if ch.isalnum())


def _rows_valid(rows, mode):
    fields = {"guided": {"key", "action", "due"}, "open": {"action", "due"},
              "brainstorm": {"idea", "first", "minutes"}}[mode]
    for row in rows:
        if not isinstance(row, dict) or set(row) != fields:
            return False
        for k, v in row.items():
            if k == "minutes":
                if type(v) is not int:
                    return False
            elif not isinstance(v, str) or not _normal(v) or any(0xD800 <= ord(c) <= 0xDFFF for c in v):
                return False
    return True


def _in_window(value, case):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return False
    try:
        return date.fromisoformat(case["start"]) <= date.fromisoformat(value) <= deadline(case)
    except ValueError:
        return False


def _plan(case, rows):
    required = {m["key"] for m in case["milestones"]}
    keys = [r["key"] for r in rows]
    counts = Counter(keys)
    positions = {k: i for i, k in enumerate(keys) if counts[k] == 1 and k in required}
    edges = [(p, m["key"]) for m in case["milestones"] for p in m["after"]]
    return {
        "key_coverage": len(positions) / len(required),
        "exact_keys": int(len(rows) == len(positions) == len(required)),
        "dependency_order": sum(
            a in positions and b in positions and positions[a] < positions[b]
            for a, b in edges
        ) / len(edges),
    }


def score(case, raw):
    """All attempts contribute, including missing or malformed responses."""
    mode = track(case)
    names = {
        "guided": ("calendar", "distinct_actions", "key_coverage", "exact_keys", "dependency_order"),
        "open": ("calendar", "distinct_actions"),
        "brainstorm": ("within_budget", "distinct_ideas"),
    }[mode]
    metrics = dict.fromkeys(("schema", "count", "contract", *names), 0)
    try:
        rows = parse(raw)
    except (ValueError, TypeError, RecursionError):
        return metrics
    if not _rows_valid(rows, mode):
        return metrics
    metrics["schema"] = 1
    if mode != "brainstorm":
        dates = [r["due"] for r in rows]
        valid = all(_in_window(d, case) for d in dates)
        metrics["calendar"] = int(valid and dates == sorted(dates) and dates[-1] == deadline(case).isoformat())
        if mode == "guided":
            metrics["count"] = int(len(rows) == len(case["milestones"]))
            metrics.update(_plan(case, rows))
        else:
            metrics["count"] = int(3 <= len(rows) <= 6)
        metrics["distinct_actions"] = len({_normal(r["action"]) for r in rows}) / len(rows)
    else:
        target = IDEAS
        metrics["count"] = int(len(rows) == target)
        metrics.update(
            within_budget=int(all(1 <= r["minutes"] <= case["minutes"] for r in rows)),
            distinct_ideas=len({_normal(r["idea"]) for r in rows[:target]}) / target,
        )
    metrics["contract"] = int(all(metrics[k] == 1 for k in metrics if k != "contract"))
    return metrics


def embedding_inputs(case, rows):
    if case["suite"] == "brainstorm":
        return [r["idea"] for r in rows]
    if track(case) == "open":
        return [r["action"] for r in rows] + case["references"]
    references = {m["key"]: m["reference"] for m in case["milestones"]}
    return [r["action"] for r in rows] + [references[r["key"]] for r in rows]


def _unit(v):
    if not isinstance(v, list) or not v or not all(type(x) in (float, int) and isfinite(x) for x in v):
        raise ValueError("invalid embedding")
    length = hypot(*v)
    if not length or not isfinite(length):
        raise ValueError("invalid norm")
    return [x / length for x in v]


def semantic(case, rows, vectors):
    """Diagnostics only, for complete key sets or five ideas, without similarity thresholds."""
    if len(vectors) != len(embedding_inputs(case, rows)):
        raise ValueError("incomplete embeddings")
    units = [_unit(v) for v in vectors]
    if len({len(v) for v in units}) != 1:
        raise ValueError("inconsistent dimensions")

    def cosine(a, b):
        return sum(x * y for x, y in zip(a, b))

    n = len(rows)
    pairs = [cosine(a, b) for a, b in combinations(units[:n], 2)]
    result = {"mean_pair_cosine": sum(pairs) / len(pairs), "max_pair_cosine": max(pairs)}
    if track(case) == "open":
        # At most six actions. A single generic action cannot satisfy several references.
        refs = units[n:]
        small, large = sorted((refs, units[:n]), key=len)
        matrix = [[cosine(a, b) for b in large] for a in small]
        best = max(sum(matrix[i][j] for i, j in enumerate(match))
                   for match in permutations(range(len(large)), len(small)))
        result["reference_cosine"] = best / len(refs)
    elif track(case) == "guided":
        result["reference_cosine"] = sum(cosine(units[i], units[i + n]) for i in range(n)) / n
    return result
