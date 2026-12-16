# Backlog #899: a headline rule option on classify, stability and events

Status: built (dec.16.2026), PR #901. Branch `backlog-899-rule-option`. From the #892 item 2 design review (analyst, PR #898).

## Problem

Since v0.10.151 a pipeline fixes its headline rule at start (`--headline-rule` on `python main.py run` and `run-grid`) and reads it from its own event run on resume (`domains/orchestration/nodes.py`, `pipeline_rule`). Three commands outside the pipeline still load today's default (version 2) with no way to choose:

1. `python -m domains.llm classify` (`domains/llm/__main__.py`, `cmd_classify`). `extract.classify_case` clusters the case again under the rule it is given (`extract.py`, `cluster.run_events(..., rule=rule)`) and writes a `case_llm_status` row for the new event run. `propose.latest_event_run` reads the newest of those rows by row order, so the proposals, the backtest and the past-events readers then follow a version 2 event run for a case whose other answers are on version 1. `classify` selects from the 26 event cases in `domains/cases/cases.csv` (`__main__.py`, `_cases`), all on version 1 (a grid case shares a case id only when its ticker and date match an event case's, `orchestration/state.py`), so running it on any of them today moves the case to version 2 by accident, and pays for AI calls on events nobody asked for.
2. `python -m domains.llm stability` (`cmd_stability`): the M6 stability check, which clusters the first ten cases again under today's rule. It stores no classification, but it can't be repeated on the rule the M6 result was measured on.
3. `python -m domains.news events` (`cmd_events`): clusters and stores event runs under today's rule only.

## Plan

**Step 0. This doc and its review.** Explainer and analyst (a small command-line change in two domains; the professor has no method to judge). Exit: review recorded below.

**Step 1. One lookup for the rule an event run read (`domains/news/matching.py`, `domains/orchestration/nodes.py`).**

1. `matching.run_rule(conn, event_run_id, aliases) -> HeadlineRule | None`: the rule whose hash the event run stored (`params_json["headlines_sha256"]`), looked up in `headline_rules(conn, aliases)`; `None` for a run stored with no rule (as `cluster.rebuild` reads it). A missing run, or a hash no version gives today (the alias set or a rule file changed), raises `matching.RuleNotFound` (a `ValueError`) with the two messages `pipeline_rule` gives today: `no event run <id12>`, and `event run <id12> read a headline rule no version gives today (the alias set or a rule file changed), so its news can't be read again`. A run with no rule has no `headlines_sha256` key (`cluster.py`, the key is only written with a rule).
2. `nodes.pipeline_rule` uses it and turns `RuleNotFound` into `PipelineError` with the same message. No behaviour change.

Tests (`tests/llm/test_rule_option.py`, beside Step 2's, to share the news fixture): a run stored on version 1 and on version 2 gives that version; a run with no rule gives `None`; an unknown run and an unknown hash raise `RuleNotFound`. The pipeline tests of #892 pass unchanged.

**Step 2. `--headline-rule {1,2}` on the three commands (`domains/llm/__main__.py`, `domains/news/__main__.py`).** Default `None`.

1. `classify`: the rule of every selected case is settled before the client is made and before any AI call (outside `_with_client`, so a refusal is not hidden by a missing key, and the dry run refuses the same way). A *variant* is one of `extract.VARIANTS` (`named`, `masked`: the AI reads the headlines with or without the company's name); `--variant` selects one or both.
   a. With the option, its version, for every case (an explicit choice wins, also over a case whose variants disagree).
   b. Otherwise the rule of the case's latest event run (`propose.latest_event_run`) in **every** variant that has one, not only the selected ones (analyst blocker: `--variant masked` on a case whose `named` answers are on version 1 must stay on version 1). A case with no `case_llm_status` row in any variant has never been classified.
   c. Otherwise (never classified) today's default, `matching.HEADLINE_RULE_VERSION`.
   If, under (b), the variants' latest runs read different rules, or a run's rule is not found (`RuleNotFound`), the whole command prints each such case with the reason, says to pass `--headline-rule`, and exits 2 with no AI call for any case.
   A run stored with no rule gives `None`, passed to `classify_case`, whose `rule` is widened to `HeadlineRule | None` (`items_as_of` already takes `None`). Re-running on the same rule makes no new event run: `run_events` returns the stored run for the same inputs (`cluster.py`, the run id is a hash of its inputs), and the `INSERT OR REPLACE` gives that run's status row a new row id, so it stays the latest.
   Each case's line ends `  rule v<N>` (`  rule none` for no rule).
2. `stability` and `events`: the option's version, or today's default. `events` ends each case line with `  rule v<N>`; `stability` prints `headline rule v<N>` first, so a run on version 2 is not compared by mistake with the M6 result, measured on version 1.

Tests (`tests/llm/test_rule_option.py`; the `wired` fixture moved from `tests/llm/test_cli.py` to `tests/llm/conftest.py`, by the fixture homes rule): a case classified on version 1 is classified again on version 1 with no option (its new `case_llm_status` row points at the version 1 event run, and no version 2 run is made); with `--headline-rule 2` it moves to version 2; a new case takes today's default; `--variant masked` on a case whose `named` answers are on version 1 classifies `masked` on version 1; a case whose variants are on different rules is refused with exit 2 and no AI call, for real and in the dry run, and with the option it runs on the option's version; a case on a run with no rule runs with no rule; an unknown version is refused by argparse; `events --headline-rule 1` stores a run with the version 1 hash; `stability --headline-rule 1` passes version 1 to `extract.stability`.

Exit: none of the three commands can move a stored case to another headline rule unless the option asks for it.

## Alternatives considered

- **The option only, default today's** (as the issue first sketched for all three). Simple, but a plain `classify` on a stored case would still move it to version 2: the accident the issue is about. The issue itself asks for the case's own rule by default on `classify`.
- **Refuse `classify` on a stored case unless the option is given.** Safer still, but it breaks re-running a case after a failed AI answer, the common use, for no gain: the case's own rule is the right one there.
- **Default `events` and `stability` to the case's own rule too.** `events` is used to look at clustering under the current rule, and it writes no `case_llm_status`, so it can't change what a case's answers read. `stability` stores no classification. Today's default with the option is enough. (`events` does store event runs, but `propose.latest_event_run` reads `case_llm_status`, which only `classify` and the pipeline write, so a run `events` makes is never a case's latest.)

## Files to change

`domains/news/matching.py`, `domains/orchestration/nodes.py`, `domains/llm/__main__.py`, `domains/news/__main__.py`, the tests above, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.

## Product impact

None. No screen, call, field, code or text the app reads changes. Brief Q5 and Q6 (`docs/product/brief.md`: the forecast with its range, and what happened in similar past events) read stored runs and grid batches, which stay on version 1; this keeps a hand-run `classify` from moving one of them to version 2 by accident.

## Review

dec.16.2026, Step 0.

- **Analyst: GO with changes.** Blocker taken: the rule comes from every variant that has a latest run, not only the selected ones (`__main__.py` `_variants`; `0012_llm.sql` key), with a test. Suggestions taken: settle rules before `_with_client`, which returns 0 whatever `work` returns and checks the key first; widen `classify_case`'s `rule` to accept `None`, with a test; keep both of `pipeline_rule`'s messages; correct the claim about grid cases (`classify` selects from `cases.csv` only); `stability` prints its version.
- **Explainer:** 14 points. Answered in the text: what a variant is and how it is selected, whole-command refusal, "never classified", no-rule runs and how they are stored, the option over a mismatch, the messages, the default's constant, reuse of the stored run, why `events` runs are never a case's latest, the output text, the dry run, what Q5 and Q6 are. Point 14 (empty Review) is this section.

## Results

dec.16.2026.

- Tests: 18 in `tests/llm/test_rule_option.py` (4 for Step 1, 14 for Step 2). Full suite: 4,319 passed, 10 skipped. CI green.
- Real data (the dec.10 snapshot, read-only, no AI call): with no option, `case_rules` gives version 1 for all 26 case-library cases, each from its own latest event run in both variants; none is refused. Before this change, `classify --all-cases` would have clustered all 26 again on version 2. A full dry run of `classify --all-cases` was started and stopped: it copies the whole database first, and the rule check it would repeat is the one above.

## Gatekeeper

dec.16.2026: GO, no blocker (ruff clean; 401 LLM, news and orchestration tests passed). Follow-ups taken: the test file names above, and these Results. Noted: a real `classify` now applies migrations before the key is read; migrations are idempotent and every other command applies them on start, so left as is.
