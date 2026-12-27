# KenLedger `multi_record & session_context v1` (Group F): locked plan

Status: approved for implementation (authorized in the launch brief). Baseline: `8cf52e2`. Tier: tdd.
Target: `main`. Plan document only; the durable rules move into `benchmarks/DESIGN.md` during
implementation.

Goal: Extend the `kenledger_parse` suite and its design guide to implement the frozen `multi_record & session_context v1`
contract (Group F): several entries created from one message, a draft of the same session rewritten, edited or
extended over several turns, and negative controls against overtriggering.

The next three sections are the agreement with the product owner, kept verbatim. Review boundaries
come from them. Everything after them is the design that implements it.

## Locked Decisions

1. Strict Public Repo Boundary: Never commit private production prompts, server code, real user utterances, API keys, raw fixture/result JSON, or unnecessary private repo names into public KenxBench. `benchmarks/DESIGN.md`, committed plan docs, and unit/scenario tests must use only abstract Group F contract rules and synthetic test cases.
2. Frozen `multi_record & session_context v1` Wire Schema & Purity (`kenledger_parse/wire.py` & `is_valid_draft`):
   - Add `"multi_record": frozenset({"intent", "records"})` to `INTENT_KEYS`.
   - `purity_issue(draft)` for `intent == "multi_record"` MUST enforce:
     * Top-level keys MUST be exactly `{"intent", "records"}` (foreign keys fail even when mapped to `null`, and `"records"` MUST be present).
     * `records` MUST be a `list` with `2 <= len(records) <= 10`.
     * Every item in `records` MUST be a `dict` sharing the exact allowed item keys and field type checks as `split_replace`'s `replacements` items: keys subset of `{"amount", "kind", "categoryIndex", "note", "dateISO", "paymentMethod"}` (foreign keys fail even when mapped to `null`), required positive finite numeric `amount` (not `bool`, `> 0`), required `kind` in `("expense", "income", "transfer")`, valid JSON types for optional present non-null fields (`dateISO`/`note`/`paymentMethod` strings; `categoryIndex` int not `bool`), AND `categoryIndex` forbidden when `kind == "transfer"` (note: check `wire.py`'s existing presence-vs-non-null conventions carefully and preserve all existing `split_replace` tests without regressions).
   - `is_valid_draft(draft)` in `kenledger_parse/scoring.py` MUST add `"paymentMethod": is_text` to `_FIELD_TYPES` and validate nested `records` structure/field types when `draft["intent"] == "multi_record"` (preserving all existing validation).
3. Three New `EXPECTATION_KEYS` (`kenledger_parse/scoring.py` & `kenledger_parse/fixtures.py`), preserving all 50 existing keys unchanged:
   - `payment_method` (top-level value check): non-empty string; checks `draft.get("paymentMethod") == expected`.
   - `records_count`: integer `>= 2` (not `bool`); checks `isinstance(draft.get("records"), list) and len(draft["records"]) == expected`.
   - `records_match`: non-empty list of item-expectation dicts reusing the exact per-item schema (`ITEM_KEYS`: `kind`, `amount`, `payment_method`, `note_contains`, `category_index_in`, `date`, `date_null`, `payment_method_null`) and exact 1-to-1 order-independent bipartite matching helper of `replacements_match`; checks `isinstance(draft.get("records"), list) and len(draft["records"]) == len(expected)` and exact bijection between expected specs and `draft["records"]` items.
   - All 3 new keys count in `field` diagnostics in `diagnose()`.
   - `fixtures.py` validates `records_count` (`int >= 2`, not `bool`), `records_match` (same `_is_usable_spec` validator as `replacements_match`), and top-level `payment_method` (non-empty string) fail-closed.
   - Group F session-context `input` remains a JSON string (`{"text": ..., "currentDate": ..., "sessionContext": {...}}`), requiring zero changes to `fixtures.py`'s `input` string check or `runner.py`.
