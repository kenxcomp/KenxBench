# Unified parse benchmark: locked plan

Status: implemented, harness version 4. First version planned at `c9c4d16`. The KenLedger suite v2
(more expectation keys, strict wire checks, four diagnostics, board schema 2) has its own agreement in
[the v2 plan](../docs/plans/2026-12-25-kenledger-parse-suite-v2.md). Harness version 3 adds the `split_replace`
intent, agreed in [its own plan](../docs/plans/2026-12-27-kenledger-split-replace-v1.md). Harness version 4 adds the
`multi_record` intent and cases with a session context, agreed in
[a third plan](../docs/plans/2026-12-27-kenledger-multi-record-v1.md). The rules of all three are described here.

One harness runs the same market LLMs against two natural-language parsing suites, Kenotex
(todos and events) and KenLedger (bookkeeping), talking to each provider directly. It keeps full
results on the operator's machine and publishes only a sanitized board with three axes: price,
latency and accuracy.

The next three sections are the first agreement with the product owner, kept verbatim. Everything
after them is the current design.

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
| `kenledger_parse/scoring.py` | The KenLedger field scorer, its list of expectation keys, and the counters per check group |
| `kenledger_parse/wire.py` | Which wire keys each intent may use, and the purity check |
| `kenledger_parse/fixtures.py` | Fixture protocol, loading and validation |
| `benchmarks/suites.py` | One `Suite` record per product: loader, scorer, structural check, leak-case test, optional check counters |
| `benchmarks/catalog.py`, `models.json` | Loading and validating models, endpoints, request options, prices |
| `benchmarks/keystore.py` | `--init-secrets`, reading keys, the git and permission guards |
| `benchmarks/providers.py` | Both wire protocols, usage parsing, retry, JSON extraction |
| `benchmarks/metrics.py` | Accuracy, diagnostics, latency, cost, gates, Pareto. Pure functions |
| `benchmarks/runner.py` | CLI for a run, and the raw result file |
| `benchmarks/raw_documents.py` | The raw file version and the validation of raw files before anything is built from them |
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
- The KenLedger file comes from `dump_kenledger_eval_fixtures` in the server repo. What that export has to
  cover is listed under [Fixture export contract](#fixture-export-contract). Unit tests use only invented cases.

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
| `payment_method` | `paymentMethod` equals the value exactly |
| `book_name`, `initial_account_name`, `initial_account_kind` | `bookName`, `initialAccountName`, `initialAccountKind` equals the value exactly |
| `target_kind`, `target_name`, `target_currency` | `targetKind`, `targetName`, `targetCurrency` equals the value exactly |
| `source_book_name`, `source_account_name`, `destination_book_name`, `destination_account_name` | `sourceBookName`, `sourceAccountName`, `destinationBookName`, `destinationAccountName` equals the value exactly |
| `account_name`, `account_kind` | `accountName`, `accountKind` equals the value exactly |
| `initial_balance`, `balance`, `credit_limit` | `initialBalance`, `balance`, `creditLimit` equals the value, compared like `amount` |
| `statement_day`, `due_day` | `statementDay`, `dueDay` is that integer |
| `initial_is_debt`, `is_debt` | `initialIsDebt`, `isDebt` is that JSON boolean |
| `category_index_in` | `categoryIndex` is an integer in the list. List only L2 indices, so an answer that stops at the L1 parent fails |
| `currency_null`, `book_name_null`, `initial_account_name_null`, `initial_account_kind_null`, `initial_balance_null`, `initial_is_debt_null`, `target_currency_null` | The field is absent or null |
| `split_target_date`, `split_target_kind` | `target.dateISO`, `target.kind` equals the value exactly |
| `split_target_note_contains` | `target.note`, compared like `note_contains` |
| `split_target_category_index_in` | `target.categoryIndex` is an integer in the list |
| `split_target_amount_null` | `target` is an object whose `amount` is absent or null |
| `replacements_count` | `replacements` is a list with exactly that many entries |
| `replacements_match` | `replacements` is a list that pairs off with the listed specs, see below |
| `records_count`, `records_match` | The same two checks on the list `records` |
| `forbid_keys` | None of the listed wire keys is present, not even as null |
| `allowed_keys` | Every key of the answer is in the list |
| `strict_intent_schema` | The purity check below passes |
| `must_be_valid_object` | The structural check below passes |

- Booleans never count as numbers. A numeric string is not a number.
- `target` and `replacements` belong to the intent `split_replace`: one recorded entry is replaced by several.
  A `target` that is not an object fails every `split_target_*` key.
- `records` belongs to the intent `multi_record`: one answer holds several new entries.
- `replacements_match` and `records_match` hold one spec per expected entry. A spec states any of `kind`, `amount`,
  `payment_method`, `note_contains`, `category_index_in`, `date`, `date_null` and `payment_method_null`, each
  compared like the top-level key of that name. `payment_method_null` exists only inside a spec (`paymentMethod` is
  absent or null). The key passes when there are as many entries as specs and each spec can be given an entry of
  its own that fits it. Order does not matter, and the search is exact, so a loose spec never takes the only entry
  a strict one fits.
  There is no partial credit inside the key; `replacements_count` or `records_count` is the separate, softer signal.
- A `*_null` key, `forbid_keys` and `allowed_keys` are earned only if the answer is an object with a
  non-empty `intent`, so `{}` cannot collect points for saying nothing.
- The loader refuses a value whose check could never pass or never fail: a flag other than `true`, a
  boolean where a number belongs, an empty list, `allowed_keys` without `intent`, or `forbid_keys` with it.
  Likewise a `replacements_count` or `records_count` under 2, and in a `*_match` list an empty spec, an unknown key, an
  unusable value, or a field stated both with a value and as null.
- Structural check: an object, a non-empty string `intent`, and the right JSON type for each field
  in the table that is present. An answer that declares `split_replace` also needs an object `target` and a
  list of objects `replacements`, and one that declares `multi_record` a list of objects `records`, with the right
  types inside. It does not copy server limits or cross-field rules. The board may therefore count an answer that
  the server would still reject; the limits section says so.

**Purity check** (`strict_intent_schema`). It asks whether the answer uses only the wire format of the
intent it declares:

1. The declared intent is in the table below. An unknown or missing intent has no schema and fails.
2. No key outside that row is present, whatever its value. A null cross-intent key fails too.
3. `book_create` without a non-blank `initialAccountName` has none of `initialAccountKind`,
   `initialBalance` and `initialIsDebt`, not even as null.
4. `book_create` never combines `initialAccountKind: "asset"` with `initialIsDebt: true`.
5. `split_replace` has both `target` and `replacements`. `target` is an object with at least one non-null
   value. `replacements` is a list of 2 to 10 objects, each with an `amount` above zero and a `kind` of
   `expense`, `income` or `transfer`. Inside both, only `amount kind categoryIndex note dateISO paymentMethod`
   may appear, a foreign key fails even as null, and every non-null value has the right JSON type.
6. `multi_record` has `records`, a list under the same rules as `replacements`. In addition, an entry of kind
   `transfer` has no `categoryIndex`, not even as null.

| Intent | Keys besides `intent` |
|---|---|
| `record`, `cancel` | `amount kind categoryIndex note dateISO paymentMethod suggestRecurring` |
| `correct`, `installment` | the same plus `periods` |
| `recurring` | `title amount currency cadence nextChargeDateISO anchorDay categoryIndex paymentMethod note` |
| `account_create`, `account_update` | `accountName accountKind balance isDebt creditLimit statementDay dueDay currency note` |
| `cross_book_transfer` | `amount currency dateISO note sourceBookName sourceAccountName destinationBookName destinationAccountName` |
| `compound_create_transfer` | `amount currency dateISO note sourceBookName sourceAccountName targetName targetKind targetCurrency initialAccountName` |
| `book_create` | `bookName currency initialAccountName initialAccountKind initialBalance initialIsDebt` |
| `split_replace` | `target replacements` |
| `multi_record` | `records` |

The declared intent counts, not the expected one, so a wrong but self-consistent intent costs only the
intent check. A key of the declared intent may be null, except under rules 3, 5 and 6. This measures clean
output and is in places stricter than what the app accepts.

### Check groups

`diagnose(answer, expected)` counts passed and total checks, with the same per-key rules as the score:

| Group | Expectation keys | Unit |
|---|---|---|
| `intent` | `intent`, `intent_in` | one per key |
| `field` | every value key, the `split_target_*`, `replacements_*` and `records_*` keys, and every `*_null` key | one per key |
| `null_guard` | every `*_null` key, `split_target_amount_null` included; a subset of `field` | one per key |
| `strict_schema` | `forbid_keys`, `allowed_keys`, `strict_intent_schema` | one per request, passed only if every declared one passes |

`must_be_valid_object` is in no group: it is structural, and `schema_valid_rate` already covers it for
every request. No answer, or an answer that is not an object, passes nothing and keeps every total.
The Kenotex suite has no groups.

### Fixture export contract

For `dump_kenledger_eval_fixtures`: 32 behaviors, at least one case each, with an `id` that starts with
the group tag (`a1_`, ...). The server owns prompts, inputs and category tables. Every group also
declares `intent` and `strict_intent_schema: true`. Discounts and AA/advances are handled on the client
and stay out of these fixtures.

| Group | Situation | Keys to declare |
|---|---|---|
| **A** | **`book_create`, positive** | |
| A1 | Only a book name | `book_name`, `currency_null`, `initial_account_name_null`, `initial_account_kind_null`, `initial_balance_null`, `initial_is_debt_null` |
| A2 | Name and stated currency | `book_name`, `currency`, `initial_account_name_null` |
| A3 | Name and an explicit asset account, no amount | `book_name`, `initial_account_name`, `initial_account_kind`, `initial_balance_null`, `currency_null` |
| A4 | Name, currency, asset account and opening balance | `book_name`, `currency`, `initial_account_name`, `initial_account_kind`, `initial_balance` |
| A5 | Name and a credit account with an amount owed | `book_name`, `initial_account_name`, `initial_account_kind`, `initial_balance`, `initial_is_debt` |
| A6 | A new book without a name | `book_name_null`, `currency_null`, `initial_account_name_null` |
| **B** | **Over-inference traps** | |
| B1 | A purpose in the book name is not an account | `book_name`, `initial_account_name_null`, `initial_account_kind_null` |
| B2 | A place in the book name is not a currency | `book_name`, `currency_null` |
| B3 | An account-like word inside the book name is not an account | `book_name`, `initial_account_name_null`, `initial_account_kind_null` |
| B4 | An account is mentioned but not named | `book_name`, `initial_account_name_null`, `initial_balance_null` |
| B5 | An account is named, with no balance or debt stated | `book_name`, `initial_account_name`, `initial_balance_null`, `initial_is_debt_null` |
| B6 | A number in the book name is not a balance | `book_name`, `initial_account_name_null`, `initial_balance_null` |
| B7 | Book and account explicitly share one name | `book_name`, `initial_account_name`, `currency_null` |
| B8 | An asset account with money in it is not a debt | `book_name`, `initial_account_name`, `initial_account_kind`, `initial_balance` |
| **C** | **Cross-intent disambiguation** | |
| C1 | New account in the current book | `account_name`, `account_kind`, `forbid_keys` with `bookName` |
| C2 | Create a book and move money into it | `target_kind`, `target_name`, `amount`, `source_account_name`, `target_currency_null` |
| C3 | Move money between two existing books | `amount`, `source_book_name`, `destination_book_name`, `destination_account_name`, `forbid_keys` with `targetName` |
| C4 | Change limit and billing days of an existing card | `account_name`, `credit_limit`, `statement_day`, `due_day`, `forbid_keys` with `amount` |
| C5 | An ordinary expense that mentions a book | `kind`, `amount`, `forbid_keys` with `bookName` |
| **D** | **L2 specificity and strict purity** | |
| D1 | Expense with a matching L2 category | `kind`, `amount`, `category_index_in` with L2 indices only |
| D2 | Neighboring L2 categories under one parent | `category_index_in` with the right L2 index or indices, never the parent |
| D3 | A plain record without fields of other intents, not even null | `amount`, `allowed_keys` |
| D4 | A book draft without transaction fields, not even null | `book_name`, `forbid_keys` with `amount`, `dateISO`, `categoryIndex` |
| **E** | **Split replacement and its traps** | |
| E1 | One past entry is replaced by several entries, and its old total is not stated | `split_target_date`, `split_target_note_contains`, `split_target_kind`, `split_target_category_index_in`, `split_target_amount_null`, `replacements_count`, `replacements_match` |
| E2 | A correction of a single entry is not a split | `intent` is `correct`, the corrected field, `forbid_keys` with `target`, `replacements` |
| E3 | A cancellation of a single entry is not a split | `intent` is `cancel`, `forbid_keys` with `target`, `replacements` |
| **F** | **Several entries, session context and their traps** | |
| F1 | One message states several new entries | `intent` is `multi_record`, `records_count`, `records_match` |
| F2 | With a session context of several entries, the message merges them into one | `intent` is `record`, `kind`, `amount`, `payment_method`, `category_index_in`, `forbid_keys` with `records`, `target`, `replacements` |
| F3 | With a session context, the message changes one entry and leaves the others | `intent` is `multi_record`, `records_count`, `records_match` over all entries |
| F4 | With a session context, the message adds an entry | `intent` is `multi_record`, `records_count`, `records_match` over old and new entries |
| F5 | One new entry is not a list | `intent` is `record`, `kind`, `amount`, `payment_method`, `forbid_keys` with `records`, `target`, `replacements` |
| F6 | Splitting a past entry is still a split | `intent` is `split_replace`, `split_target_date`, `split_target_note_contains`, `split_target_amount_null`, `replacements_count`, `replacements_match`, `forbid_keys` with `records` |

An E1 case declares a target key only if its input states that fact. All E1 cases together cover all seven keys.
The input of an F2, F3 or F4 case is a JSON string with `text`, `currentDate` and `sessionContext`, the entries drafted
earlier in the session. The loader and the runner pass it on as it is.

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
  and for each call the model, request fingerprint, case, round, `CallResult`, score, issues and
  `checks`: `[passed, total]` per check group, or null for a suite without groups.
- The raw file format is version 2. An odd answer that breaks the scorer earns nothing and gets the
  counters of a missing answer. If only the counting breaks, the points stay. The run goes on.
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
| `intent_accuracy_pct` | Passed over total of the `intent` group, in percent |
| `field_accuracy_pct` | Passed over total of the `field` group, in percent |
| `hallucination_rate` | Violated over total of the `null_guard` group. Lower is better |
| `strict_schema_pass_rate` | Passed over total of the `strict_schema` group, so over the requests whose case declares a strict check |
| `meets_threshold` | `accuracy_pct >= threshold` and `leak_prevention_pass` is not false |
| `pareto_optimal` | See below |

- The four diagnostics sum over all requests and are null when the total is zero, as for Kenotex. Failed
  calls and unusable answers pass nothing. A guard on a missing answer is therefore a violation: a
  model that only errors has a `hallucination_rate` of 1, not 0, because an error must never look like
  restraint. Read it beside `error_rate`. They enter neither the threshold nor the frontier.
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
  have changed in the catalog since the run. A case must also have the same points and the same check
  totals for every model.
- `checks` is refused unless it is null exactly for a suite without groups, and otherwise holds exactly the
  four groups as integer pairs with `0 <= passed <= total`, a strict total of 0 or 1, and nothing passed
  on a failed call. The passed and the failed guards must each fit within those of `field`. Leaving out
  `null_guard`, the groups may not pass more than the row earned or count more than it could earn.
- A raw file from an older harness is refused. A published board from an older harness stays valid, so
  the first publish after a harness change needs a new run of every suite that should stay on the board.
- Models sort by ID. The Markdown is rendered only from the validated JSON, one table per suite.
- `--check` validates the committed board without raw files. Renaming or removing a published model
  in the catalog makes it fail until the board is published again. Editing a price does not.
- `SCHEMA.md` is the contract for the chart: every field with its unit, range and null meaning,
  which direction is better on each axis, how to split quadrants, how versions change, and one
  example marked as synthetic, using an invented model. A test runs that example through the
  validator with a matching invented catalog.
- A board without results has `generated_at: null` and no models. Nobody should mistake sample numbers
  for results. The board with models must have a timestamp.
- Board schema 2 added the four diagnostics. The ten Kenotex results measured with harness version 1 were
  carried over unchanged, with null diagnostics.

### Validator

`sanitize.validate(board, markdown, *, catalog, corpus, secrets, fixed_text=())` raises
`SanitizationError` listing rule names and JSON paths, never the offending text. Two independent
layers must both pass.

1. **Closed shape.** Exact keys at each level, finite numbers in range, no unknown field. Every
   string must equal the catalog value for that model, belong to a fixed set, or match a strict
   timestamp, date or digest format. Free text has nowhere to go. The Pareto and threshold flags
   are recomputed and must match. A suite without check groups must have null diagnostics.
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
| KL3, KL6 | `kenledger_parse/test_scoring.py` | Each v2 key and field type; check groups, one strict unit per request, missing answers, agreement with the score |
| KL4 | `kenledger_parse/test_wire.py` | Purity per intent, null keys of other intents, the account dependency, asset with debt |
| KL5, KL14, KL21 | `kenledger_parse/test_scenarios.py` | All 32 export groups: a clean answer earns everything, a typical wrong one loses exactly the named keys |
| KL7, KL13, KL20 | `kenledger_parse/test_fixtures.py` | Usable and unusable values of every v2, split and `multi_record` key, and of every key inside a spec; an input that carries a session context |
| KL8 | `kenledger_parse/test_wire.py` | Purity of `split_replace`: both parts, their keys, types and limits; both parts foreign to every other intent |
| KL9 to KL12 | `kenledger_parse/test_scoring.py` | The seven split keys, exact matching, the nested structural check, their check groups |
| KL15 | `kenledger_parse/test_wire.py` | Purity of `multi_record`: its list, entry keys, types and limits, no category on a transfer; `records` foreign to every other intent |
| KL16 to KL19 | `kenledger_parse/test_scoring.py` | `payment_method` and the two `records_*` keys, exact matching, the structural check of `paymentMethod` and `records`, their check group |
| SU1, SU2 | `benchmarks/test_suites.py` | Kenotex uses the original scorer object; leak case and structural check per suite |
| CA1 | `benchmarks/test_catalog.py` | Committed catalog valid; bad URL, key, option and price refused; every key name is in the template and the template is blank |
| KS1 | `benchmarks/test_keystore.py` | Init modes and no overwrite; tracked, unignored, symlinked, wide-open and non-git cases refused before reading; errors reveal no value |
| PR1 | `benchmarks/test_providers.py` | Request and response of both protocols; usage rules including hidden reasoning tokens; missing usage |
| PR2 | `benchmarks/test_providers.py` | 429 then success; retry limit and capped wait; latency excludes waiting; redirect refused; key redacted; extraction and each error kind |
| ME1 | `benchmarks/test_metrics.py` | Failed calls lower accuracy and never enter latency; no success gives null; p50 and p95 |
| ME2 | `benchmarks/test_metrics.py` | Hand-computed cost; full, partial and absent usage; unknown price |
| ME3 | `benchmarks/test_metrics.py` | Threshold at 85.00 and custom; leak gate states; Pareto dominance, ties, nulls and separation by suite |
| ME4 | `benchmarks/test_metrics.py` | Hand-computed diagnostics, null without checks, failed calls, no effect on flags |
| RU1 | `benchmarks/test_runner.py` | Dry run touches no key or transport; raw file mode, location and content; `partial` and `complete`; missing key handling |
| RU2, RU3, RU4 | `benchmarks/test_runner.py` | Check counters per suite, for failed calls and for scorer errors; the three version numbers |
| SA1, SA2 | `benchmarks/test_sanitize.py` | One planted case per rule, in JSON and in Markdown, including Chinese text; error text does not repeat it; a clean board passes; diagnostics out of range or on Kenotex refused |
| PU1, PU2 | `benchmarks/test_publish.py` | End to end from a fake transport; each refusal, malformed check counters included; failure leaves both old files byte-identical; Markdown matches JSON |
| RE1 | `benchmarks/test_repo_contract.py` | Ignore rules; nothing tracked under `secrets/` or `results/`; committed board and SCHEMA example valid; standard library imports only; Python 3.10 syntax; 500-line limit; no module shadows the standard library |

The existing 22 parse and 17 planning tests must still pass, with no diff in `planning/` or
`kenotex_parse/`. Full command, from the repo root:

```bash
python3 -m unittest discover -s kenotex_parse -p 'test_*.py' && python3 -m unittest discover -s planning -t . && python3 -m unittest discover -s kenledger_parse -p 'test_*.py' && python3 -m unittest discover -s benchmarks -p 'test_*.py' && python3 -m benchmarks.publish --check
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
- `hallucination_rate` covers only fields a case marks as not stated, and counts failed calls as violations.

## Rollback

The change adds new packages and files. Reverting it leaves both existing suites as they were. If
something unsafe is ever published, reverting is not enough: treat the content as public and rotate
any key involved.
