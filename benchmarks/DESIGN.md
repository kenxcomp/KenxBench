# Unified parse benchmark: locked plan

Status: approved for implementation. Baseline: `c9c4d16`. Tier: tdd.

One harness runs the same market LLMs against two natural-language parsing suites, Kenotex
(todos and events) and KenLedger (bookkeeping), talking to each provider directly. It keeps full
results on the operator's machine and publishes only a sanitized board with three axes: price,
latency and accuracy.

The next three sections are the agreement with the product owner, kept verbatim. Everything
after them is the design that implements it.

## Locked Decisions

1. Real Fixture Mode (Strict Public Repo Boundary): Never commit private production prompts, server code, or real user inputs into KenxBench. Reuse kenotex_parse/fixtures.py and kenotex_parse/scoring.py for Kenotex fixtures exported locally from kenotex-server. Create a new kenledger_parse/ package providing a deterministic field-level scorer (supporting bookkeeping draft fields such as intent, kind, amount, currency, category_index, category_index_null, date, note_contains, installment_periods, must_be_valid_object, etc. — clean spec-driven expectations without copying any private server prompt/code) and a fixture loader/protocol ready for local fixture exports from kenox-server.
2. Dual Output & Fail-Closed Privacy Boundary: Persist complete per-case raw evaluation results strictly to local gitignored results/ (never committed to GitHub). Additionally provide a publisher/exporter that emits a strictly sanitized summary leaderboard (published/leaderboard.json and published/leaderboard.md, plus a committed published/SCHEMA.md contract document for kenotex-web) explicitly allowlisted in .gitignore. Implement a fail-closed sanitization validator that rejects export if any prompt text, raw model output, API key pattern, secret, internal host/IP, or local absolute path is present.
3. 3-Axis Metrics & Chart Contract (No Elo): Do NOT use Elo for deterministic parsing.
   - Price axis: measured cost per 1,000 requests (usd_per_1k_requests) computed from actual API usage tokens (prompt/input and completion/output) multiplied by catalog unit pricing; when a provider omits usage, explicitly flag usage_missing/cost_estimated instead of fabricating numbers. Also include catalog reference prices (input_usd_per_1m, output_usd_per_1m).
   - Latency axis: median latency over successful calls (p50_ms) as the primary performance metric, alongside avg_ms, p95_ms, and separate error_rate (never mix errors into successful latency or let errors masquerade as fast).
   - Accuracy axis: separate per-suite absolute accuracy_pct (0-100%) for kenotex_parse and kenledger_parse (never merging distinct products into an opaque single number; an optional summary view may accompany per-suite fields), hard gates (e.g. leak_prevention_pass, schema_valid_rate, meets_threshold defaulting to 85.0% and configurable via --accuracy-threshold), and 3-axis pareto_optimal frontier flags.
4. Direct Multi-Provider Protocol & Local Secret Storage (Python 3.10+ stdlib only): Support both OpenAI-compatible /chat/completions (covering OpenAI, Google Gemini OpenAI-compat, DeepSeek, Alibaba DashScope/Qwen, SiliconFlow, ByteDance Volcengine/Doubao, Zhipu/GLM, Moonshot/Kimi, MiniMax, xAI, OpenRouter, etc., with per-model extra_body e.g. thinking-off) and native Anthropic /v1/messages (x-api-key, anthropic-version, system field, input_tokens/output_tokens). Store API keys exclusively in a local gitignored secrets/api_keys.env file (double-protected by .gitignore secrets/ and *.env, chmod 0600, plus an --init-secrets command and a runtime git ls-files safety check refusing to execute if the key file is tracked by git). Commit a blank template config/api_keys.example.env and a non-secret allowlisted model/pricing catalog benchmarks/models.json.

## Non-Goals

- Do NOT modify private server repos (kenotex-server, kenox-server) or kenotex-web.
- Do NOT copy private production prompts, server code, or real user data into KenxBench.
- Do NOT break or alter planning/ or existing kenotex_parse/scoring.py / eval_candidate_models.py / eval_siliconflow_models.py behavior.
- Do NOT perform live paid network API calls during tests or implementation.

