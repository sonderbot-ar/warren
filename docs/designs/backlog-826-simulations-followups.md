# Backlog #826: simulations list follow-ups from the #825 gatekeeper

Status: merged (dec.11.2026) as v0.10.130, PR #828, merge `543efce`. Branch `backlog-826-simulations-followups`. From the gatekeeper's GO on PR #825 (backlog #207, v0.10.129). None of the four items blocks, and no number changes.

## Problem

1. **JSON1.** `_traced` in `domains/orchestration/simulations.py` passes the shocks' own ids as one JSON list and reads it with `json_each`. Nothing in the tests says that the SQLite Warren runs on has the JSON1 functions. It is not the first use: migrations 0020 (`json_valid(detail)`) and 0021 (`json_valid(params) AND json_type(params) = 'object'`) already need JSON1 to create their tables, so a build without it fails at migration time. But that dependency is implicit, and the first query-time use deserves a stated requirement and a test that fails with a clear message.
2. **Which value-per-share row.** On `main` (v0.10.129) `vps_rows` is a dict comprehension, so with two `value_per_share` rows for one simulation it keeps the last, where the old `fetchone()` kept the first. Today there is exactly one (period `SINGLE`, stored as `'-'`, `domains/analysis/schemas.py`; primary key `(sim_id, name, period)` in migration 0008), so the output is the same; it would matter only if that key were relaxed or a second period were stored. Two other readers of the same row, the pipeline's simulate node (`domains/orchestration/nodes.py`) and the `simulate` command (`domains/analysis/__main__.py`), use an unfiltered `fetchone()` too; only the simulation report (`sim_report.py`) asks for period `SINGLE` by name.
3. **A test that looks wrong.** `test_the_number_of_queries_does_not_grow_with_the_run` counts statements with `check=False`. With `check=True`, `reproduce_simulation` reruns each simulation, which is per simulation by design, so the count grows. A reader could "fix" the test by turning `check` on and see it fail.
4. **Real data.** PR #825 was checked on a hand-made edge-case run only. The same list on every stored run, before and after, was left for a run with a snapshot.

## Plan

**Step 0. This doc and its review.** Explainer and analyst (the professor is skipped: no method or number changes). Exit: review recorded below.

**Step 1. JSON1 stated and tested.** A test, `tests/shared_kernel/test_sqlite_json1.py`, that the connection Warren opens (`shared_kernel.database.get_db_connection`) evaluates `json_each`, `json_valid` and `json_type`, failing with a message that names the two migrations and the simulations list. A comment at `_traced` saying JSON1 is required and already was since migration 0020. Exit: the test passes on CI's Python (the machine this was built on has SQLite 3.53.1).

**Step 2. The run-wide row, by name.** All three readers ask for `period = SINGLE`, as the report does, so the list, the pipeline's summary, the command and the report always show the same row, and a row for another period is never shown. (The first draft kept the first period in sort order in the list only; the analyst pointed out the two other readers, so naming the period replaced it: one rule in four places instead of a sort rule in one.) Test: with the primary key relaxed on a test database (the table rebuilt without it), rows for periods `!` and `2026Q1` (sorting before and after `'-'`) are ignored whether the `SINGLE` row is stored first or last. Exit: the test fails on `main`'s code and passes after.

**Step 3. The test comment.** A comment on the statements test: `check=False` on purpose; `check=True` reruns each simulation, which is per simulation by design (`reproduce_simulation`), so it is not part of the fixed-query promise. No behaviour change.

**Step 4. Real-data check (a check, not a gate).** Restore the snapshot (CLAUDE.md, "Data on cloud runs"). For every stored run with at least one simulation, run `python main.py simulations --run-id R --json` with the code before #825 (`eabd9b2`, the merge of #824, #825's base on `main`; a git worktree whose `data/` links to the restored `data/`) and with this branch, and compare the JSON with `created_at` kept (it is stored, not computed). Exit: identical for every run, or each difference named in Results with the line that causes it; an unexplained difference blocks the merge.

## Alternatives considered

- **Leave item 2 as is** (same output today). Cheap to pin now, and a silent change of which row is shown is the kind of bug nobody notices.
- **Raise on a second value-per-share row.** The list is a reader; refusing to show a run because of a storage change is worse than a stated rule.
- **A JSON1 check at start-up in `connect`.** Every caller pays for it on every connection; migrations already fail without JSON1, so a test is enough.

## Files to change

- `domains/orchestration/simulations.py`
- `domains/orchestration/nodes.py`, `domains/analysis/__main__.py` (the same period filter)
- `tests/orchestration/test_simulations.py`
- `tests/shared_kernel/test_sqlite_json1.py` (new)
- this doc, then `docs/versions.md`, `docs/team-sync.md` and the issue on merge

## Product impact

None for the brief's questions (`docs/product/brief.md`). Same fields, same order, same values on today's data (Step 4 checks it on the stored runs).

## Design review

dec.11.2026. *Explainer*: the doc was clear on intent; gaps taken: the connection function was misnamed (`shared_kernel.db.connect` → `get_db_connection`), the "simulated by a fake" exit was dropped (the test uses a real connection and its message; a fake would only test the fake), the base commit for Step 4 and the bar for a difference are now stated, the brief is named. *Analyst*: GO. On the dec.10 snapshot, 118 simulations on 68 runs, each with exactly one `value_per_share` row, all with period `'-'`; none with p10 > p50 or p50 > p90. Taken: say `'-'` beside `SINGLE`; the two other unordered readers (`nodes.py`, `__main__.py`), now fixed here rather than filed, by asking for the period by name. The professor was skipped: no method or number changes.

## Results

dec.11.2026. *Step 1*: the JSON1 test passes. *Step 2*: the new test fails on `main`'s list (it showed the `2026Q1` row's values) and passes after; the 15 tests in `tests/orchestration/test_simulations.py` pass. *Step 3*: comment only. *Step 4*: on the dec.10 snapshot (`warren-20261210T104556Z`, restored in 2 minutes), `python main.py simulations --run-id R --json` on all 68 runs with simulations (118 simulations) gives byte-identical output and exit 0 on the code before #825 and on this branch.

## PR review

Gatekeeper GO on PR #828 (1,747 analysis, orchestration and shared-kernel tests passed; ruff clean; the new list test fails on `main`'s code, showing the `2026Q1` row; no test weakened; four readers of `simulation_outputs` all take the `SINGLE` row). CI green. No blockers, nothing new filed.
