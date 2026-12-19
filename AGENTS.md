# KenxBench

Benchmarks that measure how well market LLMs handle Kenx product scenarios.
This repo is **public**; `kenotex-server` (where the prompt and the server live) is private.

## Layout

```
kenotex_parse/   # Kenotex natural-language parse: provider-direct model comparison
  fixtures.py                 # loads the case files dumped by kenotex-server
  scoring.py                  # the one field-level scorer (score_case)
  eval_candidate_models.py    # candidates on any OpenAI-compatible host
  eval_siliconflow_models.py  # candidates on SiliconFlow
  test_*.py                   # unittest, stdlib only
```

Moved here from the `kenotex-server` repo on 2026-12-19; older notes that cite
`scripts/eval_candidate_models.py` etc. mean these files.

## Commands

```bash
python3 -m unittest discover -s kenotex_parse -p "test_*.py"   # no network, no keys
python3 kenotex_parse/eval_candidate_models.py                 # real calls, costs tokens
```

Python 3, standard library only; no venv or install step. See [README](README.md)
for the fixture hand-off and per-runner environment variables.

## Boundaries

- **Public repo.** Never commit provider keys, `.env` files, fixture JSON (it embeds the
  private production prompt), result JSON, host names/IPs, server paths, real user input,
  or code and wording copied from `kenotex-server`. `.gitignore` blocks every `*.json`;
  publishing a reviewed, synthetic data file takes an explicit `!path` exception.
- **What belongs here:** runners that call a model provider directly with the server's
  prompt and score the raw answer. **What does not:** anything that needs a running
  kenotex-server or its credentials and data; those suites are the server's own release
  gates and stay in the private repo.
- **Prompt and cases are owned by kenotex-server.** Cases come from its ignored cargo test
  `dump_siliconflow_eval_fixtures`; add or change a case there, not here. A new
  expectation key is added once, in `scoring.py`, with a test.
- A runner that has to reproduce server post-processing to score an answer does not
  belong here; it stays in the private repo next to the logic it mirrors.
- Do not tune a runner or a case to make one model look better; a failing case is a
  finding to report.
- Commit with a GitHub noreply identity (set in this repo's local git config), and push
  one named branch at a time; never `git push --mirror` or `--all`.
