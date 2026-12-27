# KenLedger `split_replace v1` (Group E): locked plan

Status: approved for implementation (authorized in the launch brief). Baseline: `050173b`. Tier: tdd.
Target: `main`. Plan document only; the durable rules move into `benchmarks/DESIGN.md` during
implementation.

Goal: Extend KenxBench's kenledger_parse suite (`kenledger_parse/wire.py`, `kenledger_parse/scoring.py`, `kenledger_parse/fixtures.py`, `benchmarks/DESIGN.md`, `benchmarks/__init__.py`, and offline unit/scenario tests) to implement the frozen `split_replace v1` cross-repo contract (Group E: historical transaction 1-to-N split-replacement + anti-overtrigger negative cases), keeping all model capability evaluation unified inside KenxBench.

The next three sections are the agreement with the product owner, kept verbatim. Review boundaries
come from them. Everything after them is the design that implements it.

## Locked Decisions

1. Strict Public Repo Boundary: Never commit private production prompts, server code, or real user utterances into public KenxBench. `benchmarks/DESIGN.md` and unit/scenario tests must use only abstract Group E rules and synthetic test cases (never copy real user text or private server prompts).
2. Frozen `split_replace v1` Wire Schema & Purity (`kenledger_parse/wire.py` & `is_valid_draft`):
   - Add `"split_replace"` to `INTENT_KEYS` with top-level keys `frozenset({"intent", "target", "replacements"})`.
   - `purity_issue(draft)` for `intent == "split_replace"` MUST enforce:
     * Top-level keys MUST be a subset of `{"intent", "target", "replacements"}` AND both `"target"` and `"replacements"` MUST be present.
     * `target` MUST be a `dict` with at least 1 key whose value is not `None`, ALL keys in `target` MUST belong to `{"dateISO", "note", "categoryIndex", "kind", "amount", "paymentMethod"}` (foreign keys fail even when mapped to `null`), and present non-null field values must have valid JSON types (`dateISO`/`note`/`kind`/`paymentMethod` strings; `amount` finite number not bool; `categoryIndex` int not bool).
     * `replacements` MUST be a `list` with `2 <= len(replacements) <= 10`, where every item is a `dict` whose keys ALL belong to `{"amount", "kind", "categoryIndex", "note", "dateISO", "paymentMethod"}` (foreign keys fail even when mapped to `null`), with required positive finite numeric `amount` (not bool, `> 0`) and required `kind` in `("expense", "income", "transfer")`, and valid JSON types for optional present non-null fields (`dateISO`/`note`/`paymentMethod` strings; `categoryIndex` int not bool).
   - `is_valid_draft(draft)` in `kenledger_parse/scoring.py` must also validate nested `target` and `replacements` structure/field types cleanly (keeping existing non-`split_replace` draft validation intact).