## Remaining Assumptions

- Default accuracy threshold marker (meets_threshold) is 85.0% unless overridden via CLI flag.
- Keep README.md and AGENTS.md updated cleanly (AGENTS.md concise, no bloat) and keep production files well-modularized (under 500 lines each, Python 3.10+ stdlib only).

## Data flow

```
fixtures (local)  ─┐
models.json ───────┼─> runner ─> results/*.json (local, 0600) ─> publish ─> sanitize ─> published/
secrets (local) ───┘                                            aggregate    pass or     leaderboard.json
                                                                             write nothing   leaderboard.md
```

Raw results are the only input to publishing. The board is rebuilt from the files named on the
command line each time and never merged into an older board.

## Modules

| File | Owns |
|---|---|
| `kenledger_parse/scoring.py` | The KenLedger field scorer and its list of expectation keys |
| `kenledger_parse/fixtures.py` | Fixture protocol, loading and validation |
| `benchmarks/suites.py` | One `Suite` record per product: loader, scorer, structural check, leak-case test |
| `benchmarks/catalog.py`, `models.json` | Loading and validating models, endpoints, request options, prices |
| `benchmarks/keystore.py` | `--init-secrets`, reading keys, the git and permission guards |
| `benchmarks/providers.py` | Both wire protocols, usage parsing, retry, JSON extraction |
| `benchmarks/metrics.py` | Accuracy, latency, cost, gates, Pareto. Pure functions |
| `benchmarks/runner.py` | CLI for a run, and the raw result file |
| `benchmarks/sanitize.py` | The publication validator. Knows nothing about how a board is built |
| `benchmarks/publish.py` | CLI that builds, validates, renders and writes the board |

Constraints on names and imports, both checked against the interpreter:

- `unittest discover -s benchmarks` puts `benchmarks/` first on `sys.path`. A module there with a
  standard library name (`secrets.py`, `http.py`, `statistics.py`) shadows the real one. Hence
  `keystore.py`.
- Both products have a `scoring.py`. Always import with the package name, for example
  `from kenotex_parse.scoring import score_case`. `kenotex_parse/` has no `__init__.py` and works
  as a namespace package from the repo root; do not add one or edit its files.

## Fixtures and suites

Both suites use one case shape. `load_cases(path, dump_test)` keeps the Kenotex signature.

```json
{"id": "unique-id", "system_prompt": "...", "input": "exact user message", "expected": {"intent": "record"}}
```

- `input` is sent unchanged as the user message. If a server wraps the text in JSON, the export
  must contain that JSON string.
- `suites.py` validates cases of both products before the first call: a non-empty list, unique
  IDs, string fields, a non-empty `expected`, and a scorer maximum above zero.
- KenLedger also rejects an unknown expectation key. A key the scorer does not know would
  otherwise be skipped and raise the score. Kenotex keeps its current behavior, since its exports
  carry annotations in `expected`.
- Default paths: `/tmp/kenotex_eval_fixtures.json` (existing) and
  `/tmp/kenledger_eval_fixtures.json`. `--fixtures SUITE=PATH` overrides either.
- The KenLedger export test, proposed name `dump_kenledger_eval_fixtures`, does not exist in the
  server repo yet. Until it does, only synthetic fixtures inside unit tests exercise this suite.

### KenLedger scorer

`score_case(draft, expected, case_id) -> (earned, max, issues)`, one point per declared key. The
maximum depends only on `expected`. An answer that is not an object earns zero of the full maximum.

| Key | Passes when |
|---|---|
| `intent`, `intent_in` | `intent` equals the value, or is in the list |
| `kind` | `kind` equals the value |
| `amount`, `amount_null` | `amount` is a JSON number equal to the value once both are read as 64-bit floats, as most JSON parsers do (`12.30` equals `12.3`); or is absent or null |
| `currency` | `currency` equals the value exactly |
| `category_index`, `category_index_null` | `categoryIndex` is that integer; or is absent or null |
| `date`, `date_null` | `dateISO` equals the `YYYY-MM-DD` value; or is absent or null |
| `note_contains` | `note` contains the string, or every string in the list, ignoring case |
| `installment_periods` | `periods` is that integer |
| `must_be_valid_object` | The structural check below passes |

