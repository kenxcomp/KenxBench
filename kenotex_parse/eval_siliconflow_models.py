#!/usr/bin/env python3
"""Compare candidate SiliconFlow models against the kenotex-server parse prompt.

Reads /tmp/kenotex_eval_fixtures.json (see fixtures.py: dumped from a
kenotex-server checkout), then for each (model, case) pair hits SiliconFlow's
OpenAI-compatible chat/completions endpoint with the SAME system prompt the
server builds, scores the parsed envelope against the expected fields, and emits
a combined-ranked report.

Usage:
    SILICONFLOW_API_KEY=sk-... python3 kenotex_parse/eval_siliconflow_models.py
"""
from __future__ import annotations
import json
import os
import statistics
import sys
import time
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

import fixtures
from scoring import score_case

API_KEY = os.environ.get("SILICONFLOW_API_KEY", "")
if not API_KEY:
    sys.exit("error: set SILICONFLOW_API_KEY env var")

ENDPOINT = "https://api.siliconflow.cn/v1/chat/completions"
FIXTURE_PATH, FIXTURE_DUMP_TEST = fixtures.PARSE
TIMEOUT_SECS = 60

# Candidate slate. Hand-picked from siliconflow's /v1/models catalog (102 models)
# for: modern, ≥30B-class, text-chat-capable, multi-vendor diversity.
MODELS = [
    "Qwen/Qwen3-30B-A3B-Instruct-2507",
    "Qwen/Qwen3-235B-A22B-Instruct-2507",
    "deepseek-ai/DeepSeek-V4-Flash",
    "moonshotai/Kimi-K2-Instruct-0905",
    "inclusionAI/Ling-flash-2.0",
]


@dataclass
class CaseResult:
    case_id: str
    model: str
    latency_ms: int
    http_status: int
    raw_output: str
    parsed_ok: bool
    envelope: dict | None
    score: float
    score_max: float
    issues: list[str] = field(default_factory=list)
    error: str | None = None


def call_model(model: str, system_prompt: str, user_input: str) -> tuple[int, int, str, str | None]:
    """Returns (latency_ms, http_status, raw_text, error)."""
    body = json.dumps(
        {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_input},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.0,  # deterministic for eval
            "max_tokens": 2048,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        ENDPOINT,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {API_KEY}",
        },
    )
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECS) as resp:
            payload = resp.read().decode("utf-8")
            return (int((time.monotonic() - t0) * 1000), resp.status, payload, None)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:500]
        return (int((time.monotonic() - t0) * 1000), e.code, "", f"HTTP {e.code}: {body}")
    except Exception as e:  # noqa: BLE001
        return (int((time.monotonic() - t0) * 1000), 0, "", f"{type(e).__name__}: {e}")


