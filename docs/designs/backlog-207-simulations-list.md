# Backlog #207: the run's simulations list, run check first and batched queries

Status: merged (dec.11.2026) as v0.10.129, PR #825, merge `4055bdb`. Branch `backlog-207-simulations-list`. From the gatekeeper review of PR #206 (backlog #201).

## Problem

`domains/orchestration/simulations.py`, `run_simulations(conn, run_id, pipeline_id=…)`, the call the app uses to list a run's simulations (backlog #201):

1. **The wrong error first.** It checks `pipeline_id` before it checks that the run exists, so an unknown run asked with `--pipeline-id` says "No pipeline P on run R" instead of "No run R". Both are `SimulationListError` (exit 2), so only the message is wrong, but the message is what a person reads.
2. **Queries that grow with the run.** `_traced` runs one query per simulation and one more per shock; the value per share is one query per simulation; `_run_sets` counts proposals with one query per proposal set; `_pipelines` opens a new LangGraph checkpointer (a second SQLite connection, `PRAGMA journal_mode`, `saver.setup()`) for every pipeline on the run, and the `pipeline_id` filter opens one more. About 1.4 s for all 67 runs today; the app will list runs on a page, so the number of queries should not grow with the number of shocks, simulations or sets.

## Plan

**Step 0. This doc and its review.** Explainer and analyst (the professor is skipped: no method or number changes, nothing in the literature to check). Exit: review recorded below.

**Step 1. Run first.** Check the run before the pipeline. Test: an unknown run with a `pipeline_id` raises `SimulationListError` whose message is "No run NOPE_1"; a known run with another run's or an unknown pipeline still says "No pipeline …". Exit: the test fails before the change, passes after.

**Step 2. Batched queries, same output.**
- Shock rows for every simulation on the run in one query (`simulation_shocks` joined to `shocks` and `simulations`, by `sim_id` and `position`); the candidate proposals for every shock in one more query (the shocks' own ids passed as one JSON list, `json_each`); the same driver and first-evidence check as now, the same `shock_not_traced` rule.
- Value per share for every simulation on the run in one query.
- Proposal counts for every set on the run in one `GROUP BY set_id, status` query.
- `graph.states_values(conn, folders, pipeline_ids)`: every pipeline's last checkpoint through one checkpointer; `state_values` becomes its one-pipeline case. `run_simulations` reads the filtered pipeline's state from the same batch instead of opening another.

Tests: (a) the number of SQL statements `run_simulations` runs on the app's connection (`set_trace_callback`) is the same for a run with one manual simulation and for one with six more simulations of three shocks each; (b) checkpointers opened per call: one, with two pipelines on the run; (c) every existing test in `tests/orchestration/test_simulations.py` passes unchanged (the output is the same field by field), plus a frozen `to_dict()` comparison on a run with a pipeline, two manual simulations and a hand-typed AI id, taken before the change and compared after. Exit: all pass; full suite, `ruff check .`, `ruff format --check .` green.

No data step: nothing is stored and no number changes; on real data, if a snapshot is at hand, `simulations` on every stored run gives the same JSON before and after (a check, not a gate).

## Alternatives considered

- **Leave item 2 until the app lists many runs** (the issue's own hedge). The page that lists them is close (F2), and the change is local and fully covered by tests, so doing it now is cheap.
- **Push the prefix rule into SQL** (`substr(shock_id, length(sim_id) + 2)`). It duplicates `removeprefix` in SQL text; one JSON list from Python keeps the rule in one place.
- **Build one compiled graph for all pipelines.** `build` ties its telemetry file to a pipeline id; compiling once per pipeline under one checkpointer keeps that untouched, and the checkpointer, not the compile, is the cost the gatekeeper named.

## Files to change

- `domains/orchestration/simulations.py`
- `domains/orchestration/graph.py` (`states_values`)
- `tests/orchestration/test_simulations.py`
- this doc, then `docs/versions.md`, `docs/team-sync.md` and the issue on merge

## Product impact

None for the brief's questions. The one visible change: an unknown run asked with a pipeline now gets "No run …", which is the true reason; the error class and exit code are unchanged. Same fields, same order, same notes; the list gets faster on runs with many shocks and pipelines.

## Design review

dec.11.2026. *Analyst*: GO, no blockers (no real-data check: no snapshot on the reviewer's machine). Confirmed one `value_per_share` row per simulation (`SINGLE` period, `montecarlo.py`; primary key in migration 0008), so one query gives today's `fetchone()`. Taken: `ORDER BY set_id, status` on the grouped counts (the `proposals` dict order reaches the app's JSON); `ORDER BY ss.sim_id, ss.position` on shock rows (note order); the driver and first-evidence check stays per shock row in Python with `json.loads(...)[0]`, not `json_extract`; the prefix is stripped with each row's own `sim_id`; test (a) runs with `check=False` (`reproduce_simulation` is per simulation by design); the equality check compares `json.dumps` strings, not dicts, and covers a simulation with no value-per-share row, a set with no proposals, a shock stored without the `<sim_id>:` prefix, two `shock_not_traced` notes in one simulation, and a `sized_elsewhere` set. *Explainer*: 14 guesses, answered here: `states_values` returns `{pipeline_id: values}`, the same value `state_values` gives; compiling stays once per pipeline, under one checkpointer; checkpointers are counted by wrapping `graph.checkpointer`; the equality check is run once against the code before Step 2 on the scenario above (a JSON file outside the repo, since `created_at` and ids differ per run) and recorded in Results, while the committed test pins each edge case's value; 1.4 s is one call over all 67 runs; the real-data comparison runs before merge only if a snapshot restores. *Professor*: skipped, no method or number changes.

## Results

dec.11.2026. *Step 1*: the new test fails on the old order and passes after. *Step 2*: on the edge-case run (two pipeline simulations, one with no value-per-share row, one with a shock stored without its prefix, one with two untraced AI ids, a set sized on another run, a set with no proposals), the JSON of three calls (plain, with the pipeline filter, with `check=True`; `created_at` masked) is byte for byte the same before and after the change. A run with six more simulations of three shocks each runs the same number of statements as before them (the old code ran more); one checkpointer per call with two pipelines on the run (the old code opened three). Both new tests fail on the old code. Full suite 4,038 passed, 10 skipped; `ruff check .` and `ruff format --check .` clean. No real-data comparison: no snapshot restored in this run (the output is read-only and nothing stored changes).

## PR review

Gatekeeper GO on PR #825 (84 orchestration tests passed; ruff clean; the PR's tests run on the old code: the three behaviour tests fail, the edge-case test passes, so it pins unchanged output). CI green. No blockers; four ideas filed as #826.