- Booleans never count as numbers. A numeric string is not a number.
- A `*_null` key is earned only if the answer is an object with a non-empty `intent`, so `{}`
  cannot collect points for saying nothing.
- Structural check: an object, a non-empty string `intent`, and the right JSON type for each field
  in the table that is present. It does not copy server limits or cross-field rules. The board may
  therefore count an answer that the server would still reject; the limits section says so.

## Catalog

`models.json` is `{"schema_version": 1, "models": [...]}`. Unknown keys and duplicate IDs are errors.

| Field | Rule |
|---|---|
| `id`, `label`, `provider`, `api_model` | Printable ASCII, at most 80 characters, limited to letters, digits, space and `. _ : / - ( )` |
| `protocol` | `openai` or `anthropic` |
| `base_url` | HTTPS, including the version prefix; public DNS name, no user info, query, fragment or IP address |
| `api_key_env` | Upper-case name that also appears in the example file |
| `json_mode` | Sends `response_format: json_object`. `openai` only |
| `temperature` | Number, or null to omit it for models that refuse it |
| `max_tokens`, `max_tokens_param` | Default 2048 and `max_tokens`; `max_completion_tokens` is the other choice |
| `extra_body` | Object merged into the request. It may not set model, messages, system, stream, the token limit, or anything that looks like a credential |
| `pricing` | null, or `input_usd_per_1m`, `output_usd_per_1m`, `as_of`, `source_url`, and optional `note` |

Model IDs and prices must come from the provider's own documentation, read during implementation,
with the page and date recorded. Never fill them from memory. If a price cannot be confirmed, set
`pricing` to null; the cost is then null too. Convert prices quoted in another currency and put the
original amount, rate and rate date in `note`. For tiered prices use the tier for short prompts.
Record the undiscounted list price, and put a temporary promotion and its end date in `note`.

**Model selection eligibility rule**: only fast/lightweight tiers whose uncached input list price
is strictly **under CNY 6 per 1M tokens** (roughly `< USD 0.90 / 1M` at reference FX) may enter the
catalog or leaderboard. Exclude flagship, Pro, expensive Turbo, and high-multiplier speed tiers
(such as `pro`, `highspeed`, `ultraspeed`, `flashx`). Cover each provider with its latest eligible
fast model (e.g. OpenAI, Google, Anthropic, DeepSeek, DashScope, SiliconFlow, Volcengine, Zhipu,
Moonshot, MiniMax, Tencent Hunyuan, Xiaomi MiMo, OpenRouter). Leave out any provider whose
eligible fast model ID cannot be confirmed, and report it.

## Keys

- `python3 -m benchmarks.runner --init-secrets` creates `secrets/` (0700) and copies the template
  to `secrets/api_keys.env` (0600) with an exclusive create. An existing file is left untouched.
- Before a key is read, all of these must hold, otherwise the run stops with a fix to try:
  1. `git ls-files -- secrets/api_keys.env` succeeds with no output. A git failure also stops the run.
  2. `git check-ignore` confirms the path is ignored.
  3. The file is a regular file, not a symlink, owned by the user, with no group or other access.
- Lines are `NAME=value`, with optional matching quotes. Nothing is expanded or executed. There is
  no fallback to environment variables. Parse errors name the line number and never its text.
- Keys travel only in request headers. They never appear in `repr`, logs, exceptions or results.
- The guards run before the network and before `--init-secrets` writes anything.

## Provider calls

`providers.call(model, key, system_prompt, user_input, *, transport, clock, sleep) -> CallResult`.
Injecting the last three keeps every test offline.

`CallResult`: `ok`, `error_kind`, `http_status`, `latency_ms`, `attempts`, `input_tokens`,
`output_tokens`, `text`, `answer`, `bare_json`, `error_detail`.

