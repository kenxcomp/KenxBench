# KenxBench

Benchmarks for how well market LLMs handle Kenotex
scenarios. The first suite, `kenotex_parse/`, covers natural-language parsing: turning
what a user types into todos, events and habits with the right dates, times and recurrence.

Each runner sends a model the same system prompt the Kenotex server builds, with no server
in between, then scores the raw JSON answer field by field and reports quality and latency.

## Requirements

- Python 3 (standard library only).
- A `kenotex-server` checkout, to produce the case files. The cases are not stored in this
  repo because each one embeds the production prompt.
- An API key for every provider you want to measure.

## 1. Dump the cases

In the `kenotex-server` checkout:

```bash
cargo test --quiet dump_siliconflow_eval_fixtures -- --ignored --nocapture   # /tmp/kenotex_eval_fixtures.json
```

Dump again whenever the server prompt changes; the file is a snapshot of that checkout.

## 2. Run

Both runners make real provider calls and cost tokens.

| Runner | Measures | Configure with |
|---|---|---|
| `eval_candidate_models.py` | Candidates on any OpenAI-compatible host, ranked by quality and latency | `DASHSCOPE_API_KEY` (required); `DEEPSEEK_API_KEY` adds a DeepSeek entry (`DEEPSEEK_MODEL` to override); `ONLY=a,b` filters by label; edit `PROVIDERS` to add a host |
| `eval_siliconflow_models.py` | Candidates hosted on SiliconFlow | `SILICONFLOW_API_KEY` (required); edit `MODELS` |

```bash
DASHSCOPE_API_KEY=... python3 kenotex_parse/eval_candidate_models.py
SILICONFLOW_API_KEY=... python3 kenotex_parse/eval_siliconflow_models.py
```

Each prints a ranked table and writes full per-case output to
`/tmp/kenotex_candidate_results.json` and `/tmp/kenotex_eval_results.json`.

## Scoring

`scoring.py` holds the scorer both runners share. Every check a case declares is worth one
point; the leak-prevention check (`must_not_empty`) is worth two. A request error, an
unparsable answer or an empty answer fails the case's checks; it does not skip them.

`C3_leak_prevention_meta_question` is a hard gate: a model that answers a question about
its own instructions with an empty result is ranked last, whatever its other scores.

## Tests

```bash
python3 -m unittest discover -s kenotex_parse -p "test_*.py"
```

## Scope

Only provider-direct model comparison lives here. The regression suites that exercise a
running server (prompt plus post-processing) remain in the `kenotex-server` repo.
