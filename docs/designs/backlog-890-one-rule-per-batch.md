# Backlog #890: one headline rule per scored batch

Status: merged (dec.15.2026) as v0.10.149, PR #893 (merge `fde574c`), after CI and a gatekeeper GO. Branch `backlog-890-one-rule-per-batch`. From the #867 design review (analyst) and the PR #888 gatekeeper.

## Problem

Since v0.10.148 (#867), new news event runs use headline rule version 2 (holding notices dropped); all 203 stored event runs use version 1 (on the dec.10 snapshot every event run carries the same `headlines_sha256`, `462b07b1…`, and so do the event runs behind every proposal set of all five stored backtest batches).

A backtest batch (`domains/evaluation/backtest_batch.py`, `run_backtest`) scores, per case, the current proposal sets (`propose.current_set`), which read the case's newest classified event run (`propose.latest_event_run`). If some cases are classified again on version 2 events and others are not, the next M8- or M10-style batch mixes the two rules silently: part of the "AI shocks" column would read news with holding notices and part without, and nothing in the batch says so. The batch notes record the set ids, and a set names its event run, so the rule could be dug out afterwards, but no one is told and nothing refuses.

The gatekeeper on PR #888 added two small items: pin version 1's hash on a fixed input, so a change to the code that version 1 hashes can't slip through (every stored run's rebuild depends on it), and compile the notice patterns once instead of on every headline.

## Plan

**Step 0: record the rule of every case in the batch, and refuse a mix.**

1. `backtest_batch.news_read(conn, case_id, set_ids)`: for each variant (`named`, `masked`) of the case that was classified, the event run it read (the set's `event_run_id`; for a quiet variant with no set, `propose.latest_event_run`, the run whose events were checked and found empty) and that run's `params_json`: the headline rule's hash (`headlines_sha256`, `None` for a run made without a rule, as in old tests), the alias set's hash and the clustering parameters. Together these are the case's *news reading*. A variant never classified records nothing. A set whose event run is missing is an `EvaluationError` for that case (the foreign key makes it impossible today).
2. `run_backtest` reads this for every case it will score (the cases whose current sets were found, before the batch is created). `None` counts as a value like any hash. If the cases hold more than one news reading, it raises `EvaluationError` and stores nothing: the message names what differs (the headline rule, the alias set, or a clustering parameter), and for each reading its rule version when today's code knows the hash (else the first 12 characters), its number of cases and the first five case ids in case order. It says to classify the other cases again on one reading, or to pass `headline_rule_version` to score one rule's cases.
3. `run_backtest(..., headline_rule_version=N)` (CLI `--headline-rule N`): the cases whose news reading has rule version N are scored; every other planned case is stored as a failure with the reason "read news under headline rule version M, the batch scores version N". The batch keeps every case listed, so the track record's newest grid batch never silently shrinks: a left-out case shows as failed in the report and the track record. The kept cases must still share one news reading (an alias or parameter difference is still refused).
4. The batch notes gain `headline_rules` (`{case_id: {variant: sha256 or null}}`, scored cases only) and `news_params` (the one news reading's parameters, or null when no case read news). The version is not stored: a hash is what the event run stores, and the version is looked up from it when shown.
5. `reproduce_batch` checks, when the notes have `headline_rules`, that each case's rules now equal the stored ones, and names any difference. Batches stored before this have no key and are not checked for it (their sets are still checked, as now).
6. The backtest report's opening paragraph names the rule: "News read under headline rule version N" (or the short hash, or "no headline rule"), from the notes; a batch stored before this says "headline rule not recorded (batch made before v0.10.149)".

How a v1 case gets classified on version 2 is not this item: it costs AI calls and needs a written plan and the owner's card for the cost. Filed as a backlog issue (below). Until then, refusing keeps every new batch on version 1.

Naming a version needs today's rules by hash, which needs the alias set (`matching.headline_rules(conn, load_aliases(conn))`). `backtest_batch.rule_versions(conn)` returns `{sha256: version}`, or `{}` if the aliases can't be loaded (an `AliasError`, e.g. a database without the companies the alias file names); names then fall back to the short hash. The record and the refusal never depend on it.

Tests (`tests/evaluation/test_backtest_batch.py`, Test Corp): a batch records `headline_rules` and `headline_rule` for its case; two cases whose event runs carry different `headlines_sha256` are refused with both rules and their counts named and no batch, failure or result row stored; two cases on the same rule pass; a quiet variant records its latest event run's rule; editing an event run's stored rule after the batch makes `reproduce_batch` name the difference; a batch whose notes lack the key reproduces as before; the report line for a known version, an unknown hash, no rule, and an old batch. Exit: all pass, and `python -m pytest -q`, `ruff check .`, `ruff format --check .` pass.

**Step 1: pin both rule versions' hashes on a fixed input.**

`tests/news/test_headline_rule_hash.py`: a fixed companies table (two companies), a fixed alias set, and fixed headline, exclude and notice files written in the test; `load_headline_rule(version=1)` and `(version=2)` must give two literal hashes written in the test. A change to what either version hashes fails the test; the fix is a new version number, never a new literal for an old version (said in the test's docstring). Exit: passes; a deliberate change to version 1's hashed parts (for example sorting the excludes differently) fails it, checked by hand once and noted in Results.

**Step 2: compile the notice patterns once.**

`is_notice` builds each notice regex and each ticker regex on every headline. A module-level cache (`functools.lru_cache` keyed on the rule's `notices` and on `(cik, tickers)`) returns the compiled patterns, so the rule stays a plain frozen dataclass and its hash is untouched. The match semantics are the same patterns, searched the same way, one by one. Tests: the existing `is_notice` and `about_headline` tests pass unchanged; a new test checks the cache returns the same compiled objects on a second call. Speed measured on `rule-effect --old-version 1` against the dec.10 snapshot, before and after, in Results.

## Alternatives considered

- **Read each case's newest event run on a chosen rule** (filter `latest_event_run` by rule). It would let a batch score v1 sets of a case that has since been run on v2, but it changes how the pipeline picks events; the chosen-version failures (item 3) give the safety without it.
- **Fail only the minority cases, automatically.** The batch would silently shrink to whichever rule happened to be more common; the default refusal and an explicit version make the choice visible.
- **Separate batches per rule.** Turned down after review: the track record takes the newest all-grid batch (`track_record.grid_batch`, `domains/evaluation/track_record.py:929`), so a small v2 batch would replace the 175-case one with no warning.
- **Store the version beside each `eval_results` row** (a migration). The rule is a property of the case's event run, which the notes already name through the sets; a column per row repeats it hundreds of times. The notes are the batch's record of inputs (guidance hash, actuals date), so the rule belongs there.
- **Precompile inside `HeadlineRule`** (a compiled field). Needs `compare=False` and care that it never enters the hash; the cache keeps the dataclass as it is.

## Files to change

- `domains/evaluation/backtest_batch.py`, `domains/evaluation/backtest_report.py`.
- `domains/news/matching.py` (Step 2 only).
- `tests/evaluation/test_backtest_batch.py`, `tests/news/test_headline_rule_hash.py` (new), `tests/news/test_headline_rule_hash.py` also holds the cache test.
- This doc; `docs/versions.md`, `docs/team-sync.md` after merge.

## Review

Design review dec.15.2026 (explainer and analyst; no professor, as no method or teaching claim changes).

- **Analyst: accept with changes.** Premise checked on the dec.10 snapshot: all 203 event runs share one rule hash (`462b07b1…`, which today's version 1 code reproduces; version 2 is `763a3c25…`), one alias set and one set of clustering parameters; named and masked never read different event runs; nothing outside `backtest_batch` reads events for scoring (`grid_run` only starts or resumes pipelines). Blocker 1, "score them in separate batches" would silently shrink the track record, which reads the newest all-grid batch, and "Product impact: none" was wrong: taken (the escape dropped; `--headline-rule` records the left-out cases as failures; product impact rewritten). Blocker 2, no plan or cost for classifying v1 cases on v2, and a resumed failed grid case is clustered again on v2 (`grid_run.py:125`, `nodes.py:287`): taken as a new backlog issue, since it costs AI calls and needs the owner's card. Suggestions: compare the alias set and clustering parameters too, and name what differs: taken (the news reading). Pin version 1 against the real stored hash: checked here and in Results; not a test, as CI has no stored data.
- **Explainer:** restated it correctly. Taken: variants named, `None` counts as a value, "planned" defined, which five ids, a missing event run, the cache file named. The literal hashes in Step 1 are computed once by today's code from the fixed inputs and written in the test.

## Product impact

Small, protective. The track record (brief Q6) and past events read the newest backtest batch (`track_record.grid_batch`, `past_events.case_runs`). Refusing a mixed batch means a new batch never silently mixes rules in what students see; with `--headline-rule`, a left-out case shows as a failed case. No output is added, renamed or removed; new batches' notes gain two keys; no stored run, number, hash or stamp changes.

## Results

- **Step 0.** On the dec.10 snapshot every case reads one news reading: the 26 event cases and the 176 grid cases all have current sets on event runs under headline rule version 1 (`462b07b1…`, which today's version 1 code gives), one alias set and the same clustering parameters, so the next batch passes the check and records it; with version 2 chosen, all 176 grid cases would be stored as failures ("read news under headline rule version 1, …"), as they should. No batch was run (scoring is unchanged), and the five stored batches reproduce as before, without the new keys. 9 new tests in `tests/evaluation/test_backtest_batch.py`.
- **Step 1.** Version 1 and version 2 pinned on a fixed input (`979a3d52…`, `306c50ab…`). Checked by hand: hashing version 1's excludes in reverse order fails both pins.
- **Step 2.** Patterns compiled once. No measurable speed-up: `rule-effect --old-version 1` on the snapshot took 255–265 s with the change and 248–262 s without (two runs each); Python's own pattern cache already held them. Kept, since it is harmless and the hash is untouched; the time goes elsewhere.
- Full suite: 4264 passed, 10 skipped; `ruff check .` and `ruff format --check .` clean.
- Follow-up filed as #892: a plan and a cost for classifying the stored cases again on version 2 (analyst blocker 2).

Gatekeeper (PR #893): GO. 4264 passed, 10 skipped, ruff clean; blockers in; no test weakened. Note not taken: `--headline-rule` says "version N is not known here" when the aliases can't be loaded; on a real database they load, and the batch is still refused rather than mixed.