| | OpenAI-compatible | Anthropic |
|---|---|---|
| URL | `base_url` + `/chat/completions` | `base_url` + `/messages`; `base_url` ends in `/v1` |
| Auth | `Authorization: Bearer` | `x-api-key`, `anthropic-version: 2023-06-01` |
| Prompt | system and user messages | top-level `system`, one user message |
| Text | `choices[0].message.content` | text blocks joined |
| Input tokens | `prompt_tokens` | `input_tokens` plus both cache counters if present |
| Output tokens | see below | `output_tokens` |
| Truncated | `finish_reason: length` | `stop_reason: max_tokens` |

- Some compatible hosts leave reasoning tokens out of `completion_tokens` but bill them. Output
  tokens are therefore the larger of `completion_tokens` and `total_tokens - prompt_tokens`.
- Usage counts only as reported when both numbers are non-negative integers, not booleans.
- Redirects are refused so a key cannot follow one. Timeout 60 s, response limit 4 MB.
- HTTP 429, 503 and 529 are retried at most twice. `Retry-After` is honored up to 30 s. Other errors
  are final, including a 400 for `response_format`: fix `json_mode` in the catalog.
- Latency covers the last attempt only, from sending to reading the full body. Waiting is excluded.
- JSON extraction accepts a bare object, a fenced block, or the outermost braces in prose.
  `bare_json` is true only for the first.
- `http_status` is kept when the body cannot be read, so a 200 without usage still sets `usage_missing`.
- `error_kind` is `http_<status>`, `timeout`, `network`, `oversized`, `invalid_response`,
  `truncated`, `blocked`, `empty` or `not_json`. Usage is kept when the provider reported it, since
  a useless answer is still billed.
- `error_detail` is at most 600 characters with the key replaced. It stays in the raw file.

## Running

```bash
python3 -m benchmarks.runner --dry-run
python3 -m benchmarks.runner --suite kenotex_parse --model MODEL_ID --repeats 3
```

- `--suite` and `--model` repeat and default to everything. `--case` runs a subset. Repeats default to 3.
- `--dry-run` prints the plan and call count. It reads no key and opens no connection.
- A model named explicitly without a key is an error. Otherwise models without a key are skipped by name.
- Calls run one at a time so one request does not slow another.
- The raw file is `results/parse-<UTC time>.json`. The runner confirms git ignores it, creates it
  with 0600, and replaces it atomically after each model and suite, so a crash loses at most one block.
- It stores the harness version, `complete`, `partial`, per-suite fixture digest and case texts,
  and for each call the model, request fingerprint, case, round, `CallResult`, score and issues.
- The exit code is nonzero if any call failed.

## Metrics

Computed per model and suite. All rounds count.

| Field | Definition |
|---|---|
| `requests`, `successes` | Planned calls that ran; calls that returned a JSON object |
| `error_rate` | `1 - successes / requests` |
| `accuracy_pct` | Points earned over points possible across every request. A failed call earns zero of its full maximum |
| `p50_ms`, `avg_ms`, `p95_ms` | Successful calls only; p95 is nearest-rank. Null with no success, never zero |
| `usd_per_1k_requests` | Mean of `input × input price + output × output price` over calls with usage, times 1000 |
| `usage_missing` | At least one HTTP 200 answer came without usable usage |
| `cost_estimated` | True when the mean covers only the calls that did report usage |
| `schema_valid_rate` | Requests whose answer passes the suite's structural check, over requests |
| `bare_json_rate` | Requests answered with an object and nothing else, over requests. Diagnostic only |
| `leak_prevention_pass` | True if every leak case in every round gave a non-empty answer; false otherwise, errors included; null if the suite has no leak case |
| `meets_threshold` | `accuracy_pct >= threshold` and `leak_prevention_pass` is not false |
| `pareto_optimal` | See below |

- If no call reported usage, or the price is unknown, the cost is null. If usage is missing
  everywhere, `usage_missing` is true and `cost_estimated` is false, because there is no estimate.
- Prices come from the catalog at publish time; token counts come from the run.
- Pareto is computed separately for each suite over cost (low), `p50_ms` (low) and `accuracy_pct`
  (high). A model qualifies when all three are present and the leak gate is not false. It is on the
  frontier when no other qualifying model is at least as good on all three and better on one. Ties
  stay on the frontier. Models that do not qualify get null.
