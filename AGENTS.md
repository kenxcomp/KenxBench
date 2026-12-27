# KenxBench

Benchmarks that measure how well market LLMs handle Kenx product scenarios.
This repo is **public**; the server repos (`kenotex-server` and `kenox-server` / `kenledger-server`,
where production prompts and servers live) are private.

## Layout

```
kenotex_parse/   # Kenotex natural-language parse: provider-direct model comparison
  fixtures.py                 # loads the case files dumped by kenotex-server
  scoring.py                  # the one field-level scorer (score_case)
  eval_candidate_models.py    # candidates on any OpenAI-compatible host
  eval_siliconflow_models.py  # candidates on SiliconFlow
  test_*.py                   # unittest, stdlib only
kenledger_parse/ # KenLedger field scorer, wire schema check + fixture loader
benchmarks/      # unified parse benchmark over both products; rules in DESIGN.md
  models.json                 # models, endpoints, prices (each with source and date)
  runner.py publish.py sanitize.py   # run -> local results/ -> validated public board
published/       # generated leaderboard + SCHEMA.md (contract for kenotex-web)
docs/plans/      # approved plans, kept as written
planning/        # synthetic guided/open decomposition and brainstorming
  cases.json                  # reviewed bilingual synthetic data only
  scoring.py                  # prompts, deterministic checks, cosine diagnostics
  runner.py                   # provider calls and per-track reports
  review.py                   # offline, blinded human scoring
  DESIGN.md                   # methods, evidence, limitations and rubric
```

The parse suite moved here from the `kenotex-server` repo on 2026-12-19; older notes that cite
`scripts/eval_candidate_models.py` etc. mean these files.

The history was rebuilt with SHA-1 object IDs on 2026-12-19, for tools that only read SHA-1
repositories. Commit IDs and pull request numbers recorded before the rebuild do not resolve
here. Keep the repository SHA-1: never run `git init --object-format=sha256` for it.

## Commands

```bash
python3 -m unittest discover -s kenotex_parse -p "test_*.py"   # no network, no keys
python3 -m unittest discover -s planning -t .                # no network, no keys
python3 -m unittest discover -s kenledger_parse -p "test_*.py" # no network, no keys
python3 -m unittest discover -s benchmarks -p "test_*.py"      # no network, no keys
python3 -m benchmarks.publish --check                          # validate the committed board
python3 kenotex_parse/eval_candidate_models.py                 # real calls, costs tokens
python3 -m benchmarks.runner --dry-run                         # drop --dry-run: real calls, costs tokens
```

Python standard library only. Use Python 3.10+ in a repo-local .venv for planning.
See [README](README.md) for fixture handling and per-runner environment variables.

## Boundaries

- **Cross-repo LLM evaluation boundary.** KenxBench is the sole home for cross-product LLM
  capability evaluation, deterministic scoring, wire-schema purity checks, multi-model benchmarking,
  and sanitized leaderboard publication across server repos (`kenotex-server`, `kenox-server`).
  Private server repos own only production engineering constraints (concise, generalizable system
  prompts, strict JSON Schema / `deny_unknown_fields` decoding, minimal representative few-shots)
  plus thin local fixture export to `/tmp/*_eval_fixtures.json`. Never commit private prompts, server
  code, or non-public test cases here, and never push patch-style prompt overfitting back onto
  server repos.
- **Public repo.** Never commit provider keys, `.env` files, fixture JSON (it embeds the
  private production prompts), result JSON, host names/IPs, server paths, real user input,
  or code and wording copied from `kenotex-server` or `kenox-server`. Never commit non-public or
  real-user evaluation test cases exported locally (`/tmp/kenotex_eval_fixtures.json`,
  `/tmp/kenledger_eval_fixtures.json`). `.gitignore` blocks `*.json` and `*.jsonl` by default, and
  publishing a reviewed, synthetic data file takes an explicit `!path` exception.
- **What belongs here:** provider-direct runs and offline scoring of raw answers.
  **What does not:** anything that needs a running kenotex-server or its credentials and data; those private server E2E eval suites live in the separate private eval repo (`kenotex-eval`, local/Beta only — never run evals inside `kenotex-server` or against production).
- **Parse only.** Private prompts and cases live in their respective server repos. Cases come from
  ignored cargo tests: `dump_siliconflow_eval_fixtures` in `kenotex-server` and
  `dump_kenledger_eval_fixtures` in `kenox-server`; add or change a case there, not here. KenxBench
  holds only abstract contract specs, deterministic scorers/validators, harness code, and sanitized
  leaderboard outputs. A new expectation key is added once, in that suite's `scoring.py`, with a test.
- **Unified parse benchmark only.** `published/leaderboard.*` is written by `benchmarks.publish`,
  never by hand, and its validator has no bypass. Keys live only in `secrets/api_keys.env`. Take
  model IDs and prices from provider docs, with URL and date; use null if unconfirmed. Candidate
  models must be fast/lightweight tiers with uncached input list price under CNY 6 / 1M tokens
  (exclude flagship, Pro, and high-multiplier Highspeed/UltraSpeed/FlashX tiers). A field
  change updates `published/SCHEMA.md`; a request, scoring or metric change bumps `HARNESS_VERSION`.
  No module here may share a name with the standard library.
- **Planning only.** Keep tasks synthetic and independent of private prompts. Of its data, only
  `planning/cases.json` is allowlisted. Never publish raw runs or review sheets.
  Keep guided, open and brainstorming results separate. Update tests and the design
  guide when changing metrics. Bump the runner version if prompts or scoring change.
  Never turn embedding diagnostics into pass criteria without held-out calibration.
- A runner that has to reproduce server post-processing to score an answer does not
  belong here; it stays in the private repo next to the logic it mirrors.
- Do not tune a runner or a case to make one model look better; a failing case is a
  finding to report.
- Commit with a GitHub noreply identity (set in this repo's local git config), and push
  one named branch at a time; never `git push --mirror` or `--all`.
