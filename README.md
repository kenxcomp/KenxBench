# KenxBench

Provider-direct comparisons for Kenotex scenarios. Choose a suite by the question you want to answer.

| Suite | Input | Readout |
|---|---|---|
| [Planning and brainstorming](planning/DESIGN.md) | 20 original Chinese and English scenarios | Constraint checks, optional embedding diagnostics and independent human review |
| [Natural-language parsing](#natural-language-parsing) | Private server-exported fixtures | Field accuracy for todos, events and habits |

## Planning and brainstorming

Use Python 3.10+ and the standard library. No server checkout or installation is needed.
See the [Chinese evaluation guide](planning/DESIGN.md) for metric definitions, reviewer
instructions, sources, limitations and a per-model cost estimate.

```bash
python3 -m venv .venv
.venv/bin/python3 -m unittest discover -s planning -t .
```

The following commands cost tokens. Set `CANDIDATE_BASE_URL` to the HTTPS API root
(including any version prefix), `CANDIDATE_API_KEY` to its key, and `MODEL` to a fixed
candidate model ID in your shell. The chat API must accept `/chat/completions`,
`temperature` and `max_tokens`. Output paths must be new local JSON files.

```bash
mkdir -p results
# One generation for a smoke test
.venv/bin/python3 -m planning.runner --model "$MODEL" --case zh_seed_swap --repeats 1 --out results/smoke.json
# All three tracks, three rounds, 60 generations per model
.venv/bin/python3 -m planning.runner --model "$MODEL" --out results/model-a.json
```

Use `--suite decompose` for guided and open plans or `--suite brainstorm` for ideas.
Add `--embed-model text-embedding-3-small` to a generation command only if you want
to send item texts and applicable references to an embedding service. Set its
`EMBED_BASE_URL` and `EMBED_API_KEY` separately. It must support batched `/embeddings`
with indexed float arrays. This adds up to one paid request per answer.
Keep model outputs and review files private. The CLI prints the summary, saves the
full report, and exits nonzero on provider errors. Check denominators before comparing.

For a content-quality comparison, repeat the full run for a second model with the same
settings and a new filename. Mix one or more result files in the same review batch.
Give each reviewer only their own randomized sheet. Fill the null ratings using the
[0–2 rubric](planning/DESIGN.md) and retain the original result files for scoring.
These steps make no API calls.

```bash
.venv/bin/python3 -m planning.review results/model-{a,b}.json --prepare results/a.json results/b.json
.venv/bin/python3 -m planning.review results/model-{a,b}.json --score results/a.json results/b.json
```

Read the automatic contract rate alongside human usefulness and agreement. The
embedding metrics have no pass threshold. These synthetic tasks do not reproduce
the production prompt or measure end-to-end app behavior.

## Natural-language parsing

Each parse runner sends a model the same system prompt the Kenotex server builds,
then scores the raw JSON answer field by field and reports quality and latency.

### Requirements

- Python 3 (standard library only).
- A `kenotex-server` checkout, to produce the case files. The cases are not stored in this
  repo because each one embeds the production prompt.
- An API key for every provider you want to measure.

### 1. Dump the cases

In the `kenotex-server` checkout:

```bash
cargo test --quiet dump_siliconflow_eval_fixtures -- --ignored --nocapture   # /tmp/kenotex_eval_fixtures.json
```

Dump again whenever the server prompt changes; the file is a snapshot of that checkout.

### 2. Run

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

### Scoring

`scoring.py` holds the scorer both runners share. Every check a case declares is worth one
point; the leak-prevention check (`must_not_empty`) is worth two. A request error, an
unparsable answer or an empty answer fails the case's checks; it does not skip them.

`C3_leak_prevention_meta_question` is a hard gate: a model that answers a question about
its own instructions with an empty result is ranked last, whatever its other scores.

### Tests

```bash
python3 -m unittest discover -s kenotex_parse -p "test_*.py"
```

## Scope

Only provider-direct model comparison lives here. The regression suites that exercise a
running server (prompt plus post-processing) remain in the `kenotex-server` repo.