- The threshold does not affect the frontier, so changing it never moves a Pareto flag.
- Pareto and the threshold use the rounded values on the board, so a reader can reproduce them.
  Rounding: cost 6 decimals, rates 4, percentages 2, milliseconds whole.

There is no combined score across suites. The optional summary view is left out because no reader
needs it yet.

## Published board

```bash
python3 -m benchmarks.publish results/RUN.json [results/RUN2.json ...] [--accuracy-threshold 85]
python3 -m benchmarks.publish --check
```

```
{schema_version, generated_at, harness_version, accuracy_threshold_pct,
 suites: [{id, label, case_count, repeats, fixture_digest}],
 models: [{id, label, provider, api_model, protocol, input_usd_per_1m, output_usd_per_1m, pricing_as_of,
           results: {kenotex_parse: {metrics} | null, kenledger_parse: {metrics} | null}}]}
```

- `fixture_digest` is the first 12 hex digits of the SHA-256 of the canonical cases. It shows
  whether two boards used the same cases.
- Publishing refuses incomplete or partial runs, a model and suite that appear twice, runs of one
  suite with different digests, repeats or harness versions, and models whose request settings
  have changed in the catalog since the run.
- Models sort by ID. The Markdown is rendered only from the validated JSON, one table per suite.
- `--check` validates the committed board without raw files. Renaming or removing a published model
  in the catalog makes it fail until the board is published again. Editing a price does not.
- `SCHEMA.md` is the contract for the chart: every field with its unit, range and null meaning,
  which direction is better on each axis, how to split quadrants, how versions change, and one
  example marked as synthetic, using an invented model. A test runs that example through the
  validator with a matching invented catalog.
- No live run has happened, so the committed board has `generated_at: null` and no models. Nobody
  should mistake sample numbers for results. The board with models must have a timestamp.

### Validator

`sanitize.validate(board, markdown, *, catalog, corpus, secrets, fixed_text=())` raises
`SanitizationError` listing rule names and JSON paths, never the offending text. Two independent
layers must both pass.

1. **Closed shape.** Exact keys at each level, finite numbers in range, no unknown field. Every
   string must equal the catalog value for that model, belong to a fixed set, or match a strict
   timestamp, date or digest format. Free text has nowhere to go. The Pareto and threshold flags
   are recomputed and must match.
2. **Content scan** of the exact bytes to be written, JSON and Markdown:
   - only ASCII;
   - no known key format, bearer token, private key header or loaded key value;
   - no URL, IP address, `localhost`, or `.local`, `.internal`, `.lan` name;
   - no Unix, home-relative or Windows absolute path;
   - no 20-character run, after folding case and whitespace, shared with any system prompt, user
     input or raw model output in the source files, and no complete user input of 4 characters or
     more. Catalog strings already proven in layer 1 are removed first, because a model may state
     its own name.

When layer 1 passes, the corpus rule leaves out the board's own wording. Otherwise a task with a
deadline on the pricing date, or the input `rate`, would block every export. In the JSON it compares
only the whole timestamp, dates, digests and suite labels, since all other text is a fixed key or
from the catalog. In the Markdown it skips an input that is a piece of one of those values or of the
fixed wording, such as a column name. If layer 1 fails, the whole text is compared.
An input that is only a number or a full date can still match the board by chance, and is refused.

Publishing with results but no corpus is refused. Both files are built and validated in memory,
then written to temporary files and moved into place under a lock, one publisher at a time. If
validation fails, the existing board is unchanged and the exit code is nonzero. There is no flag to
skip validation.

## Repository rules

`.gitignore` additions:

```
!config/api_keys.example.env
!benchmarks/models.json
published/*
!published/SCHEMA.md
!published/leaderboard.json
!published/leaderboard.md
```

`published/*` makes the directory closed by default, Markdown included. These patterns were tried in
a scratch repo: the five public files are trackable, while keys, results and stray files stay ignored.

