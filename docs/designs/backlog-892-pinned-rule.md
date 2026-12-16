# Backlog #892 item 2: a resumed pipeline keeps its own headline rule

Status: built (dec.16.2026), PR open. Branch `backlog-892-pinned-rule`. From the #890 design review (analyst blocker 2). Items 1 and 3 of #892 (a plan and cost for classifying the stored cases again on headline rule version 2, and what the track record shows meanwhile) are not in this track: item 1 costs AI calls and needs the owner's card, item 3 follows from it.

## Problem

Since v0.10.148 (merge `1852c0c`, 2026-12-15 11:12 UTC) new event runs use headline rule version 2; every stored event run (26 case, 176 grid, one hash `462b07b1…`) used version 1. The pipeline does not remember which rule it read. Both news nodes load today's default on every call (`domains/orchestration/nodes.py`, `cluster_events` and `extract_events`, `load_headline_rule(conn, aliases)`), so a pipeline that is resumed after the default changed reads another rule than the one it started with:

1. **Failed at `extract_events`, after clustering** (resume re-runs only the failed node, `graph.py:10`; `propose_shocks` and later nodes read `state.event_run_id` and no rule, `nodes.py:372-380`, `propose.py:188`, so only this node is affected). `extract_events` calls `classify_case` with the version 2 rule, which clusters again under it (`domains/llm/extract.py:265`) and gets a new event run. The guard at `nodes.py:338` then stops the pipeline with "the news changed between steps". The case can never finish on resume: it fails every time, and the AI calls `classify_case` made before the guard (on the version 2 events) are spent for nothing the first time (later passes reuse stored `ok` answers, `extract.py:207-213`, so only failed answers are paid again). `run_grid` resumes a failed case (`domains/evaluation/grid_run.py:125`), so a grid run retries it on every pass. The `case_llm_status` row the version 2 pass wrote is not a lasting harm: its key is (case, event run, variant) (`migrations/0012_llm.sql:46-53`), so the next `INSERT OR REPLACE` on the version 1 run makes that run the newest again.
2. **Failed before clustering** (at `fetch_news` or earlier). `cluster_events` clusters on version 2, so the case finishes on version 2 among version 1 cases. A backtest batch then refuses the mix (#890), loudly, but the case had to be classified again on version 1 to be scored with the rest.

There is also no way to start a pipeline on a chosen rule, so a new grid or case run can't be kept on version 1 while the stored cases are.

## Plan

**Step 0. This doc and its review.** Explainer and analyst (a small change to one domain; the professor has no method to judge). Exit: review recorded below.

**Step 1. The pipeline fixes its rule at start, and every news node reads it (`domains/orchestration/state.py`, `nodes.py`, `graph.py`, `__main__.py`, `domains/news/matching.py`).**

1. `PipelineState` gains `headline_rule: int | None = None` in the request block ("the headline rule version the pipeline reads, fixed when it starts; None on a pipeline started before backlog #892"). The default keeps every stored checkpoint readable (the model forbids unknown fields, not missing ones).
2. `graph.start(..., headline_rule: int | None = None)` sets it to the given version or `matching.HEADLINE_RULE_VERSION`. A version not in `HEADLINE_RULE_VERSIONS` is refused with `PipelineError` before a pipeline row or a download exists, as a day not ended is.
3. `nodes.pipeline_rule(conn, state, aliases) -> HeadlineRule`, the one place the news nodes get their rule:
   a. When the state has an `event_run_id`, the rule that run stored: `params_json["headlines_sha256"]` looked up in `matching.headline_rules(conn, aliases)`. If no version gives that hash today (the alias set changed, or a rule file was edited), `PipelineError` naming the run, instead of clustering again on another rule. A run with no `headlines_sha256` was clustered with no rule (`cluster.py:293-294`); as `rebuild` does (`cluster.py:362-367`), that gives rule `None`, passed through. The event run is the record, so this wins over the state's field; the state's field is not rewritten.
   b. Otherwise the state's `headline_rule`.
   c. Otherwise (a pipeline checkpointed before this change, `headline_rule` None and no `event_run_id`) the default it started under: version 1 if `state.started_at` (UTC, aware, `state.py:42`, set from `deps.now()`) is before `matching.HEADLINE_RULE_2_FROM`, an aware UTC `datetime(2026, 12, 15, 11, 12, 7)` (the merge of v0.10.148, `1852c0c`, 05:12:07 -06:00), else version 2. A cloud or local checkout could have run older code for a while after that merge; that window is hours, and case (a) covers every pipeline that clustered.
4. `cluster_events` and `extract_events` use `pipeline_rule` (each with `load_aliases(conn)` as now). `cluster_events` also returns `headline_rule: rule.version`, so an older pipeline's state records the version it used from then on. The guard at `nodes.py:338` stays: it still catches news that really changed between steps.
5. Command line: `python main.py run --headline-rule {1,2}` (default: today's rule) and the same option on `run-grid`, passed to `graph.start` for cases that start fresh. A resumed case keeps its own rule whatever the option says; the option's help says so. (A log line for a resumed case on another rule was dropped when built: an older pipeline that already clustered never re-runs `cluster_events`, so its state can't say which rule it read without a second lookup; the event run in the report is the record.)

Tests (`tests/orchestration/test_pinned_rule.py`, and the two command-line ones in `test_cli.py`):
- a new pipeline records today's version; with `headline_rule=1` its event run stores the version 1 hash; an unknown version is refused with no pipeline row;
- a pipeline that clustered on version 1 and failed at `extract_events` resumes and finishes with today's default at 2: its classifications point at the same event run, no "news changed" error (this test fails on the old code);
- `pipeline_rule` on a state with an event run whose stored hash no version gives raises `PipelineError`; on an event run stored with no rule it returns `None`;
- an older state (no `headline_rule`, no event run) started before `HEADLINE_RULE_2_FROM` clusters on version 1, after it on version 2, and the state then holds the version;
- a checkpoint written without the field loads (`PipelineState(**values)`);
- `--headline-rule 1` reaches `graph.start` from `run` and from `run-grid`, and a resumed grid case ignores it.

Exit: a pipeline reads one headline rule from start to end, whatever the default does meanwhile.

**Step 2. Real data (read-only).** On the restored snapshot: count pipelines `failed` or `waiting_review` by failed step and by the rule of their event run (or "none"), count cases whose newest `case_llm_status` event run differs from their pipeline's `event_run_id`, and check that `pipeline_rule` gives version 1 for every stored pipeline with an event run, without calling any AI. Exit: the counts under Results below.

## Alternatives considered

- **Leave it, and use `--headline-rule 1` on the batch** (the other choice #892 offers). The batch can leave version 2 cases out, but a case failed after clustering still can't be resumed at all (problem 1), and retries pay for AI calls each time.
- **Store the version in `pipeline_runs`** (a migration). The checkpoint already holds the request (`seed`, `budget`, `variants`), and the event run holds the hash; a column would be a second copy. Not needed.
- **Pin by `code_version`** (the git commit stored with each pipeline). It names code, not a rule, and a dirty checkout has none; the start time is simpler and the event run covers every case that matters.

## Files to change

`domains/orchestration/state.py`, `nodes.py`, `graph.py`, `__main__.py`, `domains/news/matching.py` (the date constant), the tests above, this doc; on merge `docs/versions.md`, `docs/team-sync.md`, `docs/build-plan.md` (no milestone row changes; backlog only).

## Product impact

None. No screen, call, field, code or text the app reads changes. Brief Q5 and Q6 read stored simulations and grid batches, which stay on version 1; this change keeps a resumed case on the rule it began with, so the track record's grid batch can't gain a version 2 case by accident.

## Review

dec.16.2026, Step 0.

- **Analyst: GO with changes, no blocker.** Problem confirmed in code (`nodes.py:318`, `extract.py:265`, `extract.py:272-276`, `propose.py:168-175`, guard `nodes.py:338`, `grid_run.py:125-126`). Taken: only `extract_events` is affected, not later nodes (`nodes.py:372-380`, `propose.py:188`); retries pay only the first time (`extract.py:207-213`); an event run with no `headlines_sha256` resolves to rule `None`, as `rebuild` does, with a test; `HEADLINE_RULE_2_FROM` is timezone-aware, with an aware test. Suggestion taken as a backlog issue: `python -m domains.llm classify`, `stability` and `python -m domains.news events` load the default rule with no version option (`llm/__main__.py:131`, `:223`, `news/__main__.py:93`), and `classify` can change which event run counts as a case's latest. Suggestion taken into Step 2: count cases already left on a version 2 row.
- **Explainer:** 14 points where a builder would guess. Answered in the text above: where `started_at` comes from and that it is aware (c), what "not clustered yet" means (c), that the state field is not rewritten when the run wins (a), where `aliases` come from (4), the constant's name and type (c), where Step 2's counts go (Results). Points on LangGraph's state merge (a node's returned dict is merged into the state, as every node does now), the CLI default (`None`, meaning today's rule) and the grid log (one `print` line through `run_grid`'s `log`) are settled in the code and its tests. The "window is hours" claim is a judgment, and case (a) covers every pipeline that clustered, which is the case the issue is about.

## Results

Step 2, dec.16.2026, on the dec.10 snapshot (read-only, no AI call, nothing resumed).

- 182 pipelines: 177 done, 1 failed, 4 left `running` (stopped mid-run). All 203 event runs carry the version 1 hash; `pipeline_rule` gives version 1 for all 182 pipelines, each from its own event run.
- The 5 unfinished pipelines all have an event run. Four (AAPL 2026-09-15, JNJ 2019-11-15, JNJ 2021-11-15, WMT 2024-08-15) stop before `extract_events`: exactly the issue's case. Before this change, resuming any of them would have clustered again on version 2 and stopped at "the news changed between steps"; now each resumes on version 1. XOM 2023-11-15 stops before `simulate`, which reads no rule.
- No case is left on a version 2 row: for every pipeline and variant, the newest `case_llm_status` event run is the pipeline's own (0 of 363 pipeline variants differ).
- Tests: `tests/orchestration/test_pinned_rule.py` (13) and two in `test_cli.py`. The resume test fails on the old `nodes.py` (the resume ends `failed`) and passes now. Full suite: 4,301 passed, 10 skipped.


## Gatekeeper

dec.16.2026: GO, no blocker (ruff clean, 392 orchestration, news and LLM tests passed). Follow-ups taken: the test list above names the real files; a comment in `cluster_events` on a run with no rule; the analyst's suggestion filed as #899.
