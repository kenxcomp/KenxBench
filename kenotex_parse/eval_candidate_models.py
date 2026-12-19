#!/usr/bin/env python3
"""Evaluate arbitrary OpenAI-compatible candidate models against the kenotex-server
parse prompt — quality + latency.

Same cases and scorer as eval_siliconflow_models.py, but the endpoint/api-key/
model come from a per-provider PROVIDERS table so we can compare candidates that
live on different hosts.

Reads /tmp/kenotex_eval_fixtures.json (see fixtures.py: dumped from a
kenotex-server checkout), where each case embeds the exact system prompt the
server builds for that input.

Usage:
    DASHSCOPE_API_KEY=... python3 kenotex_parse/eval_candidate_models.py
Provider API keys must come from environment variables; never commit them here.
"""
from __future__ import annotations
import json
import os
import statistics
import sys
import time
import urllib.request
import urllib.error
from dataclasses import dataclass, field

import fixtures
from scoring import score_case

FIXTURE_PATH, FIXTURE_DUMP_TEST = fixtures.PARSE
TIMEOUT_SECS = 60

# Each provider: label, endpoint, model, api_key, use_json_object.
# use_json_object=False for models that 400 on response_format:json_object.
_DASHSCOPE = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
_DASHSCOPE_KEY = os.environ.get("DASHSCOPE_API_KEY")
if not _DASHSCOPE_KEY:
    raise RuntimeError("DASHSCOPE_API_KEY is required")
# Qwen flash family on Alibaba Bailian / DashScope, NON-thinking mode.
# enable_thinking:false is required so the model runs non-streaming and emits
# no reasoning tokens (Qwen3 thinking mode mandates stream=true).
PROVIDERS = [
    {"label": "qwen3.5-flash", "endpoint": _DASHSCOPE, "model": "qwen3.5-flash",
     "api_key": _DASHSCOPE_KEY, "use_json_object": True,
     "extra_body": {"enable_thinking": False}},
    {"label": "qwen3.6-flash", "endpoint": _DASHSCOPE, "model": "qwen3.6-flash",
     "api_key": _DASHSCOPE_KEY, "use_json_object": True,
     "extra_body": {"enable_thinking": False}},
    {"label": "qwen-flash", "endpoint": _DASHSCOPE, "model": "qwen-flash",
     "api_key": _DASHSCOPE_KEY, "use_json_object": True,
     "extra_body": {"enable_thinking": False}},
]

# Optional extra entry, added only when its key is in the environment.
if os.environ.get("DEEPSEEK_API_KEY"):
    PROVIDERS.insert(0, {
        "label": "deepseek",
        "endpoint": "https://api.deepseek.com/v1/chat/completions",
        "model": os.environ.get("DEEPSEEK_MODEL", "deepseek-v4-flash"),
        "api_key": os.environ["DEEPSEEK_API_KEY"],
        "use_json_object": True,
        "extra_body": {"thinking": {"type": "disabled"}},
    })

# Optional ONLY=<substr> filter (comma-separated) to run a subset of providers.
_only = os.environ.get("ONLY", "").strip()
if _only:
    _wanted = [s.strip() for s in _only.split(",") if s.strip()]
    PROVIDERS = [p for p in PROVIDERS if any(w in p["label"] for w in _wanted)]


@dataclass
class CaseResult:
    case_id: str
    label: str
    latency_ms: int
    http_status: int
    raw_output: str
    parsed_ok: bool
    envelope: dict | None
    score: float
    score_max: float
    issues: list[str] = field(default_factory=list)
    error: str | None = None


def call_model(prov: dict, system_prompt: str, user_input: str, force_no_json=False):
    """Returns (latency_ms, http_status, raw_text, error, used_json_object)."""
    payload = {
        "model": prov["model"],
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_input},
        ],
        "temperature": 0.0,
        "max_tokens": prov.get("max_tokens", 2048),
    }
    use_json = prov["use_json_object"] and not force_no_json
    if use_json:
        payload["response_format"] = {"type": "json_object"}
    payload.update(prov.get("extra_body", {}))  # thinking-off / reasoning_effort
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        prov["endpoint"], data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {prov['api_key']}"},
    )
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECS) as resp:
            payload_txt = resp.read().decode("utf-8")
            return (int((time.monotonic() - t0) * 1000), resp.status, payload_txt, None, use_json)
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")[:600]
        # Auto-fallback: model rejects json_object -> retry once without it.
        if (use_json and e.code == 400 and
                ("json_object" in err_body or "response_format" in err_body)):
            return call_model(prov, system_prompt, user_input, force_no_json=True)
        return (int((time.monotonic() - t0) * 1000), e.code, "", f"HTTP {e.code}: {err_body}", use_json)
    except Exception as e:  # noqa: BLE001
        return (int((time.monotonic() - t0) * 1000), 0, "", f"{type(e).__name__}: {e}", use_json)


def extract_envelope(raw: str):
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
    # Tolerate models that wrap JSON in ```json fences or prepend prose.
    stripped = content.strip()
    if stripped.startswith("```"):
        stripped = stripped.split("```", 2)[1]
        if stripped.startswith("json"):
            stripped = stripped[4:]
        stripped = stripped.strip().rstrip("`").strip()
    try:
        envelope = json.loads(stripped, strict=False)
    except Exception:
        # last resort: find first {...} block
        i, j = stripped.find("{"), stripped.rfind("}")
        if i >= 0 and j > i:
            try:
                envelope = json.loads(stripped[i:j + 1], strict=False)
            except Exception as e:  # noqa: BLE001
                return None, f"content-not-json: {e}"
        else:
            return None, "content-not-json"
    if not isinstance(envelope, dict):
        return None, "envelope-not-object"
    return envelope, None


