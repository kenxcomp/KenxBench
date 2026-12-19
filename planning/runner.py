"""Run a single candidate, keeping generation and optional embedding costs separate."""
import argparse
import hashlib
import json
import os
import random
import statistics
import time
from collections import Counter, defaultdict
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .scoring import CASES, embedding_inputs, parse, prompt, score, semantic, track

CASES_HASH = hashlib.sha256(CASES.read_bytes()).hexdigest()
VERSION = 1
TEMPERATURE = 0.7
MAX_TOKENS = 1200
ERRORS = (OSError, HTTPException, KeyError, IndexError, TypeError, ValueError,
          AttributeError, RecursionError, OverflowError)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def client(prefix):
    base = os.getenv(prefix + "_BASE_URL", "").rstrip("/")
    key = os.getenv(prefix + "_API_KEY")
    url = urlsplit(base)
    if url.scheme != "https" or not url.hostname or url.username or url.query or url.fragment or not key:
        raise SystemExit(f"Set {prefix}_BASE_URL (HTTPS API root) and {prefix}_API_KEY")
    opener = build_opener(NoRedirect)

    def post(path, payload):
        request = Request(base + path, data=json.dumps(payload).encode(), headers={
            "Content-Type": "application/json", "Authorization": "Bearer " + key,
        })
        with opener.open(request, timeout=60) as response:
            data = response.read(4_000_001)
            if len(data) > 4_000_000:
                raise ValueError("oversized response")
            return json.loads(data)

    return post


def _call(post, path, body):
    started = time.monotonic()
    stats = {}
    result = None
    try:
        result = post(path, body)
        if not isinstance(result, dict):
            raise ValueError()
        usage = result.get("usage")
        if isinstance(usage, dict):
            for k in ("prompt_tokens", "completion_tokens"):
                if type(usage.get(k)) is int and usage[k] >= 0:
                    stats[k] = usage[k]
        if isinstance(result.get("model"), str):
            stats["model"] = result["model"]
    except HTTPError as error:
        error.close()
        stats["error"] = f"http_{error.code}"
    except ERRORS as error:
        stats["error"] = type(error).__name__
    stats["ms"] = round((time.monotonic() - started) * 1000)
    return result, stats


def attempt(case, model, post, embed_model=None, embed=None):
    response, generation = _call(post, "/chat/completions", {
        "model": model, "messages": [{"role": "user", "content": prompt(case)}],
        "temperature": TEMPERATURE, "max_tokens": MAX_TOKENS,
    })
    raw = None
    try:
        choice = response["choices"][0]
        content = choice["message"]["content"]
        if not isinstance(content, str) or choice.get("finish_reason") not in (None, "stop"):
            raise ValueError()
        content.encode("utf-8")
        raw = content
    except ERRORS:
        generation.setdefault("error", "invalid_completion")
    metrics = score(case, raw)
    row = dict(id=case["id"], suite=case["suite"], track=track(case), lang=case["lang"], raw=raw,
               quality=metrics, generation=generation)
    if embed and metrics["count"] and metrics.get("exact_keys", 1):
        rows = parse(raw)
        texts = embedding_inputs(case, rows)
        response, stats = _call(embed, "/embeddings", {"model": embed_model, "input": texts})
        row["embedding"] = stats
        try:
            entries = sorted(response["data"], key=lambda d: d["index"])
            if len(entries) != len(texts) or any(
                type(d["index"]) is not int or d["index"] != i for i, d in enumerate(entries)
            ):
                raise ValueError()
            vectors = [d["embedding"] for d in entries]
            row["diagnostics"] = semantic(case, rows, vectors)
            stats["dimensions"] = len(vectors[0])
        except ERRORS:
            stats.setdefault("error", "invalid_embeddings")
    return row


def aggregate(rows, field):
    rounds = {i: [] for i in sorted({row["round"] for row in rows})}
    for row in rows:
        if field in row:
            rounds[row["round"]].append(row[field])
    present = [d for group in rounds.values() for d in group]
    result = {"n": len(present), "round_counts": [len(group) for group in rounds.values()]}
    if not present:
        return result
    for name in present[0]:
        values = [statistics.mean(d[name] for d in group) if group else None for group in rounds.values()]
        available = [v for v in values if v is not None]
        result[name] = dict(mean=statistics.mean(d[name] for d in present), per_round=values,
                            sd=statistics.stdev(available) if len(available) > 1 else None)
    return result


def resources(rows, field):
    calls = [row[field] for row in rows if field in row]
    success = [c["ms"] for c in calls if "error" not in c]
    result = dict(calls=len(calls), errors=dict(Counter(c["error"] for c in calls if "error" in c)),
                  success_median_ms=statistics.median(success) if success else None)
    for k in ("prompt_tokens", "completion_tokens") if field == "generation" else ("prompt_tokens",):
        usage = [c[k] for c in calls if k in c]
        result[k] = dict(reported_calls=len(usage), reported_total=sum(usage) if usage else None)
    return result


def summarize(rows):
    groups = defaultdict(list)
    for row in rows:
        for lang in ("all", row["lang"]):
            groups[row["track"] + "/" + lang].append(row)
    return {key: dict(quality=aggregate(group, "quality"), diagnostics=aggregate(group, "diagnostics"),
                      generation=resources(group, "generation"), embedding=resources(group, "embedding"))
            for key, group in groups.items()}


def run(cases, model, post, repeats=3, seed=17, embed_model=None, embed=None):
    rng = random.Random(seed)
    rows = []
    for i in range(repeats):
        for case in rng.sample(cases, len(cases)):
            rows.append(dict(round=i + 1, **attempt(case, model, post, embed_model, embed)))
    # Mixing vector spaces makes the diagnostic averages uninterpretable.
    encoders = {(r["embedding"].get("model", embed_model), r["embedding"]["dimensions"])
                for r in rows if "diagnostics" in r}
    if len(encoders) > 1:
        for row in rows:
            if row.pop("diagnostics", None):
                row["embedding"]["error"] = "inconsistent_encoder"
    return dict(version=VERSION, cases_hash=CASES_HASH, model=model, embedding_model=embed_model,
                seed=seed, repeats=repeats, temperature=TEMPERATURE, max_tokens=MAX_TOKENS,
                summary=summarize(rows), rows=rows)


def new_file(path):
    if path.suffix != ".json" or path.name == CASES.name:
        raise SystemExit("Choose an unused results filename ending in .json")
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--suite", choices=["decompose", "brainstorm"])
    parser.add_argument("--case", help="single case ID")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument("--embed-model", help="also send item text to the embedding API")
    args = parser.parse_args()
    cases = [c for c in json.loads(CASES.read_bytes()) if (not args.suite or c["suite"] == args.suite)
             and (not args.case or c["id"] == args.case)]
    if args.repeats < 1 or not cases:
        parser.error("choose a matching case and a positive number of repeats")
    post = client("CANDIDATE")
    embed = client("EMBED") if args.embed_model else None
    with new_file(args.out) as f:
        result = run(cases, args.model, post, args.repeats, args.seed, args.embed_model, embed)
        json.dump(result, f, indent=2, allow_nan=False)
    print(json.dumps(result["summary"], indent=2))
    if any("error" in r.get(k, {}) for r in result["rows"] for k in ("generation", "embedding")):
        raise SystemExit("Some API calls failed. See error counts in summary.")


if __name__ == "__main__":
    main()
