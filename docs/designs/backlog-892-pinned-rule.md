# Backlog #892 item 2: a resumed pipeline keeps its own headline rule

Status: design (dec.16.2026). Branch `backlog-892-pinned-rule`. From the #890 design review (analyst blocker 2). Items 1 and 3 of #892 (a plan and cost for classifying the stored cases again on headline rule version 2, and what the track record shows meanwhile) are not in this track: item 1 costs AI calls and needs the owner's card, item 3 follows from it.

## Problem

Since v0.10.148 (merge `1852c0c`, 2026-12-15 11:12 UTC) new event runs use headline rule version 2; every stored event run (26 case, 176 grid, one hash `462b07b1…`) used version 1. The pipeline does not remember which rule it read. Both news nodes load today's default on every call (`domains/orchestration/nodes.py`, `cluster_events` and `extract_events`, `load_headline_rule(conn, aliases)`), so a pipeline that is resumed after the default changed reads another rule than the one it started with:

1. **Failed after clustering** (at `extract_events`, `propose_shocks` or later; resume re-runs only the failed node, `graph.py:10`). `extract_events` calls `classify_case` with the version 2 rule, which clusters again under it (`domains/llm/extract.py:265`) and gets a new event run. The guard at `nodes.py:338` then stops the pipeline with "the news changed between steps". The case can never finish on resume: it fails every time, and the AI calls `classify_case` made before the guard (on the version 2 events) are spent for nothing. `run_grid` resumes a failed case (`domains/evaluation/grid_run.py:125`), so a grid run retries it, and pays, on every pass.
2. **Failed before clustering** (at `fetch_news` or earlier). `cluster_events` clusters on version 2, so the case finishes on version 2 among version 1 cases. A backtest batch then refuses the mix (#890), loudly, but the case had to be classified again on version 1 to be scored with the rest.

There is also no way to start a pipeline on a chosen rule, so a new grid or case run can't be kept on version 1 while the stored cases are.

## Plan

**Step 0. This doc and its review.** Explainer and analyst (a small change to one domain; the professor has no method to judge). Exit: review recorded below.

**Step 1. The pipeline fixes its rule at start, and every news node reads it (`domains/orchestration/state.py`, `nodes.py`, `graph.py`, `__main__.py`, `domains/news/matching.py`).**

1. `PipelineState` gains `headline_rule: int | None = None` in the request block ("the headline rule version the pipeline reads, fixed when it starts; None on a pipeline started before backlog #892"). The default keeps every stored checkpoint readable (the model forbids unknown fields, not missing ones).
2. `graph.start(..., headline_rule: int | None = None)` sets it to the given version or `matching.HEADLINE_RULE_VERSION`. A version not in `HEADLINE_RULE_VERSIONS` is refused with `PipelineError` before a pipeline row or a download exists, as a day not ended is.
3. `nodes.pipeline_rule(conn, state, aliases) -> HeadlineRule`, the one place the news nodes get their rule:
   a. When the state has an `event_run_id`, the rule that run stored: `params_json["headlines_sha256"]` looked up in `matching.headline_rules(conn, aliases)`. If no version gives that hash today (the alias set changed, or a rule file was edited), `PipelineError` naming the run, instead of clustering again on another rule. The event run is the record, so this wins over the state's field.
   b. Otherwise the state's `headline_rule`.
   c. Otherwise (a pipeline checkpointed before this change that has not clustered yet) the default it started under: version 1 if `started_at` is before `matching.HEADLINE_RULE_2_FROM` (2026-12-15 11:12:07 UTC, the merge of v0.10.148), else version 2. A cloud or local checkout could have run older code for a while after that merge; that window is hours, and case (a) covers every pipeline that clustered.
4. `cluster_events` and `extract_events` use `pipeline_rule`. `cluster_events` also returns `headline_rule: rule.version`, so an older pipeline's state records the version it used from then on. The guard at `nodes.py:338` stays: it still catches news that really changed between steps.
5. Command line: `python main.py run --headline-rule {1,2}` (default: today's rule) and the same option on `run-grid`, passed to `graph.start` for cases that start fresh. A resumed case keeps its own rule whatever the option says, and the grid's log says when a resumed case reads another rule than the option.

Tests (`tests/orchestration/test_nodes.py`, `test_graph.py`, `test_cli.py`, `test_run_grid_cli.py`):
- a new pipeline records today's version; with `headline_rule=1` its event run stores the version 1 hash; an unknown version is refused with no pipeline row;
- a pipeline that clustered on version 1 and failed at `extract_events` resumes and finishes with today's default at 2: its classifications point at the same event run, no "news changed" error (this test fails on the old code);
- `pipeline_rule` on a state with an event run whose stored hash no version gives raises `PipelineError`;
- an older state (no `headline_rule`, no event run) started before `HEADLINE_RULE_2_FROM` clusters on version 1, after it on version 2, and the state then holds the version;
- a checkpoint written without the field loads (`PipelineState(**values)`);
- `--headline-rule 1` reaches `graph.start` from `run` and from `run-grid`, and a resumed grid case ignores it.

Exit: a pipeline reads one headline rule from start to end, whatever the default does meanwhile.

**Step 2. Real data (read-only).** On the restored snapshot: count pipelines `failed` or `waiting_review` by step and by the rule of their event run, and check that `pipeline_rule` gives version 1 for every stored pipeline with an event run, without calling any AI. Exit: the counts in Results.

## Alternatives considered

- **Leave it, and use `--headline-rule 1` on the batch** (the other choice #892 offers). The batch can leave version 2 cases out, but a case failed after clustering still can't be resumed at all (problem 1), and retries pay for AI calls each time.
- **Store the version in `pipeline_runs`** (a migration). The checkpoint already holds the request (`seed`, `budget`, `variants`), and the event run holds the hash; a column would be a second copy. Not needed.
- **Pin by `code_version`** (the git commit stored with each pipeline). It names code, not a rule, and a dirty checkout has none; the start time is simpler and the event run covers every case that matters.

## Files to change

`domains/orchestration/state.py`, `nodes.py`, `graph.py`, `__main__.py`, `domains/news/matching.py` (the date constant), the tests above, this doc; on merge `docs/versions.md`, `docs/team-sync.md`, `docs/build-plan.md` (no milestone row changes; backlog only).

## Product impact

None. No screen, call, field, code or text the app reads changes. Brief Q5 and Q6 read stored simulations and grid batches, which stay on version 1; this change keeps a resumed case on the rule it began with, so the track record's grid batch can't gain a version 2 case by accident.
