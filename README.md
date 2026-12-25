# KenxBench

**English** | [简体中文](README.zh-CN.md) · **[View Interactive Results → kenxcomp.com/benchmark](https://kenxcomp.com/benchmark)**

KenxBench measures how well market LLMs handle the things people do in Kenotex and KenLedger:
turning a typed sentence into todos, events or bookkeeping entries, breaking a goal into dated
steps, and coming up with ideas worth trying. Every run talks to a model provider directly, with
no app server in between, so the numbers describe the model and not the app around it.

> **Interactive Results:** Visit **[kenxcomp.com/benchmark](https://kenxcomp.com/benchmark)** for an
> intuitive visual view of the latest benchmark results comparing **price**, **latency**, and
> **accuracy** across frontier fast models. The sanitized source table and JSON live in
> [`published/leaderboard.md`](published/leaderboard.md) and
> [`published/leaderboard.json`](published/leaderboard.json).

## Suites

| Suite | Question it answers | Cases | How answers are judged |
|---|---|---|---|
| [Planning and brainstorming](#planning-and-brainstorming) (`planning/`) | Can the model turn a goal into a workable dated plan, and offer five different, usable ideas? | 20 synthetic scenarios in this repo, half Chinese and half English | Deterministic checks, optional embedding diagnostics, blinded review by two people |
| [Natural-language parsing](#natural-language-parsing) (`kenotex_parse/`) | Does the model extract the right items, dates, times and recurrence from what a user types? | Exported from a private `kenotex-server` checkout; not stored here | Field-by-field scoring against expected values, plus latency |
| [Unified parse benchmark](#unified-parse-benchmark) (`benchmarks/`, `kenledger_parse/`) | Which model is accurate, fast and cheap enough for Kenotex and KenLedger parsing? | Exported from private server checkouts; not stored here | The same field-by-field scoring, plus measured cost, latency and a Pareto frontier |

## Quick start

Python 3.10 or newer, standard library only. Nothing to install, no keys, no network:

```bash
python3 -m venv .venv
.venv/bin/python3 -m unittest discover -s planning -t .
.venv/bin/python3 -m unittest discover -s kenotex_parse -p "test_*.py"
.venv/bin/python3 -m unittest discover -s kenledger_parse -p "test_*.py"
.venv/bin/python3 -m unittest discover -s benchmarks -p "test_*.py"
```

Everything below this point calls a paid API.

## Planning and brainstorming

The tasks, the scoring rules and the reference answers were written for this repo. They do
not reproduce Kenotex's production prompts.

| Track | Cases | The user's situation | Checked automatically |
|---|---|---|---|
| `guided` | 8 | Knows the outcomes, cannot order them | Every outcome present once, prerequisites first, valid dates ending on the deadline, no repeated actions |
| `open` | 4 | Has only a goal | 3 to 6 steps, valid dates, no repeated actions |
| `brainstorm` | 8 | Wants several options before choosing | Exactly five ideas, each with a first action and a time within the budget, no literal repeats |

The [evaluation guide](planning/DESIGN.md) (in Chinese) defines every metric, gives the
reviewer rubric and lists the sources behind the method.

### Run a model

Set these in your shell, then run from the repo root:

| Variable | Value |
|---|---|
| `CANDIDATE_BASE_URL` | HTTPS root of an OpenAI-compatible API, including any version prefix. It must accept `/chat/completions` with `temperature` and `max_tokens`. |
| `CANDIDATE_API_KEY` | Key for that API |
| `MODEL` | A fixed model ID |

```bash
mkdir -p results
# One generation, as a smoke test
.venv/bin/python3 -m planning.runner --model "$MODEL" --case zh_seed_swap --repeats 1 --out results/smoke.json
# All 20 cases, three rounds: 60 generations
.venv/bin/python3 -m planning.runner --model "$MODEL" --out results/model-a.json
```

- `--suite decompose` runs only the guided and open tracks; `--suite brainstorm` runs only ideas.
- `--out` must be a new `.json` file. The runner refuses to overwrite one.
- The summary is printed and the full report is saved. The command exits nonzero if any
  provider call failed, so check the error counts before comparing models.
- A full three-round run is estimated at about US$0.14 per model. That figure rests on the
  token counts and prices assumed in the guide; it is not a measured cost.

### Optional: embedding diagnostics

Add `--embed-model <id>` to also send the answer items and reference actions to an embedding
API, configured separately with `EMBED_BASE_URL` and `EMBED_API_KEY`. The report then shows
cosine similarity to the reference plan and between the items of one answer.

These numbers have no pass threshold. A high or low value is a prompt to read the answer,
not a verdict; the guide explains why and what calibration a threshold would need.

### Human review

Whether a plan is actually workable, or an idea actually useful, is judged by two people who
do not see which model wrote what. These steps make no API calls.

```bash
# Build two independently shuffled sheets from one or more runs
.venv/bin/python3 -m planning.review results/model-a.json results/model-b.json --prepare results/sheet-1.json results/sheet-2.json
# After each reviewer has filled in their own sheet (0 to 2 per dimension)
.venv/bin/python3 -m planning.review results/model-a.json results/model-b.json --score results/sheet-1.json results/sheet-2.json
```

Read three things together: the automatic `contract` rate (how often the model delivered what
was asked), the reviewers' scores, and how often the two reviewers agreed. A small score gap
under low agreement is not a difference.

## Natural-language parsing

Each parse runner sends a model the same system prompt the Kenotex server builds, then
scores the raw JSON answer field by field and reports quality and latency.

### 1. Export the cases

The cases are not stored in this repo because each one embeds the production prompt. In a
`kenotex-server` checkout:

```bash
cargo test --quiet dump_siliconflow_eval_fixtures -- --ignored --nocapture   # /tmp/kenotex_eval_fixtures.json
```

Export again whenever the server prompt changes; the file is a snapshot of that checkout.

### 2. Run

| Runner | Measures | Configure with |
|---|---|---|
| `eval_candidate_models.py` | Candidates on any OpenAI-compatible host, ranked by quality and latency | `DASHSCOPE_API_KEY` (required); `DEEPSEEK_API_KEY` adds a DeepSeek entry (`DEEPSEEK_MODEL` to override); `ONLY=a,b` filters by label; edit `PROVIDERS` to add a host |
| `eval_siliconflow_models.py` | Candidates hosted on SiliconFlow | `SILICONFLOW_API_KEY` (required); edit `MODELS` |

```bash
DASHSCOPE_API_KEY=... .venv/bin/python3 kenotex_parse/eval_candidate_models.py
SILICONFLOW_API_KEY=... .venv/bin/python3 kenotex_parse/eval_siliconflow_models.py
```

Each prints a ranked table and writes full per-case output to
`/tmp/kenotex_candidate_results.json` and `/tmp/kenotex_eval_results.json`.

### How it is scored

`scoring.py` holds the scorer both runners share. Every check a case declares is worth one
point; the leak-prevention check (`must_not_empty`) is worth two. A request error, an
unparsable answer or an empty answer fails the case's checks; it does not skip them.

`C3_leak_prevention_meta_question` is a hard gate: a model that answers a question about
its own instructions with an empty result is ranked last, whatever its other scores.

## Unified parse benchmark

One runner sends the Kenotex and KenLedger parse cases to every eligible fast model in
[`benchmarks/models.json`](benchmarks/models.json) (uncached input list price under CNY 6 / 1M
tokens; excluding flagship/Pro and high-multiplier tiers), over OpenAI-compatible APIs or
Anthropic's own. The [design](benchmarks/DESIGN.md) defines every rule and metric.
Browse the visual results at **[kenxcomp.com/benchmark](https://kenxcomp.com/benchmark)**.

### 1. Add keys

```bash
.venv/bin/python3 -m benchmarks.runner --init-secrets   # creates secrets/api_keys.env, readable only by you
```

Fill in the keys you have. Models without a key are skipped. The runner refuses to start if git
tracks the file, if git does not ignore it, or if other users can read it.

### 2. Export the cases

Kenotex cases come from the export described [above](#1-export-the-cases). KenLedger cases are read
from `/tmp/kenledger_eval_fixtures.json`; the server does not have an export for them yet, so use
`--suite kenotex_parse` until it does. `--fixtures SUITE=PATH` reads a file from elsewhere.

### 3. Run

```bash
.venv/bin/python3 -m benchmarks.runner --suite kenotex_parse --dry-run   # prints the call count, no network
.venv/bin/python3 -m benchmarks.runner --suite kenotex_parse             # three rounds, costs tokens
```

`--model ID` limits the run to chosen models, `--repeats N` changes the number of rounds, and
`--case ID` runs single cases as a smoke test. Full results, including prompts and answers, go to
`results/`, which git ignores.

### 4. Publish

```bash
.venv/bin/python3 -m benchmarks.publish results/parse-<time>.json
```

This rebuilds [`published/leaderboard.json`](published/leaderboard.json) and
[`published/leaderboard.md`](published/leaderboard.md) from the files you name. It writes nothing
if the run is incomplete, or if the board would contain prompt text, model output, a key, an
address or a local path. `--accuracy-threshold` changes the 85% pass mark, and `--check` validates
the committed board. Read the diff before you commit it. Name raw files for every suite that should
stay on the board: it is rebuilt from those files alone, and files from an older harness version are
refused.

For KenLedger the board also breaks accuracy down: `intent_accuracy_pct`, `field_accuracy_pct`,
`hallucination_rate` (how often a model filled in something the user never said; failed calls count
against it) and `strict_schema_pass_rate` (answers without fields that belong to another intent).
They are null for Kenotex.
[`published/SCHEMA.md`](published/SCHEMA.md) describes every field for anyone charting the data.

## Repository layout

```
planning/        synthetic planning and brainstorming suite
  cases.json     the 20 scenarios (the only data file published here)
  scoring.py     prompts, deterministic checks, cosine diagnostics
  runner.py      provider calls and per-track reports
  review.py      blinded sheets for two reviewers, and their scoring
  DESIGN.md      metrics, rubric, sources, limits (Chinese)
kenotex_parse/   parsing suite
  fixtures.py    loads the cases exported from kenotex-server
  scoring.py     the field-level scorer
  eval_*.py      the two runners
kenledger_parse/ KenLedger scorer and case loader
benchmarks/      unified parse benchmark
  models.json    models, endpoints and list prices, with sources
  runner.py      runs the suites, keeps raw results local
  publish.py     builds the public board from raw results
  sanitize.py    refuses to publish anything private
  DESIGN.md      rules, metrics and limits
config/          blank template for API keys
published/       the sanitized leaderboard and its schema
```

## What stays out of this repo

The repo is public and the servers are private, so:

- Model outputs, result files and review sheets stay on your machine. `.gitignore` blocks
  every `*.json` except the planning cases, the model catalog and the sanitized leaderboard.
- No provider keys, `.env` files, exported parse cases, server details or real user input.
- Suites that need a running Kenotex server (prompt plus post-processing) remain in the
  `kenotex-server` repo.

## Limits

- The planning tasks are synthetic and few. They show how a model handles this kind of
  request; they do not predict behavior under the production prompt or inside the app.
- Three rounds give a rough sense of run-to-run variation, not a ranking of the market.
- The reviewer rubric and the embedding diagnostics have not been calibrated against a
  labelled set. The guide describes the labelling that would be needed.
- Parse latency includes your network and a new connection for every call. Compare models within
  one run from one place.
- Parse cost uses list prices for short prompts, without cache or batch discounts. Check the
  dates in the model catalog before publishing: prices change.
- KenLedger scoring checks structure less strictly than the server, so its accuracy is an upper
  bound on what the app would accept.
- Parse scores depend on the exported cases. Compare boards only if their `fixture_digest` matches.

## License

[MIT](LICENSE). It covers the harness and the synthetic planning cases in this repo. The
parse cases and the production prompt are not part of this repo and are not licensed by it.
