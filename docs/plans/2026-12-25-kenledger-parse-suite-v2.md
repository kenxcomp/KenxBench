# KenLedger parse suite v2: locked plan

Status: approved for implementation (authorized in the launch brief). Baseline: `d543810`. Tier: tdd.
Target: `main`. Plan document only; the durable rules move into `benchmarks/DESIGN.md` and
`published/SCHEMA.md` during implementation.

Goal: expand KenxBench's `kenledger_parse` benchmark suite, diagnostic metrics, and public leaderboard
schema (`SCHEMA_VERSION` 1 -> 2, `HARNESS_VERSION` 1 -> 2) so frontier fast models (uncached input
< CNY 6 / 1M tokens) can be empirically evaluated on KenLedger parsing accuracy, hallucination
resistance, L2 category specificity, and strict wire-schema purity, feeding
`published/leaderboard.json` directly into kenotex-web's /benchmark page.

The next three sections are the agreement with the product owner, kept verbatim. Review boundaries
come from them. Everything after them is the design that implements it.

## Locked Decisions

1. Real Fixture Mode & Strict Public Repo Boundary: Keep ALL private production system prompts, server code, and real user data out of KenxBench. kenledger_parse continues loading local fixture JSON exported by kenox-server's ignored cargo test `dump_kenledger_eval_fixtures` (default `/tmp/kenledger_eval_fixtures.json`). Do NOT copy server post-processing logic or prompt text into KenxBench; encode expectations declaratively.
2. Expanded `kenledger_parse/scoring.py` & `kenledger_parse/fixtures.py` Contract (Backward-Compatible with Existing 13 Keys):
   - Keep all 13 existing EXPECTATION_KEYS (`intent`, `intent_in`, `kind`, `amount`, `amount_null`, `currency`, `category_index`, `category_index_null`, `date`, `date_null`, `note_contains`, `installment_periods`, `must_be_valid_object`).
   - Add `book_create` fields & null-absence hallucination guards: `book_name` (`bookName`), `book_name_null`, `currency_null`, `initial_account_name` (`initialAccountName`), `initial_account_name_null`, `initial_account_kind` (`initialAccountKind`), `initial_account_kind_null`, `initial_balance` (`initialBalance`), `initial_balance_null`, `initial_is_debt` (`initialIsDebt`), `initial_is_debt_null`.
   - Add `compound_create_transfer` & `cross_book_transfer` fields: `target_kind` (`targetKind`), `target_name` (`targetName`), `target_currency` (`targetCurrency`), `target_currency_null`, `source_book_name` (`sourceBookName`), `source_account_name` (`sourceAccountName`), `destination_book_name` (`destinationBookName`), `destination_account_name` (`destinationAccountName`).
   - Add `account_create` & `account_update` fields: `account_name` (`accountName`), `account_kind` (`accountKind`), `balance` (`balance`), `is_debt` (`isDebt`), `credit_limit` (`creditLimit`), `statement_day` (`statementDay`), `due_day` (`dueDay`).
   - Add L2 subcategory specificity key: `category_index_in` (list of acceptable integer L2 category indices so models stopping at L1 fail).
   - Add strict wire-schema purity checks (matching kenox-server `deny_unknown_fields`): `forbid_keys` (list of wire keys forbidden even when mapped to `null`), `allowed_keys` (exact allowlist of permitted wire keys for the answer, rejecting any extra key even if `null`), and `strict_intent_schema: true` (verifies: (a) no cross-intent/unknown keys present even with `null` values for the declared intent's wire schema; (b) for `book_create`, `initialAccountKind` / `initialBalance` / `initialIsDebt` must NOT be present or non-null unless `initialAccountName` is a non-empty string; (c) `initialIsDebt: true` is forbidden when `initialAccountKind == "asset"`).
   - Ensure `is_valid_draft` validates types for all new wire fields (booleans never count as numbers or ints; numeric strings never count as numbers; `isDebt`/`initialIsDebt` must be bool when present; `statementDay`/`dueDay` must be ints; `balance`/`initialBalance`/`creditLimit` must be finite numbers).
3. Leaderboard Schema Upgrade (`SCHEMA_VERSION = 2`, `HARNESS_VERSION = 2`) & 4 New Public Diagnostic Metrics:
   - Add 4 nullable fields to every suite result row in `benchmarks/metrics.py` (`MEASURED_FIELDS`), `published/SCHEMA.md`, `benchmarks/publish.py`, and `benchmarks/sanitize.py` (using `null` whenever a suite has no checks in that category, e.g., `kenotex_parse`):
     * `intent_accuracy_pct`: `number | null` (0.00 to 100.00, 2 decimal places) — percentage of intent checks (`intent`, `intent_in`) passed across all requests in the suite (`null` if suite has zero intent checks).
     * `field_accuracy_pct`: `number | null` (0.00 to 100.00, 2 decimal places) — percentage of non-intent, non-strict-schema field checks passed across all requests (`null` if zero such checks).
     * `hallucination_rate`: `number | null` (0.0000 to 1.0000, 4 decimal places) — fraction of null-absence / over-inference guard checks (`*_null` keys) that were violated (model emitted a non-null value when none was stated, or failed the null guard on a bad/missing answer; define failed/missing-answer handling explicitly and consistently in DESIGN.md & SCHEMA.md — lower is better, `0.0` = zero hallucinations; `null` if suite has zero `*_null` guards).
     * `strict_schema_pass_rate`: `number | null` (0.0000 to 1.0000, 4 decimal places) — fraction of requests passing strict wire-schema purity (`strict_intent_schema` / `allowed_keys` / `forbid_keys`, or strict draft purity check; `null` if suite has no strict schema checks).
   - Preserve the existing 10 live `kenotex_parse` results in committed `published/leaderboard.json` and `published/leaderboard.md` by migrating them cleanly to `schema_version: 2` (with the 4 new diagnostic fields set to `null` for `kenotex_parse`, keeping `harness_version: 1` valid under `<= HARNESS_VERSION`) so `python3 -m benchmarks.publish --check` passes immediately with zero loss of live data.
   - Update `benchmarks/DESIGN.md` with the complete specification of all new expectation keys, the 4 diagnostic metrics, and the curated 23-group (Groups A-D: book_create positive cases, CR Rounds 1-5 hallucination/over-inference traps, cross-intent disambiguation, L2 category specificity & strict schema purity) fixture export contract for `kenox-server`'s `dump_kenledger_eval_fixtures` (note: client-stripped discounts and AA/advances stay out of server `/v1/parse` fixtures). Update `README.md` and `README.zh-CN.md` if needed.
4. Model Selection Cap: Maintain the existing `< CNY 6 / 1M` uncached input fast-model eligibility cap documented in `AGENTS.md` and `benchmarks/DESIGN.md`.

## Non-Goals

- Do NOT modify `kenox-server`, `Bookenp`, or `kenotex-web`.
- Do NOT commit any private prompts, real user inputs, API keys, or raw result JSON.
- Do NOT break existing `kenotex_parse/`, `planning/`, or `benchmarks/models.json`.
- Do NOT make live paid API calls during implementation or tests.
- Keep all Python modules Python 3.10+ stdlib only, under 500 lines each, and never shadowing stdlib module names.

## Remaining Assumptions

- When updating `benchmarks/runner.py` raw row schema (e.g., recording per-row diagnostic counters alongside `earned`/`possible`/`issues`), keep raw file `schema_version: 1` or bump cleanly as needed while keeping `publish.py` + `sanitize.py` completely fail-closed.
- Ensure `published/SCHEMA.md` documents all 4 new fields and its example JSON passes `benchmarks/test_repo_contract.py`.

## Data flow

```
fixture.expected ──> score_case ──> earned / possible / issues ─┐
                └──> diagnose ────> checks {group: [passed, total]} ─┴─> raw row (local) ─> publish
publish: validate raw rows ─> aggregate ─> 4 diagnostic fields ─> sanitize ─> published/
```

Counters are computed when a row is written, because the raw file holds no `expected`. They contain
only integers, so nothing private can travel through them.

## Contracts

### `kenledger_parse/wire.py` (new)

Owns the declarative wire tables and the purity check. Imports nothing from the other modules.

- `INTENT_KEYS: dict[str, frozenset[str]]`: every wire key allowed per declared intent, `intent` included.
- `purity_issue(draft: dict) -> str | None`: null if pure, else the first broken rule.

| Intent | Keys besides `intent` |
|---|---|
| `record`, `cancel` | `amount kind categoryIndex note dateISO paymentMethod suggestRecurring` |
| `correct`, `installment` | the same plus `periods` |
| `recurring` | `title amount currency cadence nextChargeDateISO anchorDay categoryIndex paymentMethod note` |
| `account_create`, `account_update` | `accountName accountKind balance isDebt creditLimit statementDay dueDay currency note` |
| `cross_book_transfer` | `amount currency dateISO note sourceBookName sourceAccountName destinationBookName destinationAccountName` |
| `compound_create_transfer` | `amount currency dateISO note sourceBookName sourceAccountName targetName targetKind targetCurrency initialAccountName` |
| `book_create` | `bookName currency initialAccountName initialAccountKind initialBalance initialIsDebt` |

Rules of `purity_issue`, in order:

1. `intent` must be a key of `INTENT_KEYS`. An unknown or missing intent has no schema and fails.
2. No key outside that intent's set, whatever its value, `null` included. The *declared* intent
   counts, not the expected one, so a wrong but self-consistent intent costs only the intent check.
3. `book_create`: if `initialAccountName` is not a non-blank string, none of `initialAccountKind`,
   `initialBalance`, `initialIsDebt` may be present, not even as `null`.
4. `book_create`: `initialIsDebt is True` with `initialAccountKind == "asset"` fails.

A key that belongs to the declared intent may be `null`, except under rule 3. This makes the check a
measure of clean output and in places stricter than what the app accepts. DESIGN.md says so. Only
field names appear here: no prompt wording, limits, evidence rules or normalization.

### `kenledger_parse/scoring.py`

`score_case(draft, expected, case_id) -> (earned, max, issues)` keeps its signature: one point per
declared key, maximum fixed by `expected`, never raises on a bad draft. All 13 existing keys keep
their exact behavior.

| New keys | Pass rule |
|---|---|
| `book_name`, `initial_account_name`, `initial_account_kind`, `target_kind`, `target_name`, `target_currency`, `source_book_name`, `source_account_name`, `destination_book_name`, `destination_account_name`, `account_name`, `account_kind` | Exact string equality with the mapped wire field |
| `initial_balance`, `balance`, `credit_limit` | Same decimal comparison as `amount` |
| `statement_day`, `due_day` | Strict integer equality |
| `initial_is_debt`, `is_debt` | Actual value is a JSON boolean and equal. `0`, `1` and `"true"` fail |
| `category_index_in` | `categoryIndex` is a strict integer contained in the list |
| `currency_null`, `book_name_null`, `initial_account_name_null`, `initial_account_kind_null`, `initial_balance_null`, `initial_is_debt_null`, `target_currency_null` | Same rule as `amount_null`: absent or null, and a non-empty `intent` |
| `forbid_keys` | None of the listed keys is present, even as `null`, and a non-empty `intent` |
| `allowed_keys` | Every key of the answer is in the list, and a non-empty `intent` |
| `strict_intent_schema` | `purity_issue(draft)` is null |

The non-empty intent condition keeps `{}` from collecting points for saying nothing.

`is_valid_draft` gains the type of every new wire field: strings for names, kinds and currencies;
finite numbers for `balance`, `initialBalance`, `creditLimit`; integers for `statementDay`, `dueDay`;
booleans for `isDebt`, `initialIsDebt`. Null still counts as absent and unknown keys are still ignored
here; purity is the strict checks' job.

`diagnose(draft: object, expected: dict) -> dict[str, tuple[int, int]]` returns `(passed, total)` for
exactly these groups, using the same per-key check as `score_case`:

| Group | Expectation keys | Unit |
|---|---|---|
| `intent` | `intent`, `intent_in` | one per key |
| `field` | every value key and every `*_null` key | one per key |
| `null_guard` | every `*_null` key (a subset of `field`) | one per key |
| `strict_schema` | `forbid_keys`, `allowed_keys`, `strict_intent_schema` | one per request: total 1 if any is declared, passed 1 only if all declared ones pass |

- `must_be_valid_object` is in no group. It is structural, not a field, and `schema_valid_rate`
  already measures it for every request. It keeps its point in `accuracy_pct`.
- An answer that is not an object, or no answer, passes nothing: every total stays, every passed is 0.

### `kenledger_parse/fixtures.py`

`_is_usable_value` keeps its rule, refuse a value whose check could never pass or never fail:

- `*_null`, `must_be_valid_object`, `strict_intent_schema`: only `true`.
- `initial_is_debt`, `is_debt`: a boolean.
- `statement_day`, `due_day`: an integer, not a boolean. Money keys: a finite number, not a boolean.
- `category_index_in`: non-empty list of integers, no booleans.
- `forbid_keys`, `allowed_keys`: non-empty list of non-empty strings. `allowed_keys` must contain
  `intent`, and `forbid_keys` must not, because no scorable answer could satisfy the opposite.
- Error messages name the case number and key, never a value.

### `benchmarks/`

- `__init__.py`: `HARNESS_VERSION = 2`, `SCHEMA_VERSION = 2`.
- `suites.py`: `Suite` gains `diagnose: Callable[[object, dict], dict] | None`. Kenotex: `None`.
  KenLedger: `kenledger_scoring.diagnose`. Suite labels, digests and scorers do not change.
- `metrics.py`: `CHECK_GROUPS = ("intent", "field", "null_guard", "strict_schema")`. `Sample` gains a
  last field `checks: Mapping[str, Sequence[int]] | None = None`, so existing positional calls stay
  valid. The four fields are appended to `MEASURED_FIELDS` after `leak_prevention_pass`, in the order
  `intent_accuracy_pct`, `field_accuracy_pct`, `hallucination_rate`, `strict_schema_pass_rate`.
- `runner.py`: each row gains `checks`, null for a suite without `diagnose`. No answer, or a scorer
  or diagnose exception, records the counters of a missing answer. A paid run never ends over them.
- `raw_documents.py` (new): the raw-document validation section moves out of `publish.py`, which is at
  461 of 500 lines. First a pure move in its own commit, then the changes. It owns
  `RAW_SCHEMA_VERSION = 2`, which the runner also uses, and `PublishError`, which `publish` re-exports.
- `publish.py`: passes `checks` into `Sample`. `_check_same_spec` also compares the group totals, so a
  case is worth the same diagnostics for every model. Four new Markdown columns after `Bare JSON`:
  `Intent %`, `Field %` (2 decimals), `Hallucination`, `Strict schema` (4 decimals), `-` for null.
- `sanitize.py`: closed types for the four fields (percentage or null, rate or null). For a suite
  without `diagnose` all four must be null.

Raw file version: bumped to 2 instead of kept at 1, because the closed row shape changes. Publishing
accepts exactly raw version 2 and harness version 2. Fail-closed rules for `checks`:

- null exactly when the suite has no `diagnose`, otherwise an object with exactly the four groups;
- each value is a list of two integers, no booleans, `0 <= passed <= total`;
- `null_guard` does not exceed `field` in passed or total; `strict_schema` total is 0 or 1;
- a failed call (`ok` false) has zero passed in every group.

## Metric definitions

`P` and `T` are the sums of passed and total for a group over all requests of a model and suite.

| Field | Value | Null when |
|---|---|---|
| `intent_accuracy_pct` | `round(100 * P / T, 2)` of `intent` | `T == 0` |
| `field_accuracy_pct` | `round(100 * P / T, 2)` of `field` | `T == 0` |
| `hallucination_rate` | `round((T - P) / T, 4)` of `null_guard` | `T == 0` |
| `strict_schema_pass_rate` | `round(P / T, 4)` of `strict_schema` | `T == 0` |

- Failed calls and unusable answers count in all four, as in `accuracy_pct`: they pass nothing. A
  guard on a missing answer is therefore a violation, and a model that only errors has a
  `hallucination_rate` of 1, not 0. Errors must never look like restraint. Read it beside `error_rate`.
- The strict denominator is the requests whose case declares a strict check, not all requests.
- The four fields are diagnostics. They do not enter `meets_threshold` or `pareto_optimal`.

## Fixture export contract: 23 scenario groups

For kenox-server's `dump_kenledger_eval_fixtures`. The server owns prompts, inputs and category
tables; this is the list of behaviors to cover, at least one case each, `id` starting with the group
tag (`a1_`, ...). Every group also declares `intent` and `strict_intent_schema: true`. Discounts and
AA/advances are handled on the client and stay out of `/v1/parse` fixtures.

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

## Board migration

One-off, not committed as code. Load the committed JSON, set `schema_version` to 2, append the four
null fields after `leak_prevention_pass` in each of the 10 `kenotex_parse` rows, then write
`dump_board(board)` and `render_markdown(board)`. `generated_at`, `harness_version: 1`, the digest and
every existing value stay as they are. Proof: with the new keys removed and the version reset, the
parsed board equals `git show d543810:published/leaderboard.json`, and `--check` passes.

## Documentation

- `published/SCHEMA.md`: version 2, the four fields with range, direction, null meaning and
  failed-call rule, a note on what changed from version 1, and an example that passes the validator
  with values for KenLedger and nulls for Kenotex, harness version 2.
- `benchmarks/DESIGN.md`: all expectation keys, wire table, purity rules, groups, metrics, raw version
  2, the export contract above, `raw_documents.py`, new test IDs. Remove the stale claim that no live
  run has happened. The v1 agreement stays verbatim, with a pointer to this plan.
- `README.md` and `README.zh-CN.md`: one short mention of the diagnostics, in both languages. The
  statement that the server has no KenLedger export yet stays true and stays in.
- `AGENTS.md`: only lines that become false. The CNY 6 rule is unchanged.

## Acceptance plan

All offline, synthetic text only. Red owns `test_*.py` acceptance files, Blue owns `test_unit_*.py`.

| ID | File | Proves |
|---|---|---|
| KL3 | `kenledger_parse/test_scoring.py` | Each new key passes and fails; bool, int and string confusion refused; the 13 old keys unchanged; `is_valid_draft` types for every new field |
| KL4 | `kenledger_parse/test_wire.py` | Null cross-intent and unknown keys refused per intent; own null keys allowed; unknown intent; `initialAccountName` dependency, also with nulls and blank names; asset with debt |
| KL5 | `kenledger_parse/test_scenarios.py` | All 23 groups: a clean answer earns every point, and a typical wrong answer loses exactly the named keys |
| KL6 | `kenledger_parse/test_scoring.py` | `diagnose` groups, one strict unit per request, missing answer keeps totals and passes nothing, agreement with `score_case` |
| KL7 | `kenledger_parse/test_fixtures.py` | Usable and unusable values of every new key; `intent` rule of the key lists; messages quote nothing |
| SU2 | `benchmarks/test_suites.py` | `diagnose` is None for Kenotex and the scorer's own function for KenLedger; group names equal `CHECK_GROUPS` |
| ME4 | `benchmarks/test_metrics.py` | Hand-computed values and rounding of the four fields; null without checks; failed calls; no effect on threshold and Pareto |
| RU2 | `benchmarks/test_runner.py` | Raw version 2; counters per suite; failed call and scorer exception |
| PU2 | `benchmarks/test_publish.py` | Four fields end to end; every malformed `checks` refused with old files untouched; differing totals refused; old raw and harness versions refused; Markdown columns |
| SA2 | `benchmarks/test_sanitize.py` | Range, type and missing-key refusals; non-null diagnostics on Kenotex refused; schema version 1 refused |
| RE1 | `benchmarks/test_repo_contract.py` | Existing checks: committed board, SCHEMA example and field names, 500 lines, stdlib only, no shadowing |

Existing tests that must change because the contract does, and only for that: raw and board versions,
raw row shape, and complete metric rows in `test_publish.py`, `test_runner.py`, `test_sanitize.py`,
`test_unit_publish.py`, `test_unit_sanitize.py`; the full key set in `test_unit_scoring.py`. Nothing
under `kenotex_parse/`, `planning/` or `benchmarks/models.json` may appear in the diff.

Full command, from the repo root:

```bash
python3 -m unittest discover -s kenotex_parse -p 'test_*.py' && python3 -m unittest discover -s planning -t . && python3 -m unittest discover -s kenledger_parse -p 'test_*.py' && python3 -m unittest discover -s benchmarks -p 'test_*.py' && python3 -m benchmarks.publish --check
```

Baseline at `d543810`: 22, 17, 15 and 158 tests pass, and the board is valid.

## Implementation order

1. Pure move of raw validation into `raw_documents.py`; suite stays green.
2. Contract commit: stubs for `wire.py` and `diagnose`, `Suite.diagnose`, `Sample.checks`, `CHECK_GROUPS`.
3. Red writes KL3 to KL7, SU2, ME4, RU2, PU2 and SA2 from this document. Blue implements scorer, wire
   and fixtures, then suites, metrics, runner, publish and sanitize.
4. Version constants, sanitizer shape, board migration and the SCHEMA.md example land in one commit,
   so `--check` never fails between commits.
5. Host finishes DESIGN.md, both READMEs and AGENTS.md, runs the full command and the migration proof.

## Rollout notes and risks

- **Website reader.** The `/benchmark` page in kenotex-web serves its own copy of the board and its
  reader accepts only schema version 1. Merging here changes nothing live, but the v2 file must not be
  copied there until that reader accepts version 2. Separate task, outside this scope.
- **First v2 publish.** A board is rebuilt from the raw files named, and v2 refuses raw files from
  harness 1. Publishing KenLedger alone would drop the 10 Kenotex results, so the first v2 publish
  needs a new Kenotex run too. That costs tokens and is an operator decision, not part of this work.
- **No KenLedger numbers yet.** They need the server export, which does not exist yet.
- **Rollback.** Revert the merge: the version 1 board comes back with it. No stored data is involved.