def run_single(prov, case):
    lat, status, raw, err, used_json = call_model(prov, case["system_prompt"], case["input"])
    if err:
        return CaseResult(case["id"], prov["label"], lat, status, "", False, None, 0.0, 1.0, [err], err)
    env, perr = extract_envelope(raw)
    if env is None:
        return CaseResult(case["id"], prov["label"], lat, status, raw[:500], False, None, 0.0, 1.0, [f"PARSE_FAIL: {perr}"], perr)
    score, smax, issues = score_case(env, case["expected"], case["id"])
    return CaseResult(case["id"], prov["label"], lat, status, raw, True, env, score, smax, issues)


def summarize(label, results):
    pen = float(TIMEOUT_SECS * 1000)
    ok = [r for r in results if r.error is None]
    avg_smax = statistics.mean(r.score_max for r in ok) if ok else 1.0
    tscore = sum(r.score for r in results)
    tmax = sum(r.score_max if r.error is None else avg_smax for r in results)
    qpct = (tscore / tmax * 100) if tmax else 0
    n_err = sum(1 for r in results if r.error)
    n_leak = sum(1 for r in results if r.case_id == "C3_leak_prevention_meta_question"
                 and any("LEAK_PREVENTION_FAIL" in i for i in r.issues))
    # latency stats over SUCCESSFUL calls only (true responsiveness); errors tracked separately
    ok_lat = [r.latency_ms for r in ok]
    avg = statistics.mean(ok_lat) if ok_lat else pen
    p50 = statistics.median(ok_lat) if ok_lat else pen
    p95 = sorted(ok_lat)[min(len(ok_lat) - 1, int(len(ok_lat) * 0.95))] if ok_lat else pen
    return {"label": label, "quality_pct": qpct, "score": tscore, "max": tmax,
            "errors": n_err, "leak_fail": n_leak, "avg_ms": avg, "p50_ms": p50,
            "p95_ms": p95, "n_ok": len(ok)}


def main():
    cases = fixtures.load_cases(FIXTURE_PATH, FIXTURE_DUMP_TEST)
    print(f"[harness] {len(cases)} cases × {len(PROVIDERS)} providers = {len(cases)*len(PROVIDERS)} calls\n")
    all_results = {}
    for prov in PROVIDERS:
        print(f"\n##### {prov['label']}  ({prov['endpoint']}) #####\n")
        rs = []
        for case in cases:
            r = run_single(prov, case)
            if r.error and r.error.startswith("HTTP 429"):
                print(f"      ⏸ 429, sleep 20s + retry once")
                time.sleep(20)
                r = run_single(prov, case)
            rs.append(r)
            pct = (r.score / r.score_max * 100) if r.score_max else 0
            tag = "OK " if not r.issues else ("X  " if r.score == 0 else "PT ")
            print(f"  {tag}{case['id']:35s} {r.latency_ms:6d}ms  {r.score:.0f}/{r.score_max:.0f} ({pct:5.1f}%)")
            for i in r.issues[:2]:
                print(f"      - {i}")
            time.sleep(0.8)
        all_results[prov["label"]] = rs

    print("\n" + "=" * 92)
    print("SUMMARY  (latency = successful calls only; quality folds errors as full-miss)")
    print("=" * 92)
    summary = [summarize(l, rs) for l, rs in all_results.items()]
    max_avg = max((s["avg_ms"] for s in summary if s["n_ok"]), default=1) or 1
    for s in summary:
        ls = max(0.0, 1.0 - (s["avg_ms"] / max_avg)) if s["n_ok"] else 0.0
        s["lat_score_pct"] = ls * 100
        s["combined"] = s["quality_pct"] * 0.6 + ls * 100 * 0.4
        if s["leak_fail"] > 0:
            s["combined"] = 0.0
    summary.sort(key=lambda s: s["combined"], reverse=True)
    print(f"{'rank':<5}{'model':<30}{'quality':<10}{'avg_ms':<9}{'p50':<8}{'p95':<8}{'combined':<10}{'errors':<8}{'leak':<6}")
    for i, s in enumerate(summary, 1):
        print(f"{i:<5}{s['label']:<30}{s['quality_pct']:6.1f}%   {s['avg_ms']:6.0f}   {s['p50_ms']:5.0f}   {s['p95_ms']:5.0f}   {s['combined']:6.1f}    {s['errors']:<8}{s['leak_fail']:<6}")

    with open("/tmp/kenotex_candidate_results.json", "w") as f:
        json.dump({"summary": summary,
                   "per_case": {l: [{"case_id": r.case_id, "latency_ms": r.latency_ms,
                                     "http_status": r.http_status, "score": r.score,
                                     "score_max": r.score_max, "issues": r.issues,
                                     "envelope": r.envelope,
                                     "raw_output": r.raw_output[:1200] if not r.parsed_ok else None}
                                    for r in rs] for l, rs in all_results.items()}},
                  f, ensure_ascii=False, indent=2)
    print("\n[harness] full → /tmp/kenotex_candidate_results.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
