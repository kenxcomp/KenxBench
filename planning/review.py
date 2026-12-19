"""Mix saved runs for two independent human reviewers. No model calls."""
import argparse
import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path

from .runner import CASES_HASH, VERSION, aggregate, new_file
from .scoring import CASES, parse, prompt

DIMENSIONS = {
    "decompose": ("coverage", "actionability", "feasibility"),
    "brainstorm": ("usefulness", "breadth", "originality", "specificity"),
}


def check_runs(runs):
    """Only compare complete runs of the same tasks and generation settings."""
    models = set()
    baseline = None
    for run in runs:
        model = run["model"]
        if model in models:
            raise ValueError("use one result file per distinct model")
        models.add(model)
        if run["cases_hash"] != CASES_HASH or run["version"] != VERSION:
            raise ValueError("incompatible benchmark snapshot")
        rows = run["rows"]
        ids = {r["id"] for r in rows}
        expected = {(i, k) for i in range(1, run["repeats"] + 1) for k in ids}
        if not rows or len(rows) != len(expected) or {(r["round"], r["id"]) for r in rows} != expected:
            raise ValueError("incomplete or duplicate attempts")
        settings = expected, run["temperature"], run["max_tokens"], run["seed"]
        if baseline is not None and settings != baseline:
            raise ValueError("mismatched tasks, rounds or settings")
        baseline = settings


def packet(runs):
    check_runs(runs)
    cases = {c["id"]: c for c in json.loads(CASES.read_bytes())}
    items = {}
    for run in runs:
        for row in run["rows"]:
            if not row["quality"]["count"]:
                continue
            case = cases[row["id"]]
            items[token(run, row)] = dict(
                task=prompt(case), answer=parse(row["raw"]),
                ratings=dict.fromkeys(DIMENSIONS[case["suite"]]),
            )
    return items


def token(run, row):
    identity = [run["model"], row["round"], row["id"], row["raw"]]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:24]


def evaluate(runs, sheets):
    expected = packet(runs)
    if len(sheets) != 2:
        raise ValueError("two independent sheets required")
    for sheet in sheets:
        if sheet.keys() != expected.keys():
            raise ValueError("missing or unexpected review IDs")
        for key, item in sheet.items():
            ratings = item["ratings"]
            if (item["task"] != expected[key]["task"] or item["answer"] != expected[key]["answer"]
                    or ratings.keys() != expected[key]["ratings"].keys()
                    or any(type(v) is not int or v not in (0, 1, 2) for v in ratings.values())):
                raise ValueError(f"changed task, answer or invalid ratings for {key}")

    reports = {}
    for run in runs:
        groups = defaultdict(list)
        for row in run["rows"]:
            result = {"round": row["round"]}
            if row["quality"]["count"]:
                a, b = (s[token(run, row)]["ratings"] for s in sheets)
                result["reviewed"] = {k: (a[k] + b[k]) / 2 for k in a}
                result["agreement"] = {k: int(a[k] == b[k]) for k in a}
                result["all_attempts"] = result["reviewed"]
            else:
                result["all_attempts"] = dict.fromkeys(DIMENSIONS[row["suite"]], 0)
            for lang in ("all", row["lang"]):
                groups[row["track"] + "/" + lang].append(result)
        reports[run["model"]] = {
            k: {field: aggregate(rows, field) for field in ("reviewed", "agreement", "all_attempts")}
            for k, rows in groups.items()
        }
    return reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path, nargs="+")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--prepare", nargs=2, type=Path)
    group.add_argument("--score", nargs=2, type=Path)
    args = parser.parse_args()
    runs = [json.loads(p.read_bytes()) for p in args.runs]
    try:
        if args.prepare:
            items = list(packet(runs).items())
            for path in args.prepare:
                random.SystemRandom().shuffle(items)
                with new_file(path) as f:
                    json.dump(dict(items), f, indent=2, ensure_ascii=False)
        else:
            if args.score[0].samefile(args.score[1]):
                parser.error("choose two independent sheets")
            sheets = [json.loads(p.read_bytes()) for p in args.score]
            print(json.dumps(evaluate(runs, sheets), indent=2))
    except (KeyError, TypeError, ValueError, AttributeError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
