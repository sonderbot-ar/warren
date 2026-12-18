# Backlog #917: the type check widens to cases, news and market

Status: merged (dec.17.2026) as v0.10.158, PR #919, merge `e7ef055`; gatekeeper GO with no blocking items (its non-blocking notes 1, 2 and 4 fixed in the PR; note 3, a typo'd `pandas.*` submodule, is the known cost in Step 1.2). Branch `backlog-917-mypy-widen`. Follow-up to #905 (v0.10.157, PR #916; design in `docs/designs/backlog-905-type-check.md`).

## Problem

CI's `mypy` step reads only `shared_kernel/` and `domains/llm/`. #917 asks to widen it one domain at a time, smallest first, with each finding fixed the way #905 did (types written down; a behaviour change named and tested). Its table on dec.17.2026: `domains/cases/` 0 errors, `domains/news/` 3, `domains/market/` 5. Suggested first patch: those three together.

Measured on this branch (mypy 2.5.0, the #905 configuration, every pinned dependency installed): 8 findings in 5 files, of which 2 are imports of third-party libraries with no types (pandas, yfinance).

## Plan

**Step 0. This doc.** The change is configuration plus type fixes with one behaviour change on a path real runs do not reach, so the design review is the gatekeeper's PR review (as for the #905 record patches). Exit: doc committed with the code.

**Step 1. The scope, the overrides and the 8 findings (one commit).**

1. `pyproject.toml`: `files` gains `domains/cases`, `domains/news`, `domains/market`.
2. `pyproject.toml`: one `[[tool.mypy.overrides]]` table, `module = ["pandas", "pandas.*", "yfinance", "yfinance.*"]`, `ignore_missing_imports = true`. This is the #905 condition written down ("pandas stays `Any`; no stub hunt"): mypy refuses an untyped import in a checked file (`import-untyped`), and the scope forbids `# type: ignore`. Without it the only routes are `pandas-stubs` (a stub hunt, and it would type every pandas value, against the #905 condition) or an `importlib` dodge that hides the import. This reverses one line of the #905 design (its Step 1 config had no `overrides`, and its round-3 review checked the allow-list refused them); the key is now allowed only in the shape the config test pins. Known cost: a typo'd `pandas.*` submodule import passes mypy (the import itself fails in tests).
3. Findings, all but one types the code already obeyed:
   - `market/store.py` `record_fetch`: `cursor.lastrowid` is `int | None`; after an INSERT sqlite3 always sets it. Returned through `shared_kernel.database.inserted_id` (#905's helper: the id, or `MissingRow` naming the row).
   - `market/erp.py` `equity_risk_premium` (2 findings): read `selected_fetch(...)["content_sha256"]`, which is `Row | None`. **Behaviour:** a new `store.loaded_fetch` returns the fetch or raises `MarketDataError` with code `market_data_not_loaded` (the text and code `require_coverage` and `split_factor` already raised; both now call it). Before, a missing download here was a bare `TypeError`. Real runs never reach it: `annual_total_returns` reads the same download first and refuses earlier.
   - `news/store.py` `ingest_file` (2 findings): `records` written as `list[ArticleRecord]`; the unpack runs `if content is not None` instead of `if not failed`. The two are the same condition (content is set exactly when the download did not fail).
   - `news/cluster.py` `items_as_of`: `items` is `list(earliest.values())` (it was reassigned from a dict view to a list).
   - `market/prices.py` (2): the overrides above.
4. `domains/analysis/reading_rules.md`: a row under version 19 for the new fingerprint (market's modules are in it); no read, selection or derivation changes.
5. Tests: `tests/shared_kernel/test_type_check.py` keeps all five directories in the scope (and so its no-ignore scan covers them), allows the `overrides` key, and pins every override to untyped third-party libraries only, with only `ignore_missing_imports` (never a module of this repository). `tests/market/test_prices.py` checks `loaded_fetch` and `split_factor` name what to load when nothing is loaded.

Exit: `mypy` clean on 39 files; ruff, ruff format and pytest green.

## Alternatives considered

- **`pandas-stubs`.** Types pandas values, which would turn every `DataFrame` access in market into a finding; the #905 review chose `Any` for pandas. Rejected.
- **One domain per patch.** #917 itself suggested these three together: 8 findings, one reviewer pass.
- **An `assert` for `lastrowid`.** Asserts vanish under `python -O`; #905's `inserted_id` already names the row.

## Files

`pyproject.toml`, `domains/market/{store,prices,erp}.py`, `domains/news/{store,cluster}.py`, `tests/shared_kernel/test_type_check.py`, `tests/market/test_prices.py`, `domains/analysis/reading_rules.md`, this doc.

## Product impact

None. No call, field, code, text or number the app reads changes; `webapp/` stays outside the scope. The one behaviour change turns an unreachable bare error into the existing `market_data_not_loaded` refusal, which the app already has words for.

## What is next

`domains/orchestration/` (42 findings) and `webapp/` (4, the front-end team's code: post in `docs/team-sync.md` first), then fundamentals, evaluation and analysis, each its own patch under #917.

---

# Part 2: the type check widens to the pipeline (`domains/orchestration/`)

Status: merged (dec.17.2026) as v0.10.159, PR #921, merge `5e25833`; gatekeeper GO with no blocking items (its note 1, `propose_shocks` reading `run_id` before it knew a variant had events, fixed in the PR; notes 2 and 3 need no change). Branch `backlog-917-mypy-orchestration`.

## Problem

After part 1, `domains/orchestration/` (the M7 pipeline: nodes, graph, report, simulations list, command line) is the next directory #917 names: 42 findings in 5 files on dec.17.2026 (mypy 2.3.1, the part 1 configuration, every pinned dependency installed; LangGraph ships its own types, so no override is needed). They fall in five kinds:

- **State fields an earlier node fills** (19): `run_id`, `cik`, `event_run_id`, `actuals_on` are `X | None` on `PipelineState`, because the state starts empty; a later node passed them on as if filled.
- **Loop variables typed by their first loop** (6): `for v in state.variants` makes `v` a `Literal["named", "masked"]`; a later `for v in some_dict` over `str` keys then mismatches.
- **Empty dicts with no type** (6): `{}` later filled with known shapes.
- **Optional values the control flow already rules out** (9): a stored download time read through the `None`-tolerant parser, a fetch that is only `None` when stale, the pause's question and a finished pipeline's state in the command line, a revenue actual on a reported quarter.
- **Two real gaps** (2): `Deps.edgar` was typed `Callable[[], object]` though it must return an `EdgarClient`; and numpy's fresh seed (`SeedSequence().entropy`) is typed `int | Sequence[int] | None`.

## Plan

**Step 0. This section.** As in part 1, the design review is the gatekeeper's PR review: configuration plus type fixes, and two error types change on paths real runs do not reach.

**Step 1. The scope and the 42 findings (one commit).**

1. `pyproject.toml` `files` gains `domains/orchestration`; `tests/shared_kernel/test_type_check.py` `SCOPE` keeps it there (so its no-`# type: ignore` scan covers it).
2. `state.py` gains `filled(value, name)`: the value, or `PipelineError("the pipeline state has no <name> yet: ...")`. `PipelineError` moves to `state.py` (so `report.py` and `nodes.py` share it without a cycle); `nodes.PipelineError` is the same class, so every `except`/`raises` keeps working. Nodes, the report and the range section read `run_id`, `cik`, `event_run_id`, `actuals_on` through it. **Behaviour:** none on a pipeline the graph runs (nodes run in order, so the field is always filled); a hand-built state missing one now gets a named `PipelineError` instead of `None` reaching SQL or a `TypeError`.
3. `load_fundamentals` reads the company and its newest download through one helper, `_latest_ingest`, before and after an ingest. **Behaviour:** an ingest that stored no row now raises `MissingRow` naming the ticker (before: `TypeError: 'NoneType' object is not subscriptable`). The freshness test is one expression, the same truth table as before.
4. `load_market`: the stored fetch time is read with `_parse_ts` (the column is `NOT NULL`); `if stale or fetch is None` (fetch is `None` only when stale); download keyword arguments typed `dict[str, Any]`, the index's start date put into them.
5. `graph.start`: a seed not given is `secrets.randbits(63)`; before it was `SeedSequence().entropy % 2**63`, which is the OS's 128 random bits cut to 63, the same distribution. Seeds are stored with every pipeline, so nothing stored changes and every run still reproduces from its seed. `montecarlo.save_simulation` has the same line; it moves with the `analysis` patch.
6. Loop variables and empty dicts get their types; `simulations.run_simulations` names its second list `run_sets`; `__main__` names a paused pipeline with no question, or a done one with no state, as a `PipelineError` (`graph` always sets both).
7. Tests (`tests/orchestration/test_nodes.py`): `filled` passes a value (including `0`) and names a missing one; `cluster_events` on a state with no `cik` names it; `nodes.PipelineError` is `state.PipelineError`; an ingest that stores no row raises `MissingRow`.

Exit: `mypy` clean on 48 files; ruff, ruff format and the full pytest suite green.

## Alternatives considered

- **Make the state fields non-optional.** The state is checkpointed after every node and starts empty; required fields would need placeholder values, which are worse than `None`.
- **`assert x is not None`.** Asserts vanish under `python -O`; `filled` names the field (part 1's reason for `inserted_id`).
- **`typing.cast` for the seed.** Hides the `Sequence` case instead of removing it.

## Files

`pyproject.toml`, `domains/orchestration/{state,nodes,graph,report,simulations,__main__}.py`, `tests/orchestration/test_nodes.py`, `tests/shared_kernel/test_type_check.py`, this doc.

## Product impact

None. `webapp/` imports `PipelineError` nowhere (checked), and no call, field, code, text or number the app reads changes.

## What is next (after part 2)

`webapp/` (4 findings, the front-end team's code: post in `docs/team-sync.md` first), then fundamentals (74), evaluation (124), analysis (188), each its own patch under #917.

---

# Part 3: the type check widens to the filings layer (`domains/fundamentals/`)

Status: merged (dec.18.2026) as v0.10.160, PR #923, merge `5b73487`; gatekeeper GO with no blocking items (its note 2, name the two callers of `_with_changes`, fixed; note 1, a `revenue_parts._axis_dict` check on `view.filing` that can no longer be false, left as harmless). Branch `backlog-917-mypy-fundamentals`.

## Problem

After part 2, the next directory #917 names that is engine code is `domains/fundamentals/` (SEC filings: ingest, facts, quality report, revenue parts). `webapp/` (4 findings) is the front-end team's code and waits for its lead. Measured on this branch (mypy 2.5.0, the part 2 configuration, every pinned dependency installed): 74 findings in 7 files, no new third-party library, so no new override. They fall in four kinds:

- **Optional values the control flow already rules out** (46): a derived quarter's parts each carry a filing and a cut-off; a fact placed in the fiscal calendar has a fiscal period as well as a year; a quarter kept on its own tag carries its check; a gap is computed whenever a total is; a year-earlier result exists whenever its period does.
- **Fields typed wider than any value they hold** (14): `AxisView.tag` and `AxisView.filing` were `X | None`, but both constructors always set them; now `str` and `Row`.
- **Variables reused with another type** (9): a loop variable or `params` dict reused for a second shape (`concepts.py`, `quality.py`, `__main__.py`, `revenue_parts.py`).
- **Defaults and inferred types** (5): `FilingDates(dates=())`, `_left_out(used=frozenset())` on a `set` parameter, two empty lists, `parse_segments` building `tuple[str, ...]`.

## Plan

**Step 0. This section.** As in parts 1 and 2, the design review is the gatekeeper's PR review: configuration plus type fixes, no change on stored data.

**Step 1. The scope and the 74 findings (one commit).**

1. `pyproject.toml` `files` gains `domains/fundamentals`; `tests/shared_kernel/test_type_check.py` `SCOPE` keeps it there.
2. `facts.py`: `_sources(fact)` gives a fact's filings (a derived fact's `inputs`, else its own accession) and raises `ValueError` naming the fact when it has neither (before, `None` went into `inputs` and failed the model's validation). `lease_inclusive` returns `TypeGuard[Fact]`. `_flow_years` files a duration fact only when it has a fiscal period (ingest sets the year and period together, and `_one_per_period` already drops a fact with no year); `_Basis.place` returns a quarter with no period as it is. The narrower-tag pass runs under `if ranks:` instead of looping over an empty tuple. `FilingDates` defaults to `None` dates.
3. `revenue_parts.py`: `AxisView.tag: str`, `AxisView.filing: Row`; `_cutoff(view)` reads a derived view's cut-off or raises `ValueError`; `_filing_dict` raises `ValueError` on a missing filing (before, `AttributeError`); the Q4 subtraction, reconciliation and split difference read totals and the gap after a `None` check the earlier code already implied; `_with_changes` adds changes only with a year-earlier result (both callers, `revenue_parts` for one period and `revenue_parts_series`, compute it whenever the earlier period exists, and `before` needs that period too, so this is the same branch).
4. `quality.py`, `concepts.py`, `universe.py`, `ingest.py`, `__main__.py`: renamed loop variables, annotated containers, the `ends` already checked read instead of the field again, the successor branch tested on both arguments the guard above it pairs.
5. `domains/analysis/reading_rules.md`: a row under version 19 for the new fingerprint (facts, concepts, quality and universe are in it); no read, selection or derivation changes.
6. Tests: `tests/fundamentals/test_type_guards.py` checks each new guard names what is missing, `FilingDates()` and `lease_inclusive(None)`, and that `parse_segments` keeps a value with `=` in it as before.

Exit: `mypy` clean on 64 files; ruff, ruff format and the full pytest suite green.

## Alternatives considered

- **`assert x is not None`.** Asserts vanish under `python -O` (parts 1 and 2).
- **`typing.cast`.** Hides the case instead of naming it.
- **Split `revenue_parts.py` (40 findings) into its own patch.** mypy's scope is per directory here; listing files one by one would make the scope test weaker. One reviewer pass covers the directory.

## Files

`pyproject.toml`, `domains/fundamentals/{facts,revenue_parts,quality,concepts,universe,ingest,__main__}.py`, `domains/analysis/reading_rules.md`, `tests/shared_kernel/test_type_check.py`, `tests/fundamentals/test_type_guards.py`, this doc.

## Product impact

None. The app reads `revenue_parts` output; no key, code, text or number in it changes. The only new errors fire on inputs the engine never builds.

## What is next (after part 3)

`webapp/` (4 findings, the front-end team's: post in `docs/team-sync.md` first), then evaluation (124) and analysis (188), each its own patch under #917.

---

# Part 4: the type check widens to the scoring code (`domains/evaluation/`)

Status: merged (dec.18.2026) as v0.10.161, PR #925, merge `c3309da`; gatekeeper GO with no blocking items (its notes: the new named errors are unreachable today and replace an `AttributeError` or `TypeError`). Branch `backlog-917-mypy-evaluation`.

## Problem

After part 3, the next engine directory #917 names is `domains/evaluation/` (the harness, backtest, honest ranges, track record, past events, streak and bias checks). Measured on this branch (mypy 2.5.0, the part 3 configuration, every pinned dependency installed): 124 findings in 14 files, no new third-party library, so no new override. They fall in five kinds:

- **Optional values the control flow already rules out** (about 70): a judged cell always has an interval to read; a quarter whose EBIT parts were all found has no `None` part; a known row has a filing date; a scaled cell has its without-fallback counts; every summary built here has a drift benchmark; the default `as_of` is filled before it is read.
- **Variables reused with another type** (about 20): a list filtered into itself (`matched`, `ds`, `own`, `news`), a loop variable `g` that was first a guide and then a growth rate, an exception name `e` reused as a database row.
- **Containers and returns typed looser than what they hold** (about 20): `**dict` keyword bundles passed to dataclasses (`hindsight.Item`, `past_events.PastCase`), an untyped `_fallback_fields` tuple and `(None,) * 4` spread into `RangeCell`, percentiles of unknown length passed as a `Range`'s three, `basis_flag_dates` declared `date` while it stores `None` for a flag with no filing.
- **Defaults and inferred types** (about 10): `frozenset()` on a `set` parameter, empty lists and counters, `mode: str` where the reader takes `latest` or `first_reported`.
- **One real gap**: `BuildReproduction.mismatches` defaulted to `None`, so a reproduction built without it could not record a mismatch. Every caller passed `[]`; the default is now an empty list.

## Plan

**Step 0. This section.** As in parts 1 to 3, the design review is the gatekeeper's PR review: configuration plus type fixes, no change on stored data.

**Step 1. The scope and the 124 findings (one commit).**

1. `pyproject.toml` `files` gains `domains/evaluation`; `tests/shared_kernel/test_type_check.py` `SCOPE` keeps it there.
2. `harness.py`: `_quarterly` takes `Mode`; `comparative` reads any `Mapping` (the shared read-only reads); EBIT parts are kept only when found, and summed only when all were; a history row with no value raises `EvaluationError` naming the run and quarter (before, a `TypeError` in the score).
3. `hindsight.py`: the same EBIT-parts rule; `actuals` typed; an EBIT item with neither an actual nor a gap raises `EvaluationError` (above, one of the two is always set); `Item` gets `derived` and `filings` by position instead of a `**dict`.
4. `past_events.py`: a local `past_case(**rest)` fills the fields every case shares, so each is checked by name; `as_of` filled with `if as_of is None`.
5. `track_record.py`: `mixed_pairs` types its history; `drift_forecast` and `backtest.pairs` take an `AbstractSet`; `_fallback_fields` returns its four fields as a typed tuple, and a pooled cell spreads four `None`s from a typed tuple; `drift_summary` keeps each benchmark miss beside its row; the grid rows keep only found baseline rows; the report reads where an actual fell through `_where_held` (the result, else the gap's code, else `ValueError`) and raises on a scaled cell with no without-fallback counts or a summary with no drift benchmark (both always built today).
6. `ranges.py`: `p10_p50_p90` returns `draw_percentiles` at the three range percentiles as a 3-tuple (the same numbers, unpacked); `BuildReproduction.mismatches` defaults to an empty list; the reproduce loop's row is `err`, not the exception's `e`.
7. `run_ranges.py`, `scaled_ranges.py`, `streak.py`, `ranges_report.py`, `guidance.py`, `bias_check.py`, `backtest_report.py`: `basis_flag_dates` returns `date | None` values, as it stores; `streak` reads flags as a `Mapping`; `_has_scale` is a `TypeGuard`; `_share_of` for rows known not to be empty; `_index` keeps only numeric rows (a choice of method has no value and is never a shock's base); renamed reused variables; annotated containers.
8. Tests: `tests/evaluation/test_type_guards.py` checks the guidance index skips a choice, `p10_p50_p90` equals `draw_percentiles`, two reproductions do not share a mismatch list, the streak shares read as before, and `_where_held` gives the result, the gap or a named error.

Exit: `mypy` clean on 85 files; ruff, ruff format and the full pytest suite green (4,457 passed, 10 skipped before the new test file; it adds 5).

## Alternatives considered

- **`assert x is not None` and `typing.cast`.** Rejected as in parts 1 to 3: asserts vanish under `python -O`, a cast hides the case.
- **`dict[str, Any]` for the `**dict` bundles.** Simpler, but the dataclass fields would go unchecked; a local function with named arguments keeps them checked.
- **Split `track_record.py` (38 findings) into its own patch.** The scope is per directory (part 3's reason).

## Files

`pyproject.toml`, `domains/evaluation/{harness,hindsight,past_events,track_record,ranges,ranges_report,run_ranges,scaled_ranges,streak,guidance,bias_check,backtest,backtest_report}.py`, `tests/shared_kernel/test_type_check.py`, `tests/evaluation/test_type_guards.py`, this doc.

## Product impact

None. The app reads the track record, run ranges and past events; no key, code, text or number in them changes. The new errors fire only on inputs the engine never builds. No real-data reproduce check was run in this patch: no stored number is read differently (the one changed read, the guidance index, drops rows that have no number and are never looked up).

## What is next (after part 4)

`webapp/` (4 findings, the front-end team's: post in `docs/team-sync.md` first), then `domains/analysis` (188), its own patch under #917.

---

# Part 5: the type check widens to the valuation code (`domains/analysis/`)

Status: merged (dec.18.2026) as v0.10.162, PR #927, merge `d555e48`; gatekeeper GO with no blocking items (its notes: the undated-filing skip in `run_ranges` and the prior-missing ratio in `_growth` are on paths stored data never reaches; the seed source keeps the same range). Branch `backlog-917-mypy-analysis`.

## Problem

After part 4, the last engine directory #917 names is `domains/analysis/` (the DCF engine, runs, reported figures, inputs behind an answer, single values, what-ifs, Monte Carlo, report and command line). Measured on this branch (mypy 2.5.0, the part 4 configuration, every pinned dependency installed): 188 findings in 13 files, no new third-party library, so no new override. They fall in five kinds:

- **Optional fields the control flow already rules out** (about 110): a fact read from the quarterly or annual view has a fiscal year and period; a reported (not derived) fact has its accession; a revenue line has a period start; an assumption read as a number is not a choice of method (`Assumption.value` is `None` only there); a period's revenue line and its prior year exist when the period was built on them.
- **The what-if's mixed rows** (about 40): `RowChange.before` and `after` are `float | str` because the terminal switch stores method names, so every numeric read was a finding.
- **Variables reused with another type** (about 15): `revenue` as a fact and then as a three-year sum in `_drivers`; `columns` grown from a 9-tuple to an 11-tuple; `notes` rebound to their coded form; a loop variable reused in `reproduce`'s print.
- **Containers typed looser or tighter than what they hold** (about 15): `Singles.reader` and `filings` as `object`; `list[Coded | str]` parameters given `list[Coded]` (invariance); `dict[str, str]` parameters given `Literal` values; `Filing.filed_at` declared `date` while `_Filings.get` stores `None` for an accession no stored fact names (its `form` was already `str | None`, and every reader already checked).
- **Defaults and inferred types** (about 8): `changes: list = ()`, empty dicts and lists, the `**{kind: amount}` bundle in `parse_change`.

## Plan

**Step 0. This section.** As in parts 1 to 4, the design review is the gatekeeper's PR review: configuration plus type fixes, no change on stored data.

**Step 1. The scope and the 188 findings (one commit).**

1. `pyproject.toml` `files` gains `domains/analysis`; `tests/shared_kernel/test_type_check.py` `SCOPE` keeps it there.
2. Two checked readers instead of `None` passed on: `Assumption.number()` (the value, or a `ValueError` naming a choice's row) and, on the filings side, `Fact.fiscal()` and `Fact.own_accession()` (a `ValueError` naming the fact for a broken row). `RowChange.before_value` and `after_value` do the same for the what-if (a `ValueError` on the terminal switch, which no numeric path reads).
3. `dcf.index_rows` leaves out a choice's row (no value, nothing to look up), still refusing two rows for one key; `sources.output_trace` reads the terminal choice from the rows instead of the index. `post_check_notes` skips a choice too.
4. `math_engine`: `load_history` and `fallback_backtest` key only facts with a fiscal year (one without could never be looked up); `resolve` and the seed's basis check count reported facts instead of truthy ones; `_snapshot` reads the price download through `market.store.loaded_fetch` (the coded `market_data_not_loaded` for a bare `TypeError`); `EngineResult.add` takes a `float` (no caller passes `None`); `_drivers`'s summed revenue is `revenue_sum`; `_balance` binds `current_assets` once after the required check; `_length` gives a flow's period.
5. `reported`: `Filing.filed_at` is `date | None`; `_line` keeps `plain` only when a one-basis figure replaced it; `_ratios` and `_growth` raise on a period with no revenue (the period was chosen for it) and return the existing "prior missing" ratio when the prior revenue is absent; `_series_revenue` names a series period with no revenue; `_kept_note` takes its check; `Mapping` for the note dictionaries.
6. `inputs`, `single_values`, `whatif`, `runs`, `report`, `montecarlo`, `__main__`, `misdated_facts`, `interest_caveats`, `reading_rules`: annotations; `_filing_dict` for a filing that is always there; an uncoded `EngineError` in the working-capital chart is re-raised instead of shown as a chart gap with no code; `montecarlo.save_simulation` draws an unset seed with `secrets.randbits(63)` (as `orchestration.graph.start` since part 2; seeds are stored, so simulations still reproduce); `evaluation.run_ranges` leaves a filing with no date out of the restatement's latest day (before, a `TypeError`).
7. `domains/analysis/reading_rules.md`: a row under version 19 for the new fingerprint.
8. Tests: `tests/analysis/test_type_guards.py` (7) checks the readers above, the index, the what-if row, `parse_change`, `misdated_fact` and `resolve`.

Exit: `mypy` clean on 113 files; ruff, ruff format and the full pytest suite green (4,461 passed, 10 skipped before the new file); `reproduce --all` on the restored snapshot reproduces every stored run as before.

**Result (dec.18.2026).** `mypy` clean on 113 files; 4,469 passed and 10 skipped locally (the 7 new tests among them); on the snapshot of dec.10.2026, `reproduce --all` gives 2,764 of 2,764 runs reproduced to the cent.

## Alternatives considered

- **`assert x is not None` and `typing.cast`.** Rejected as in parts 1 to 4.
- **Two row types for the what-if** (a number change and a method switch). Cleaner types, but the app and the stored sources read `RowChange` as one shape; two checked properties keep the shape.
- **Type `index_rows` as `float | None`.** Every driver read would need a check; leaving the choice's row out matches what the index is for (numbers by name and period).

## Files

`pyproject.toml`, `domains/analysis/{__main__,dcf,inputs,interest_caveats,math_engine,misdated_facts,montecarlo,reading_rules,report,reported,runs,schemas,single_values,sources,whatif}.py`, `domains/analysis/reading_rules.md`, `domains/fundamentals/schemas.py`, `domains/evaluation/run_ranges.py`, `tests/shared_kernel/test_type_check.py`, `tests/analysis/test_type_guards.py`, this doc.

## Product impact

None. No call, field, code, text or number the app reads changes. `Filing.filed_at` was already `None` for an unknown accession at runtime; only its declared type says so now. The new errors fire only on rows the engine never stores.

## What is next (after part 5)

`webapp/` (4 findings, the front-end team's code: post in `docs/team-sync.md` first), the last directory under #917.
