import json
import unittest
from collections import Counter
from graphlib import TopologicalSorter

from .scoring import CASES, deadline, embedding_inputs, prompt, score, semantic, track

DATA = json.loads(CASES.read_bytes())
BY_ID = {c["id"]: c for c in DATA}
GUIDED = BY_ID["zh_seed_swap"]
OPEN = BY_ID["en_newsletter_handoff"]
BRAIN = BY_ID["zh_commute"]


def example(case):
    if track(case) == "brainstorm":
        return [dict(idea=idea, first=first, minutes=3) for idea, first in (
            ("词根联想", "心里把第一个单词拆成词根"),
            ("离线抽认卡", "打开提前下载的词卡，遮住释义自测"),
            ("默写", "在手机备忘录默写昨天学的词"),
            ("观察造句", "在心里用昨天的单词描述车厢里的物件"),
            ("串联故事", "选昨天的三个词，默想一个故事开头"),
        )]
    due = deadline(case).isoformat()
    if track(case) == "open":
        return [dict(action=r, due=due) for r in case["references"]]
    items = {m["key"]: m for m in case["milestones"]}
    order = TopologicalSorter({k: m["after"] for k, m in items.items()}).static_order()
    return [dict(key=k, action=items[k]["reference"], due=due) for k in order]


def grade(case, rows):
    return score(case, json.dumps(rows))


class Checks(unittest.TestCase):
    def test_dataset(self):
        self.assertEqual(len(BY_ID), len(DATA))
        self.assertEqual(Counter((track(c), c["lang"]) for c in DATA),
                         {(mode, lang): n for mode, n in [("guided", 4), ("open", 2), ("brainstorm", 4)]
                          for lang in ("zh", "en")})
        for c in DATA:
            with self.subTest(case=c["id"]):
                self.assertIn(c["task"], prompt(c))
                if track(c) == "brainstorm":
                    self.assertGreater(c["minutes"], 0)
                    continue
                rows = example(c)
                self.assertEqual(grade(c, rows)["contract"], 1)
                self.assertNotIn(deadline(c).isoformat(), prompt(c))
                for r in rows:
                    self.assertNotIn(r["action"], prompt(c))
                if track(c) == "guided":
                    self.assertEqual(grade(c, rows[::-1])["dependency_order"], 0)

    def test_leap_day_and_order(self):
        rows = example(GUIDED)
        rows[0]["due"] = "2028-02-29"
        self.assertEqual(grade(GUIDED, rows)["contract"], 1)
        for value in ("2028-02-30", "2028-02-26", "2028-03-02", "20280229", "2028-2-29"):
            rows[0]["due"] = value
            self.assertEqual(grade(GUIDED, rows)["calendar"], 0)
        rows[0]["due"] = "2028-02-29"
        rows[1]["due"] = "2028-02-28"
        self.assertEqual(grade(GUIDED, rows)["calendar"], 0)
        for row in rows:
            row["due"] = "2028-02-28"
        self.assertEqual(grade(GUIDED, rows)["calendar"], 0)

    def test_missing_or_duplicate_step_invalidates_both_edges(self):
        rows = example(GUIDED)
        for bad in (rows[:1] + rows[2:], rows + rows[1:2]):
            scores = grade(GUIDED, bad)
            self.assertEqual(scores["key_coverage"], 2 / 3)
            self.assertEqual(scores["dependency_order"], 0)
            self.assertEqual(scores["contract"], 0)

    def test_parallel_order(self):
        case = BY_ID["en_focus_log"]
        rows = example(case)
        rows[1], rows[2] = rows[2], rows[1]
        self.assertEqual(grade(case, rows)["contract"], 1)

    def test_brainstorm(self):
        rows = example(BRAIN)
        self.assertEqual(grade(BRAIN, rows)["contract"], 1)
        self.assertEqual(grade(BRAIN, rows * 2)["contract"], 0)
        rows[1]["idea"] = " 词 根 联 想！"
        self.assertEqual(grade(BRAIN, rows)["distinct_ideas"], 0.8)
        rows[1]["minutes"] = 9
        self.assertEqual(grade(BRAIN, rows)["within_budget"], 0)
        rows[1]["minutes"] = True
        self.assertEqual(grade(BRAIN, rows)["schema"], 0)

    def test_bad_output(self):
        for raw in (None, "", "[]", "{}", "[null]", "[1]" * 2,
                    '[{"action":"one","action":"two","due":"2027-01-01"}]',
                    '[{"action":"   ","due":"2027-01-01"}]'):
            self.assertFalse(any(score(OPEN, raw).values()))

    def test_action_repetition(self):
        for case in (OPEN, GUIDED):
            rows = example(case)
            self.assertEqual(grade(case, rows[:2])["count"], 0)
            for r in rows:
                r["action"] = "Plan it"
            self.assertEqual(grade(case, rows)["contract"], 0)


class Embeddings(unittest.TestCase):
    def test_guided_reference_alignment(self):
        rows = example(GUIDED)
        texts = embedding_inputs(GUIDED, rows)
        self.assertEqual(texts[:3], texts[3:])
        basis = [[1, 0, 0], [0, 2, 0], [0, 0, 3]]
        self.assertEqual(semantic(GUIDED, rows, basis * 2)["reference_cosine"], 1)
        self.assertEqual(semantic(GUIDED, rows, basis + basis[1:] + basis[:1])["reference_cosine"], 0)

    def test_open_matches_permutation_without_reuse(self):
        rows = example(OPEN)
        basis = [[int(i == j) for j in range(4)] for i in range(4)]
        self.assertEqual(semantic(OPEN, rows, basis[::-1] + basis)["reference_cosine"], 1)
        self.assertEqual(semantic(OPEN, rows, basis[:1] * 4 + basis)["reference_cosine"], 0.25)
        self.assertEqual(semantic(OPEN, rows[:3], basis[:3] + basis)["reference_cosine"], 0.75)

    def test_diversity_and_bad_vectors(self):
        rows = example(BRAIN)
        basis = [[int(i == j) for j in range(5)] for i in range(5)]
        self.assertEqual(semantic(BRAIN, rows, basis)["mean_pair_cosine"], 0)
        self.assertEqual(semantic(BRAIN, rows, basis[:1] * 5)["mean_pair_cosine"], 1)
        for bad in ([0] * 5, [1], [float("nan")] * 5, [float("inf")] * 5):
            with self.assertRaises(ValueError):
                semantic(BRAIN, rows, basis[:4] + [bad])