4. Group F Abstract Contract & Synthetic Tests (`benchmarks/DESIGN.md`, `kenledger_parse/test_scenarios.py`):
   - Document Group F (`F1..F6`) abstractly in `benchmarks/DESIGN.md` and add synthetic scenario tests in `kenledger_parse/test_scenarios.py`:
     * `F1 (f1_)`: Single-message multi-entry creation (`intent: "multi_record"`, `strict_intent_schema: true`, `records_count`, `records_match`).
     * `F2 (f2_)`: Same-session `N->1` consolidation/rewrite with `sessionContext` (`intent: "record"`, `strict_intent_schema: true`, `kind`, `amount`, `payment_method`, `category_index_in`, `forbid_keys: ["records", "target", "replacements"]`).
     * `F3 (f3_)`: Same-session `N->N` targeted single-item update with `sessionContext` (`intent: "multi_record"`, `strict_intent_schema: true`, `records_count`, `records_match`).
     * `F4 (f4_)`: Same-session `N->N` append new entry with `sessionContext` (`intent: "multi_record"`, `strict_intent_schema: true`, `records_count`, `records_match`).
     * `F5 (f5_)`: Negative control — single new entry stays `record` (`intent: "record"`, `strict_intent_schema: true`, `kind`, `amount`, `payment_method`, `forbid_keys: ["records", "target", "replacements"]`).
     * `F6 (f6_)`: Negative control — historical split stays `split_replace` (`intent: "split_replace"`, `strict_intent_schema: true`, `split_target_date`, `split_target_note_contains`, `split_target_amount_null`, `replacements_count`, `replacements_match`, `forbid_keys: ["records"]`).
5. Versioning & Compatibility:
   - Bump `HARNESS_VERSION` from `3` to `4` in `benchmarks/__init__.py` (per `AGENTS.md`: scoring changes bump `HARNESS_VERSION`).
   - Keep `SCHEMA_VERSION = 2` UNCHANGED and leave existing `published/leaderboard.json` and `published/leaderboard.md` untouched (valid under `board["harness_version"] <= HARNESS_VERSION`).

## Non-Goals

- Do NOT modify any external repository.
- Do NOT commit private prompts, real user utterances, API keys, or raw fixture/result JSON.
- Do NOT run live paid API calls or overwrite `published/leaderboard.json`.
- Do NOT alter existing 50 `kenledger_parse` `EXPECTATION_KEYS`, `kenotex_parse/`, `planning/`, or `benchmarks/models.json`.
- Keep all Python modules Python 3.10+ stdlib only, under 500 lines each, and never shadowing stdlib module names.

## Remaining Assumptions

- Existing `published/leaderboard.json` remains valid until a new live benchmark run is explicitly approved by the user after both PRs land and `/tmp/kenledger_eval_fixtures.json` is re-exported.
- Peer inquiry is authorized in the Step 2 confirmation card: if an exclusive local resource or missing cross-repo fact blocks this task, the coordinator may query one active sibling coordinator and resume with its result.

## Facts checked at the baseline

- The scorer has exactly 50 expectation keys. None of the three new names is among them. After this change there are 53.
- The full command passes: 22, 17, 74 and 186 tests, and the board is valid.
- The repository documents 26 group tags in A to E. Group F makes it 32. A larger number quoted for A to E counts
  exported cases, since a group may have several.
- `payment_method` exists today only inside an item spec, and two tests state that it is unknown at the top level.
  The contract changes that on purpose. `payment_method_null` stays an item key only.
- An existing acceptance test accepts a `split_replace` whose `transfer` entries hold a `categoryIndex`. The transfer rule
  therefore applies to `multi_record` alone.