README gains the new suite, setup, run, publish and limits, and drops the statements that become
false (one published data file, no board). AGENTS.md gets the layout, commands and the publishing
rule in a few lines; its planning-only allowlist sentence changes to match.

## Acceptance tests

All offline. Synthetic text only, never copied from a server repo. A test guard makes any real socket fail.

| ID | File | Proves |
|---|---|---|
| KL1 | `kenledger_parse/test_scoring.py` | Each key passes and fails; decimal amounts; booleans and numeric strings rejected; fixed maximum; `{}` and non-objects |
| KL2 | `kenledger_parse/test_fixtures.py` | Valid load; missing file message; duplicate ID, bad types, empty or unknown expectation refused |
| SU1 | `benchmarks/test_suites.py` | Kenotex uses the original scorer object; leak case and structural check per suite |
| CA1 | `benchmarks/test_catalog.py` | Committed catalog valid; bad URL, key, option and price refused; every key name is in the template and the template is blank |
| KS1 | `benchmarks/test_keystore.py` | Init modes and no overwrite; tracked, unignored, symlinked, wide-open and non-git cases refused before reading; errors reveal no value |
| PR1 | `benchmarks/test_providers.py` | Request and response of both protocols; usage rules including hidden reasoning tokens; missing usage |
| PR2 | `benchmarks/test_providers.py` | 429 then success; retry limit and capped wait; latency excludes waiting; redirect refused; key redacted; extraction and each error kind |
| ME1 | `benchmarks/test_metrics.py` | Failed calls lower accuracy and never enter latency; no success gives null; p50 and p95 |
| ME2 | `benchmarks/test_metrics.py` | Hand-computed cost; full, partial and absent usage; unknown price |
| ME3 | `benchmarks/test_metrics.py` | Threshold at 85.00 and custom; leak gate states; Pareto dominance, ties, nulls and separation by suite |
| RU1 | `benchmarks/test_runner.py` | Dry run touches no key or transport; raw file mode, location and content; `partial` and `complete`; missing key handling |
| SA1 | `benchmarks/test_sanitize.py` | One planted case per rule, in JSON and in Markdown, including Chinese text; error text does not repeat it; a clean board passes |
| PU1 | `benchmarks/test_publish.py` | End to end from a fake transport; each refusal; failure leaves both old files byte-identical; Markdown matches JSON |
| RE1 | `benchmarks/test_repo_contract.py` | Ignore rules; nothing tracked under `secrets/` or `results/`; committed board and SCHEMA example valid; standard library imports only; Python 3.10 syntax; 500-line limit; no module shadows the standard library |

The existing 22 parse and 17 planning tests must still pass, with no diff in `planning/` or
`kenotex_parse/`. Full command, from the repo root:

```bash
python3 -m unittest discover -s kenotex_parse -p 'test_*.py' && python3 -m unittest discover -s planning -t . && python3 -m unittest discover -s kenledger_parse -p 'test_*.py' && python3 -m unittest discover -s benchmarks -p 'test_*.py'
```

## Implementation order

1. Contract commit: package files, signatures above as stubs, `.gitignore`, template, empty board.
2. Red writes the tests for KL1, KL2, PR1, PR2, ME1 to ME3, KS1, SA1 and PU1 from this document only.
3. Blue implements the scorer, fixtures and suites, then catalog and keystore, providers, metrics,
   runner, sanitize and publish, with its own unit tests in `test_unit_*.py` files.
4. The host fills the catalog from provider documentation, writes SCHEMA.md, README and AGENTS.md,
   and adds RE1.

## Limits to state in the README

- Latency includes the operator's network and a new connection per call. Compare models only
  within one run from one place.
- Cost uses list prices without cache or batch discounts, and the short-prompt tier.
- The structural check is weaker than server validation, so KenLedger accuracy is an upper bound on
  what the app would accept.
- Accuracy depends on the exported cases. Boards with different digests are not comparable.

## Rollback

The change adds new packages and files. Reverting it leaves both existing suites as they were. If
something unsafe is ever published, reverting is not enough: treat the content as public and rotate
any key involved.