3. Seven New `EXPECTATION_KEYS` (`kenledger_parse/scoring.py` & `kenledger_parse/fixtures.py`), preserving all 43 existing keys unchanged (prefixed with `split_target_*` to avoid colliding with `compound_create_transfer`'s `target_kind`/`target_name`/`target_currency`):
   - `split_target_date`: `YYYY-MM-DD` string; checks `draft.get("target")` is a dict and `draft["target"].get("dateISO") == expected`.
   - `split_target_note_contains`: non-empty string or non-empty list of non-empty strings; case-insensitive substring check on `draft["target"].get("note")`.
   - `split_target_kind`: non-empty string; checks `draft["target"].get("kind") == expected`.
   - `split_target_category_index_in`: non-empty list of ints (not bool); checks `draft["target"].get("categoryIndex")` equals one of `expected` (int, not bool).
   - `split_target_amount_null`: flag (`true`); null-guard check (`_has_intent(draft)` and `isinstance(draft.get("target"), dict)` and `draft["target"].get("amount") is None`) — MUST be counted in BOTH `null_guard` (hallucination_rate) and `field` (field_accuracy_pct) diagnostic groups in `diagnose()`!
   - `replacements_count`: integer `>= 2` (not bool); checks `isinstance(draft.get("replacements"), list) and len(draft["replacements"]) == expected`.
   - `replacements_match`: non-empty list of item-expectation dicts (each non-empty dict; allowed per-item keys: `kind` [non-empty str], `amount` [finite number not bool, Decimal equality comparison], `payment_method` [non-empty str checking `paymentMethod`], `note_contains` [non-empty str or non-empty list of non-empty strs, case-insensitive on `note`], `category_index_in` [non-empty list of ints not bool checking `categoryIndex`], `date` [`YYYY-MM-DD` checking `dateISO`], `date_null` [`true` checking `dateISO is None`], `payment_method_null` [`true` checking `paymentMethod is None`]); checks `isinstance(draft.get("replacements"), list) and len(draft["replacements"]) == len(expected)` and there exists a 1-to-1 bijection (order-independent bipartite matching) between `expected` item specs and `draft["replacements"]` items where every spec matches its paired dict item! Validate all `replacements_match` item keys & values in `fixtures.py` (`_is_usable_value`) so unusable specs fail closed at load time.
   - All 7 new keys count in `field` diagnostics in `diagnose()`, and `split_target_amount_null` additionally counts in `null_guard` diagnostics.
4. Group E Abstract Contract & Synthetic Tests (`benchmarks/DESIGN.md`, `kenledger_parse/test_scenarios.py`):
   - Document Group E (`E1` historical 1-to-N split-replacement; `E2` single-entry correction anti-overtrigger with `forbid_keys: ["target", "replacements"]`; `E3` single-entry cancellation anti-overtrigger with `forbid_keys: ["target", "replacements"]`) in `benchmarks/DESIGN.md` using abstract descriptions only.
   - Add synthetic scenario tests for E1, E2, E3 in `kenledger_parse/test_scenarios.py`.
5. Versioning & Compatibility:
   - Bump `HARNESS_VERSION` from `2` to `3` in `benchmarks/__init__.py` (per `AGENTS.md`: scoring change bumps `HARNESS_VERSION`).
   - Keep `SCHEMA_VERSION = 2` UNCHANGED and leave existing `published/leaderboard.json` & `published/leaderboard.md` untouched (valid under `board["harness_version"] <= HARNESS_VERSION`).

## Non-Goals

- Do NOT modify `kenox-server`, `bookenp`, or `kenotex-web`.
- Do NOT commit private prompts, real user utterances, API keys, or raw result JSON.
- Do NOT run live paid API calls or overwrite `published/leaderboard.json`.
- Do NOT alter existing 43 `kenledger_parse` `EXPECTATION_KEYS`, `kenotex_parse/`, `planning/`, or `benchmarks/models.json`.
- Keep all Python modules Python 3.10+ stdlib only, under 500 lines each, and never shadowing stdlib module names.

## Remaining Assumptions

- `split_target_amount_null` fails if `draft.get("target")` is missing/non-dict or `intent` is empty (preventing empty/malformed answers from earning null-guard credit).
- `replacements_match` rejects duplicate/ambiguous non-bijective greedy traps by using exact bipartite/backtracking matching (for `N <= 10`, exact matching is instantaneous).

## Facts checked at the baseline

- The scorer has exactly 43 expectation keys: 29 value, 10 null, 3 strict and `must_be_valid_object`.
  None of the seven new names exists yet. After this change there are 50.
- The full command passes: 22, 17, 37 and 186 tests, and the board is valid.
- With only `HARNESS_VERSION` set to 3, one test fails, `test_v2_version_constants` in
  `benchmarks/test_runner.py`, which states the version tuple. `publish --check` still passes.
- `benchmarks/` sees the new keys only through `score_case` and `diagnose`. Raw validation already
  requires `null_guard` to fit within `field`, which holds when the new null key counts in both.
- No locked decision conflicts with the code. No product question is open.

## Design

```
wire.py      type predicates, nested field tables, purity rules        (imports no sibling)
   ^
scoring.py   seven checks, item matching, structural check, groups     (imports wire)
   ^
fixtures.py  usable-value rules, also per replacement item             (imports scoring)
```

No new module. `benchmarks/` changes only in the version constant, the design document and one test.

### `kenledger_parse/wire.py`

- The four predicates `_is_text`, `_is_integer`, `_is_number`, `_is_bool` move here from `scoring.py`
  without the underscore, because purity now needs them and `scoring` already imports `wire`.
  Behavior is unchanged. `fixtures.py` keeps its own `_is_text`, which means *non-empty* text.
- `INTENT_KEYS["split_replace"] = {"intent", "target", "replacements"}`. `target` and `replacements`
  thereby become foreign keys for every other intent, without further code.
- Two tables, wire field to type predicate, are the only list of nested fields:
  `TARGET_FIELDS` and `REPLACEMENT_FIELDS`. Both hold `amount`, `kind`, `categoryIndex`, `note`,
  `dateISO` and `paymentMethod` today. They stay two names because the contract states them separately.
- `has_field_types(record, fields) -> bool`: every listed field is absent, null or of its type.
  The structural check and the purity check both use it.
- `purity_issue` gets a branch for `split_replace`, after the existing two generic rules:
  1. `target` and `replacements` are both present.
  2. `target` is an object, holds no key outside its table (null included), has at least one non-null
     value, and every non-null value has its type.
  3. `replacements` is a list of 2 to 10 entries.
  4. Every entry is an object without foreign keys (null included), with `amount` a finite number
     above zero, `kind` one of `expense`, `income`, `transfer`, and every other non-null value of its type.

An own optional key may be null. An own required key (`amount`, `kind` of an entry) may not.
Issue texts name the rule and never quote a value or an unknown key.

### `kenledger_parse/scoring.py`

| Key | Reads | Rule |
|---|---|---|
| `split_target_date` | `target.dateISO` | `_text_equals` |
| `split_target_note_contains` | `target.note` | `_note_contains` |
| `split_target_kind` | `target.kind` | `_text_equals` |
| `split_target_category_index_in` | `target.categoryIndex` | `_integer_in` |
| `split_target_amount_null` | `target.amount` | non-empty intent, `target` is an object, `amount` absent or null |
| `replacements_count` | `replacements` | a list of exactly that length |
| `replacements_match` | `replacements` | a list as long as the expected one, with a perfect matching |

- The keys live in their own tables (`_TARGET_CHECKS`, `_TARGET_NULL_CHECKS`, `_REPLACEMENT_CHECKS`)
  beside `_VALUE_CHECKS` and `_NULL_CHECKS`, so the 43 existing entries do not change. They reuse the
  existing comparison functions. A `target` that is not an object fails all five target keys.
- Item keys map to wire fields the same way: `kind`, `amount`, `payment_method`, `note_contains`,
  `category_index_in`, `date`, `date_null`, `payment_method_null`. The set of names is exported as
  `ITEM_KEYS`, and the loader uses it. An entry that is not an object fits no spec.
- Matching uses augmenting paths (Kuhn), not greedy assignment and not plain backtracking: it is exact
  and stays polynomial for any list a model may return. Order never matters. One entry satisfies at most
  one spec, so two equal specs need two entries.
- Lengths are compared first. A missing or surplus entry fails `replacements_match` as a whole; there is
  no partial credit inside the key. `replacements_count` is the separate, softer signal.
- `diagnose`: all seven keys count in `field`, and `split_target_amount_null` also in `null_guard`. None is
  an intent or strict key.
- `is_valid_draft`: for a draft that declares `split_replace`, also require `target` to be an object and
  `replacements` to be a list of objects, with the right type for each known nested field that is
  present and not null. Counts, required fields, positive amounts, kind names and foreign keys stay out:
  they are purity rules, just as unknown top-level keys are today. For any other declared intent the
  result is exactly what it was, so a stray `target` costs the strict check, not `schema_valid_rate`.
- A bad draft never raises, nested or not: odd containers, NaN, huge integers, unhashable values.

### `kenledger_parse/fixtures.py`

`_is_usable_value` keeps its rule, refuse a value whose check could never pass or never fail:

| Key | Usable value |
|---|---|
| `split_target_date` | `YYYY-MM-DD` text, same pattern as `date` |
| `split_target_note_contains` | non-empty text, or a non-empty list of it |
| `split_target_kind` | non-empty text |
| `split_target_category_index_in` | non-empty list of integers, no booleans |
| `split_target_amount_null` | `true` |
| `replacements_count` | integer of at least 2, no boolean |
| `replacements_match` | non-empty list of non-empty objects whose keys are all in `ITEM_KEYS` and whose values are usable by the rule of the same key |

- Item values go through the same function, so `amount`, `date` and the rest cannot drift from the
  top-level rule. `payment_method` is non-empty text and `payment_method_null` is a flag.
- One spec may not combine `date` with `date_null`, or `payment_method` with `payment_method_null`. No entry
  could satisfy both, so the whole key could never be earned.
- `payment_method` and `payment_method_null` remain unknown as top-level expectation keys.
- Messages name the case number and the top-level key, never an item key or value.

### `benchmarks/`

`HARNESS_VERSION = 3`. `SCHEMA_VERSION` and `RAW_SCHEMA_VERSION` stay 2. No metric, field, runner,
publisher or sanitizer change. `published/` is not touched, `SCHEMA.md` included, because no field changes.

## Group E for the fixture export contract

Added to the table in `benchmarks/DESIGN.md`, which then has 26 behaviors. As in every group, each case
also declares `intent` and `strict_intent_schema: true`.

| Group | Situation | Keys to declare |
|---|---|---|
| **E** | **Split replacement and its traps** | |
| E1 | One past entry is replaced by several entries, and its old total is not stated | `split_target_date`, `split_target_note_contains`, `split_target_kind`, `split_target_category_index_in`, `split_target_amount_null`, `replacements_count`, `replacements_match` |
| E2 | A correction of a single entry is not a split | `intent` is `correct`, the corrected field, `forbid_keys` with `target`, `replacements` |
| E3 | A cancellation of a single entry is not a split | `intent` is `cancel`, `forbid_keys` with `target`, `replacements` |

An E1 case declares a target key only if its input states that fact. The set over all E1 cases covers all seven.

## Documentation

- `benchmarks/DESIGN.md`: harness version 3 and a pointer to this plan; the seven keys and the item keys;
  matching rule; purity rules and wire table row; structural check for `split_replace`; `null_guard` text
  names the new key; Group E and the count of 26; acceptance IDs below. Descriptions stay abstract.
- The same file says the server export does not exist yet, but the committed board already holds 31 KenLedger
  cases. Correct that one statement, since Group E extends the export it talks about.
- `AGENTS.md`, `README.md`, `README.zh-CN.md`: no change needed for this contract. Both READMEs carry the same
  outdated export sentence. That is older than this work and is reported, not fixed here.

## Acceptance plan

All offline, invented text only. Red owns `test_*.py` acceptance files, Blue owns `test_unit_*.py`.

| ID | File | Proves |
|---|---|---|
| KL8 | `kenledger_parse/test_wire.py` | A minimal and a full `split_replace` are pure. Refused: either container missing, null or of the wrong type; empty or all-null target; foreign key in the top level, target or an entry, also as null; 0, 1 and 11 entries (2 and 10 pass); entry not an object; amount missing, null, zero, negative, boolean, text, NaN or infinite; kind missing, null or unknown; wrong type of every optional field. Null own optional fields pass. `target` and `replacements` are foreign to all ten older intents |
| KL9 | `kenledger_parse/test_scoring.py` | Each new key passes and fails, with boolean, integer and text confusion refused. All five target keys fail on a missing or non-object target. The null guard needs a non-empty intent and an object |
| KL10 | `kenledger_parse/test_scoring.py` | Matching: any order; a case where greedy assignment fails but a matching exists; two equal specs against one fitting entry fail; missing and surplus entries fail; non-object entries; each item key passes and fails; `12.30` equals `12.3` |
| KL11 | `kenledger_parse/test_scoring.py` | `is_valid_draft` for `split_replace`: containers and nested types, null as absent, purity-only faults still valid; a stray `target` on another intent changes nothing |
| KL12 | `kenledger_parse/test_scoring.py` | `diagnose`: seven keys in `field`, only the null guard in `null_guard`, none in `intent` or `strict_schema`; a missing answer keeps totals |
| KL13 | `kenledger_parse/test_fixtures.py` | Usable and unusable values of all seven keys and all eight item keys, contradictory pairs, unknown item key; messages quote nothing |
| KL14 | `kenledger_parse/test_scenarios.py` | E1, E2, E3: a clean answer earns every point, a typical wrong answer loses exactly the named keys; the 23 older groups are unchanged |
| RU3 | `benchmarks/test_runner.py` | Versions are harness 3, board 2, raw 2 |
| RE1 | `benchmarks/test_repo_contract.py` | Existing checks, unchanged: committed board, 500 lines, standard library only, no shadowing |

Wrong answers for KL14: E1 returns the right split but copies an invented total into `target.amount` and drops
one entry; E2 and E3 return the right intent plus `target` and `replacements`, both null, which costs
`forbid_keys` and `strict_intent_schema`.

Existing tests that change because the contract does, and only for that:

- `test_wire.py`, `test_unit_wire.py`: one more row in the intent table, and loops that assume every intent is
  pure with one null or text field give `split_replace` a valid target and replacements instead.
- `test_scenarios.py`: 26 groups. `test_runner.py`: harness version 3.
- `test_unit_scoring.py`: the full key set, now 50, and values for the new keys in the group test.

Nothing under `kenotex_parse/`, `planning/`, `published/` or `benchmarks/models.json` may appear in the diff.

Full command, from the repo root:

```bash
python3 -m unittest discover -s kenotex_parse -p 'test_*.py' && python3 -m unittest discover -s planning -t . && python3 -m unittest discover -s kenledger_parse -p 'test_*.py' && python3 -m unittest discover -s benchmarks -p 'test_*.py' && python3 -m benchmarks.publish --check
```

## Implementation order

1. Contract commit: move the predicates; add the intent row, the nested tables and `ITEM_KEYS`; register the seven
   keys with checks that always fail, so the existing suites run against the final names.
2. Red writes KL8 to KL14 and RU3 from this document. Blue implements `wire.py`, then `scoring.py`, then
   `fixtures.py`, then the version constant, with its own unit tests.
3. Host updates `benchmarks/DESIGN.md`, runs the full command, and confirms that the diff against the baseline
   leaves the protected paths alone.

## Rollout notes and risks

- **Next publish.** Publishing refuses raw files from harness 2, so the first board after this change needs a new
  run of every suite that should stay on it. That costs tokens and is an operator decision. The current board
  stays valid and published until then.
- **Export.** Until the server export contains Group E, no board number reflects it. Adding cases changes the
  fixture digest, so KenLedger accuracy before and after is not comparable.
- **An outdated checkout** refuses fixtures with the new keys as unknown. It fails closed instead of skipping them.
- **Stricter than the app.** Purity measures clean output, so it can refuse an answer the app would repair.
- **Rollback.** Revert the merge. No stored data or published file is involved.