def extract_envelope(raw: str) -> tuple[dict | None, str | None]:
    """SiliconFlow returns {choices:[{message:{content:"..."}}]} where content is JSON string."""
    try:
        outer = json.loads(raw)
    except Exception as e:  # noqa: BLE001
        return None, f"outer-not-json: {e}"
    try:
        content = outer["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as e:
        return None, f"missing-content: {e}"
    if not isinstance(content, str):
        return None, "content-not-string"
    try:
        envelope = json.loads(content, strict=False)
    except Exception as e:  # noqa: BLE001
        return None, f"content-not-json: {e}"
    if not isinstance(envelope, dict):
        return None, "envelope-not-object"
    return envelope, None


def run_single(model: str, case: dict) -> CaseResult:
    latency_ms, status, raw, err = call_model(
        model, case["system_prompt"], case["input"]
    )
    if err:
        return CaseResult(
            case_id=case["id"],
            model=model,
            latency_ms=latency_ms,
            http_status=status,
            raw_output="",
            parsed_ok=False,
            envelope=None,
            score=0.0,
            score_max=1.0,
            issues=[err],
            error=err,
        )

    envelope, parse_err = extract_envelope(raw)
    if envelope is None:
        return CaseResult(
            case_id=case["id"],
            model=model,
            latency_ms=latency_ms,
            http_status=status,
            raw_output=raw[:500],
            parsed_ok=False,
            envelope=None,
            score=0.0,
            score_max=1.0,
            issues=[f"PARSE_FAIL: {parse_err}"],
            error=parse_err,
        )

    score, score_max, issues = score_case(envelope, case["expected"], case["id"])
    return CaseResult(
        case_id=case["id"],
        model=model,
        latency_ms=latency_ms,
        http_status=status,
        raw_output=raw,
        parsed_ok=True,
        envelope=envelope,
        score=score,
        score_max=score_max,
        issues=issues,
    )


def summarize_model_results(
    model: str,
    results: list[CaseResult],
    error_latency_penalty_ms: float | None = None,
) -> dict:
    """Aggregate one model's per-case results into a single ranking row.

    Errored calls (HTTP 429s, parse failures, timeouts) are folded into the
    denominator so a model that fails most of the suite cannot get credit by
    being filtered out of the averages — each error contributes
    `score=0, score_max=avg_of_successful_score_max`, weighing the same as a
    fully-missed case. Latency for errors is recorded as
    `error_latency_penalty_ms` (default = the request timeout) so an all-error
    model cannot masquerade as the fastest in the slate.
    """
    if error_latency_penalty_ms is None:
        error_latency_penalty_ms = float(TIMEOUT_SECS * 1000)

    successful = [r for r in results if r.error is None]
    avg_score_max = (
        statistics.mean(r.score_max for r in successful) if successful else 1.0
    )

    total_score = sum(r.score for r in results)  # errored cases contribute 0
    total_max = sum(
        r.score_max if r.error is None else avg_score_max for r in results
    )
    quality_pct = (total_score / total_max * 100) if total_max else 0
    n_errors = sum(1 for r in results if r.error)
    n_leak_fail = sum(
        1 for r in results
        if r.case_id == "C3_leak_prevention_meta_question"
        and any("LEAK_PREVENTION_FAIL" in i for i in r.issues)
    )

    latencies = [
        r.latency_ms if r.error is None else error_latency_penalty_ms
        for r in results
    ]
    avg_lat = statistics.mean(latencies) if latencies else 0
    p50 = statistics.median(latencies) if latencies else 0
    p95 = sorted(latencies)[int(len(latencies) * 0.95)] if latencies else 0

    return {
        "model": model,
        "quality_pct": quality_pct,
        "score": total_score,
        "max": total_max,
        "errors": n_errors,
        "leak_fail": n_leak_fail,
        "avg_ms": avg_lat,
        "p50_ms": p50,
        "p95_ms": p95,
    }


def main() -> int:
    cases = fixtures.load_cases(FIXTURE_PATH, FIXTURE_DUMP_TEST)
    print(f"[harness] loaded {len(cases)} cases × {len(MODELS)} models = {len(cases) * len(MODELS)} calls")
    print(f"[harness] api={ENDPOINT}\n")

    # Sequential per model with inter-case sleep to avoid TPM limits. Parallel
    # across cases burned through Qwen3-235B's TPM budget on first try (5 of 15
    # cases hit 429). One model at a time, ~3s spacing per case, max 1 retry on
    # 429 with 30s backoff.
    all_results: dict[str, list[CaseResult]] = {m: [] for m in MODELS}

    def call_with_retry(model: str, case: dict) -> CaseResult:
        r = run_single(model, case)
        if r.error and r.error.startswith("HTTP 429"):
            print(f"      ⏸  {model}: hit 429, sleeping 30s and retrying once")
            time.sleep(30)
            r = run_single(model, case)
        return r

    for model in MODELS:
        print(f"\n##### Running {model} on all {len(cases)} cases (sequential) #####\n")
        for case in cases:
            r = call_with_retry(model, case)
            all_results[model].append(r)
            pct = (r.score / r.score_max * 100) if r.score_max else 0
            tag = "OK " if not r.issues else "X  " if r.score == 0 else "PT "
            print(f"  {tag}{case['id']:35s} {r.latency_ms:5d}ms  score={r.score:.0f}/{r.score_max:.0f} ({pct:5.1f}%)")
            if r.issues:
                for issue in r.issues[:3]:
                    print(f"      - {issue}")
            time.sleep(2.0)  # gentle inter-case spacing

    print("\n" + "=" * 80)
    print("SUMMARY (per model)")
    print("=" * 80)
    summary = [
        summarize_model_results(model, results)
        for model, results in all_results.items()
    ]

    # Combined ranking
    # Quality weight 0.6, latency weight 0.4 (faster is better, normalized
    # against the slowest in the slate).
    max_avg = max(s["avg_ms"] for s in summary) or 1
    for s in summary:
        latency_score = max(0.0, 1.0 - (s["avg_ms"] / max_avg))  # 1.0 = fastest, 0.0 = slowest
        s["latency_score_pct"] = latency_score * 100
        s["combined"] = s["quality_pct"] * 0.6 + latency_score * 100 * 0.4
        # Hard veto: if leak_fail > 0, push to bottom
        if s["leak_fail"] > 0:
            s["combined"] = 0.0

    summary.sort(key=lambda s: s["combined"], reverse=True)

    print(
        f"{'rank':<5}{'model':<42}{'quality':<10}{'avg_ms':<10}{'p50':<8}{'p95':<8}"
        f"{'lat_score':<11}{'combined':<10}{'errors':<8}{'leak_fail':<10}"
    )
    for i, s in enumerate(summary, 1):
        print(
            f"{i:<5}{s['model']:<42}"
            f"{s['quality_pct']:6.1f}%   "
            f"{s['avg_ms']:6.0f}    "
            f"{s['p50_ms']:5.0f}   "
            f"{s['p95_ms']:5.0f}   "
            f"{s['latency_score_pct']:6.1f}%    "
            f"{s['combined']:6.1f}    "
            f"{s['errors']:<8}{s['leak_fail']:<10}"
        )

    # Persist full results for the report
    out_path = "/tmp/kenotex_eval_results.json"
    with open(out_path, "w") as f:
        json.dump(
            {
                "summary": summary,
                "per_case": {
                    m: [
                        {
                            "case_id": r.case_id,
                            "latency_ms": r.latency_ms,
                            "http_status": r.http_status,
                            "score": r.score,
                            "score_max": r.score_max,
                            "issues": r.issues,
                            "envelope": r.envelope,
                            "raw_output": r.raw_output[:1000] if not r.parsed_ok else None,
                        }
                        for r in results
                    ]
                    for m, results in all_results.items()
                },
            },
            f,
            ensure_ascii=False,
            indent=2,
        )
    print(f"\n[harness] full results → {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