- A throwaway prototype outside the repository broke only the six existing tests listed under
  [Existing tests that change](#existing-tests-that-change), and `publish --check` still passed with harness version 4.
- No locked decision conflicts with the code. No product question is open.

## Design

```
wire.py      intent row, shared entry rules, transfer rule              (imports no sibling)
   ^
scoring.py   three checks, shared matching, structural check, groups    (imports wire)
   ^
fixtures.py  usable-value rules for the three keys                      (imports scoring)
```

No new module. `benchmarks/` changes only in the version constant, the design document and one test.

### `kenledger_parse/wire.py`

- `INTENT_KEYS["multi_record"] = {"intent", "records"}`. `records` thereby becomes a foreign key for every other
  intent, `split_replace` included, without further code.
- The entry rules inside `_split_issue` (list of 2 to 10, each an object, no foreign key, types, positive amount, known kind)
  move into one helper that both intents call. Items use `REPLACEMENT_FIELDS`; there is no second field table. The
  behavior and the first broken rule for `split_replace` stay the same. The issue text may name the list.
- `multi_record` adds one rule after the shared ones: an entry of kind `transfer` has no `categoryIndex`.

**Null `categoryIndex` on a transfer.** Presence counts, so `"categoryIndex": null` on a `transfer` entry fails too. The
wire module has one other key that is allowed or not depending on a sibling value, the initial account of `book_create`,
and there a null fails as well. `forbid_keys` uses the word the same way. For `expense` and `income` entries a null
`categoryIndex` stays fine, as every own optional key does. This costs `strict_intent_schema` only; the answer is still a
valid draft, and `records_match` is unaffected.

Issue texts name the rule and never quote a value or an unknown key.

### `kenledger_parse/scoring.py`

| Key | Reads | Rule |
|---|---|---|
| `payment_method` | `paymentMethod` | `_text_equals` |
| `records_count` | `records` | a list of exactly that length |
| `records_match` | `records` | a list as long as the expected one, with a perfect matching |

- `payment_method` joins `_VALUE_CHECKS`, and the item table takes it from there like its other keys, so the two cannot drift.
  `ITEM_KEYS` keeps its eight names.
- The matching function serves both `replacements_match` and `records_match` and gets a neutral name. The algorithm does
  not change. An order difference never matters, and one entry satisfies at most one spec.
- `diagnose`: the three keys count in `field` only. None is a null guard, an intent or a strict key.
- `is_valid_draft`: `paymentMethod` must be text when present and not null, for every intent. For a draft that declares
  `multi_record`, `records` must be a list of objects with the right type for each known field that is present and not null.
  Counts, required fields, positive amounts, kind names, foreign keys and the transfer rule stay out: they are purity rules.
  A stray `records` on another intent costs the strict check, not `schema_valid_rate`.
- The `paymentMethod` type also applies to answers in groups A to E. An answer with, say, a list there was counted as valid
  before and is not any more. That is locked decision 2 and one reason for the version bump.
- A bad draft never raises, nested or not.

### `kenledger_parse/fixtures.py`

| Key | Usable value |
|---|---|
| `payment_method` | non-empty text |
| `records_count` | integer of at least 2, no boolean |
| `records_match` | same rule as `replacements_match`, through the same function |

- Messages name the case number and the top-level key, never an item key or value.
- The `input` check does not change. A session context travels inside the string as JSON, and neither the loader nor the runner
  reads it.

### `benchmarks/`

`HARNESS_VERSION = 4`. `SCHEMA_VERSION` and `RAW_SCHEMA_VERSION` stay 2. No metric, field, runner,
publisher or sanitizer change. `published/` is not touched, `SCHEMA.md` included, because no field changes.

## Group F for the fixture export contract

Added to the table in `benchmarks/DESIGN.md`, which then has 32 behaviors. As in every group, each case
also declares `intent` and `strict_intent_schema: true`.

| Group | Situation | Keys to declare |
|---|---|---|
| **F** | **Several entries, session context and their traps** | |
| F1 | One message states several new entries | `intent` is `multi_record`, `records_count`, `records_match` |
| F2 | With a session context of several entries, the message merges them into one | `intent` is `record`, `kind`, `amount`, `payment_method`, `category_index_in`, `forbid_keys` with `records`, `target`, `replacements` |
| F3 | With a session context, the message changes one entry and leaves the others | `intent` is `multi_record`, `records_count`, `records_match` over all entries |
| F4 | With a session context, the message adds an entry | `intent` is `multi_record`, `records_count`, `records_match` over old and new entries |
| F5 | One new entry is not a list | `intent` is `record`, `kind`, `amount`, `payment_method`, `forbid_keys` with `records`, `target`, `replacements` |
| F6 | Splitting a past entry is still a split | `intent` is `split_replace`, `split_target_date`, `split_target_note_contains`, `split_target_amount_null`, `replacements_count`, `replacements_match`, `forbid_keys` with `records` |

For F2 to F4 the case input is a JSON string with `text`, `currentDate` and `sessionContext`. The design guide names these
three keys and nothing of the content of the context.

## Documentation

- `benchmarks/DESIGN.md`: harness version 4 and a pointer to this plan; the three keys; the matching rule for both lists;
  purity rule 6 and a wire table row; the "may be null, except under rules" sentence; the structural check with
  `paymentMethod` and `records`; the `field` group text; Group F and the count of 32; the acceptance IDs below.
- `AGENTS.md`, `README.md`, `README.zh-CN.md`, `published/SCHEMA.md`: nothing in them becomes wrong, so no change.

## Acceptance plan

All offline, invented text only. Red owns `test_*.py` acceptance files, Blue owns `test_unit_*.py`.

| ID | File | Proves |
|---|---|---|
| KL15 | `kenledger_parse/test_wire.py` | A minimal and a full `multi_record` are pure, with 2 and 10 entries. Refused: `records` missing, null or not a list; 0, 1 and 11 entries; entry not an object; foreign key at the top level or in an entry, also as null, with `target`, `replacements` and `suggestRecurring` among them; amount missing, null, zero, negative, boolean, text, NaN or infinite; kind missing, null or unknown; wrong type of every optional field; `transfer` with `categoryIndex`, as a number and as null. Null own optional fields pass on `expense` and `income`. A `split_replace` transfer with `categoryIndex` stays pure. `records` is foreign to all eleven older intents |
| KL16 | `kenledger_parse/test_scoring.py` | `payment_method`, `records_count` and `records_match` pass and fail, with boolean, number and text confusion refused, and with `records` missing or not a list |
| KL17 | `kenledger_parse/test_scoring.py` | `records_match`: any order; a case where greedy assignment fails but a matching exists; two equal specs against one fitting entry fail; missing, surplus and non-object entries fail; each item key passes and fails. It reads `records` and never `replacements`, and the reverse |
| KL18 | `kenledger_parse/test_scoring.py` | `is_valid_draft`: `paymentMethod` type for old and new intents, null as absent; `records` container and nested types; purity-only faults stay valid; a stray `records` on another intent changes nothing |
| KL19 | `kenledger_parse/test_scoring.py` | `diagnose`: the three keys in `field` and in no other group; a missing answer keeps totals |
| KL20 | `kenledger_parse/test_fixtures.py` | Usable and unusable values of the three keys and, inside `records_match`, of all eight item keys, contradictory pairs and an unknown item key; messages quote nothing; `payment_method_null` stays unknown at the top level; an `input` that is a JSON string with a session context loads unchanged |
| KL21 | `kenledger_parse/test_scenarios.py` | F1 to F6: a clean answer earns every point, a typical wrong answer loses exactly the named keys; the 26 older groups are unchanged |
| RU4 | `benchmarks/test_runner.py` | Versions are harness 4, board 2, raw 2 |
| RE1 | `benchmarks/test_repo_contract.py` | Existing checks, unchanged: committed board, 500 lines, standard library only, no shadowing |

Wrong answers for KL21:

| Group | Typical wrong answer | Keys lost |
|---|---|---|
| F1 | One of three entries is missing | `records_count`, `records_match` |
| F2 | A right merged entry that also carries `records` as null | `forbid_keys`, `strict_intent_schema` |
| F3 | The change lands on the wrong entry | `records_match` |
| F4 | Only the new entry is returned | `records_count`, `records_match`, `strict_intent_schema` |
| F5 | The right entry plus `records`, `target` and `replacements` as null | `forbid_keys`, `strict_intent_schema` |
| F6 | The right split plus `records` as null | `forbid_keys`, `strict_intent_schema` |

### Existing tests that change

Only because the contract does, and only for that:

- `test_wire.py`: one more row in the intent table; the loop over own keys skips `multi_record` as it skips `split_replace`, and
  the loop over foreign keys gives it a valid base draft.
- `test_unit_wire.py`: the loop over all intents gives `multi_record` a valid draft, as it does for `split_replace`.
- `test_unit_scoring.py`: the full key set, now 53; `payment_method` is no longer among the item-only keys.
- `test_fixtures.py`: the test for item-only payment keys keeps `payment_method_null` and drops `payment_method`.
- `test_scenarios.py`: 32 groups. `test_runner.py`: harness version 4.

All other existing tests pass unedited. Nothing under `kenotex_parse/`, `planning/`, `published/` or
`benchmarks/models.json` may appear in the diff.

Full command, from the repo root:

```bash
python3 -m unittest discover -s kenotex_parse -p 'test_*.py' && python3 -m unittest discover -s planning -t . && python3 -m unittest discover -s kenledger_parse -p 'test_*.py' && python3 -m unittest discover -s benchmarks -p 'test_*.py' && python3 -m benchmarks.publish --check
```

## Implementation order

1. Contract commit: add the intent row, and register the three keys with checks that always fail, so the existing suites
   run against the final names.
2. Red writes KL15 to KL21 and RU4 from this document. Blue implements `wire.py`, then `scoring.py`, then
   `fixtures.py`, then the version constant, with its own unit tests.
3. Host updates `benchmarks/DESIGN.md`, runs the full command, and confirms that the diff against the baseline
   leaves the protected paths alone.

## Rollout notes and risks

- **Next publish.** Publishing refuses raw files from harness 3, so the first board after this change needs a new
  run of every suite that should stay on it. That costs tokens and is an operator decision. The current board
  stays valid and published until then.
- **Export.** Until the fixture export contains Group F, no board number reflects it. Adding cases changes the
  fixture digest, so KenLedger accuracy before and after is not comparable.
- **An outdated checkout** refuses fixtures with the new keys as unknown. It fails closed instead of skipping them.
- **Stricter than the app.** Purity measures clean output, so it can refuse an answer the app would repair, such as a
  null category on a transfer.
- **Rollback.** Revert the merge. No stored data or published file is involved.
