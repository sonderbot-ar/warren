# Backlog #907: a missing database row is named, not a `TypeError`

Status: merged (dec.16.2026) as v0.10.154, PR #908, merge `9c8612a`. Branch `backlog-907-missing-row`. From the analyst's paper review of scout #905 (mypy in CI).

## Problem

Warren's recorded `None` bugs come from indexing a database row that may not exist: `conn.execute(...).fetchone()[...]` on a key with no row raises `TypeError: 'NoneType' object is not subscriptable`, which names neither the table nor the key (#513: a missing ticker; #495: a NULL read). A type checker does not catch it: typeshed types `sqlite3.Cursor.fetchone()` as `Any`, so mypy (#905) sees nothing wrong.

An `ast` scan (any subscript of a `.fetchone()` call) of `main.py`, `domains/`, `shared_kernel/` and `webapp/` finds 24 places that index `fetchone()` directly. 15 of them read a query that always returns exactly one row (`SELECT COUNT(*)`, `SELECT MAX(...)` with no `GROUP BY`, `PRAGMA journal_mode`, `PRAGMA database_list`), so they cannot fail this way. The other 9 read a row by key and fail with the bare `TypeError` when the key has no row:

| Place | Row read | When it can be missing |
|---|---|---|
| `domains/news/__main__.py` `cmd_events` | `companies` by ticker | not reachable through the command: `load_aliases` runs first and refuses any company in `aliases.csv` (all eight, the same as the cases') that is not ingested (`AliasError`, found while writing Step 2's test) |
| `domains/evaluation/backtest_batch.py` `reproduce_batch` | `eval_batches.code_version` | guarded today by `batch_notes` just before; kept honest anyway |
| `domains/orchestration/report.py` (twice) | `simulations.currency`, `simulations.notes` by `sim_id` | a pipeline state naming a simulation that is not stored; only the currency read (the first simulation) can be reached: for any missing simulation `load_bands` gives no bands and the report's `KeyError` comes before the notes read |
| `domains/orchestration/nodes.py` `simulate` | `proposal_sets.run_id` by `set_id` | not reachable: `approved_shocks` joins on the set, and `shock_proposals.set_id` is a foreign key (`0012_llm.sql`), so a missing set gives no shocks and the variant is skipped first |
| `domains/orchestration/__main__.py` `cmd_reproduce` | `proposal_sets.run_id` | a pipeline state naming a set that is no longer stored |
| `domains/llm/review.py` `review_set` | `proposal_sets.run_id` | a caller passing an unknown set id (the command and the pipeline pass stored ids today; the function is public) |
| `domains/analysis/__main__.py` `cmd_reproduce` | `runs.parent_run_id` | guarded today by `reproduce` just before |
| `domains/analysis/math_engine.py` `_price_sources` | `market_fetches.last_date` by `fetch_id` | not reachable: `prices.fetch_id` is `NOT NULL REFERENCES market_fetches` (`0004_market.sql`) and no code deletes a fetch |

No number changes in this item: only the error a missing row raises.

## Plan

**Step 0. This doc and its review.** Explainer and analyst (a code-hygiene item: no method for the professor to judge). Exit: review recorded below.

**Step 1. A named error and a guard test (`shared_kernel/database.py`, `tests/shared_kernel/test_fetchone_guard.py`).**

1. `shared_kernel.database.MissingRow(LookupError)` and `one_row(cursor, what) -> sqlite3.Row`: call `fetchone()` on an executed cursor (every Warren connection sets `sqlite3.Row` as its row factory, `get_db_connection`); when there is none, raise `MissingRow(f"no {what}")`. `what` names the table and key, for example `"proposal set 12"`. It is a `LookupError`, like `SimulationListError` and `StatutoryRateError`, so a caller that already catches lookups keeps working. It says nothing about NULL columns (#495's class): a row that exists is returned as is.
2. The guard test walks every first-party file (the list `tests/shared_kernel/test_calendar.py` already uses: `main.py`, `domains/`, `shared_kernel/`, `webapp/`) with `ast` and fails on any subscript of a `fetchone()` call unless the call is `<x>.execute(<literal>, ...).fetchone()` and the literal is an always-one-row query:
   - after leading whitespace is stripped, it starts with `SELECT COUNT(`, `SELECT MAX(`, `SELECT MIN(`, `SELECT SUM(` or `SELECT TOTAL(` (any case, spaces allowed before the parenthesis), and contains none of the words `GROUP BY`, `HAVING`, `LIMIT`, `UNION`, `OFFSET`, `EXCEPT`, `INTERSECT`, `OVER` (any case, whole words only, so a column `time_limit` is not a match), any of which can make an aggregate return no row (`COUNT(*) OVER ()` on an empty table returns none). A forbidden word inside a subquery is flagged too: conservative, and no read today has one; or
   - it is exactly one of `PRAGMA journal_mode`, `PRAGMA database_list`, `PRAGMA user_version`, `PRAGMA foreign_keys` (each always returns a row; `PRAGMA table_info(x)` does not, so PRAGMAs are listed, not matched by prefix).
   The literal is the first positional argument of `execute` (a keyword `sql=` or `executescript` is not recognised, and so is flagged). It is a plain string (adjacent strings join into one) or an f-string: the prefix rule reads the f-string's text up to its first placeholder (an f-string starting with a placeholder is flagged), and the forbidden words are looked for in every constant part (`shared_kernel/snapshot.py` counts each table with `f'SELECT COUNT(*) FROM "{n}"'`). A query held in a variable, or a `fetchone()` on a cursor kept in a variable, is never allowed: the scan cannot read it. The failure names each file and line and says to use `one_row` or check for `None`. `tests/` is not scanned (a test may index a row it just wrote).
3. The guard's own tests feed it source text as inline strings (the scanner takes source and a file name): it flags a keyed read, a cursor in a variable, a `GROUP BY` aggregate, `PRAGMA table_info`, a query in a variable; it passes a plain `COUNT(*)`, a two-line literal, an f-string `COUNT`, `PRAGMA journal_mode`, and `fetchone()` with a `None` check (no subscript). Tests of `one_row`: a row is returned, no row raises `MissingRow` naming `what`, and `MissingRow` is a `LookupError`.

Step 1 lands with the guard marking today's 9 places as known (a count per file and function in the test, so `report.py`'s two reads count 2; each removed in Step 2), so the step is green and Step 2 empties the set. A new keyed `fetchone()[...]` fails at once.

Exit: the guard runs in CI and fails on a planted keyed read.

**Step 2. The 9 places use `one_row` (the files in the table).**

Each read becomes `one_row(conn.execute(...), "<table> <key>")[column]`. Tests where the missing row can be reached through a public call: `review_set` called with an unknown set id raises `MissingRow` naming it (`tests/llm/test_review.py`); the pipeline report on a state whose first simulation is not stored raises `MissingRow` naming that simulation (`tests/orchestration/test_graph.py`); `python main.py reproduce` on a state naming a set no longer stored (`tests/orchestration/test_cli.py`). The five reads that cannot be reached (`reproduce_batch`, analysis `cmd_reproduce`, `nodes.simulate`, `_price_sources`, `cmd_events`, see the table) and `report.py`'s notes read get `one_row` with no new test: a test would have to break a foreign key or call a private function. The known count in the guard test is then empty and removed.

Exit: the guard passes with no exceptions, and the full suite and `ruff` pass.

## Alternatives considered

- **mypy (scout #905).** Catches other bug kinds, but not this one: `fetchone()` is `Any`, so indexing it type-checks. #905 stays a separate question.
- **Ban `fetchone()[...]` outright.** Simpler rule, but it would rewrite 15 reads that cannot fail (`COUNT(*)` always returns a row) for no gain, and make the always-one-row reads noisier.
- **A `sqlite3.Row` factory that raises on a missing row.** `fetchone()` returning `None` is part of the DB-API; changing it for every caller would break the many places that check for `None` on purpose (`row = ...fetchone(); if row is None: ...`, about 100 of them).
- **Also flag `row = ...fetchone()` then `row[...]` with no `None` check.** That needs flow analysis across lines (was there an `if row is None` or a `row and ...` between?), which an `ast` scan does badly and would flag many correct reads. Left out: the direct form is the one that hit Warren. A follow-up can revisit it if a two-line bug is recorded.
- **Domain-specific errors per place** (`EvaluationError`, `ReviewError`, ...). Some exist, but most of the 9 places have none, and one named `LookupError` with the key in its message serves the purpose (a person sees which row is missing). A place that later needs its own refusal code can wrap it.

## Files to change

`shared_kernel/database.py`, `tests/shared_kernel/test_fetchone_guard.py`, `tests/shared_kernel/test_database.py`, the 9 places in the table and their tests (`tests/news/`, `tests/orchestration/`, `tests/llm/`, `tests/analysis/`), this doc; on merge `docs/versions.md`, `docs/team-sync.md`.

## Product impact

None. No call, field, code, text or number the app reads changes, and `webapp/` has no `fetchone()[...]`. The guard covers `webapp/` too, so a screen's future keyed read must check for a missing row. An engine call that used to fail with a bare `TypeError` on a missing row now raises `MissingRow`, a `LookupError` naming the row; nothing in `webapp/` catches `TypeError` around these calls.

## Review

dec.16.2026, Step 0.

- **Analyst: GO with changes**, no blocker. Re-ran the scan: 24 reads, 15 always one row and 9 keyed, as the doc says; nothing catches `TypeError` or `LookupError` on these paths (`graph.py` catches every exception around a node, unchanged). Taken: `OVER` forbidden and every constant part of an f-string checked; leading whitespace stripped; the table fixed for `review_set` (no `--set-id` option), `nodes.simulate` and `_price_sources` (not reachable, foreign keys) and the report's notes read (shadowed by a `KeyError` first); `cmd_events` keeps going past an uningested company and returns 2 at the end.
- **Explainer:** 12 points. Fixed: where `one_row` gets its row (the connection's row factory, and it calls `fetchone()` itself); the literal is `execute`'s first positional argument; word-bounded, case-blind matching; how f-strings are judged; `tests/` not scanned and the guard's own tests fed as strings; the known set counts per function; which places get tests and why the rest don't; how `cmd_events` reports; how the 24 were counted. Not changed: #513 and #495 are named as the recorded cases (issue links suffice); "about 100" `None` checks is a rough `grep -c 'fetchone()'` (141 calls less the 24), given as an order of size only.

## Where Step 2 differed from the plan

- **`cmd_events` gets `one_row`, not a message.** The review planned a printed message, a skip and exit 2 for a case whose company is not ingested. Writing the test showed the case can't be reached: `load_aliases` refuses first, naming the company (`domains/news/matching.py`, `AliasError`: "AAPL is not an ingested company"). A message branch would be dead code, so the read uses `one_row` like the other unreachable ones, and the command's output and exit codes are unchanged.
- **The reading rules' log gains a row.** `math_engine.py` is in the reading rules' fingerprint, so its one-line change is logged in `domains/analysis/reading_rules.md` under the same version (19): the value read is the same.

## Gatekeeper

dec.16.2026: **GO** (440 tests in the touched folders, ruff clean). Taken: an f-string PRAGMA is now flagged (the PRAGMA rule read only the text before a placeholder), with a test; the Step 1 leftover `new = seen` removed. Admitted limits of the scan, filed as a follow-up: a placeholder after an aggregate's `FROM` can carry a `GROUP BY` (the scan reads constant parts only, and `shared_kernel/snapshot.py` needs a placeholder there for the table name); `.fetchone().__getitem__(0)` and `.fetchall()[0]` are not looked for. Today's code has none of these shapes.

## Results

dec.16.2026.

- Tests: 3 new in `tests/shared_kernel/test_database.py` (`one_row` returns a row with a NULL column as is, names a missing row, is a `LookupError`); `tests/shared_kernel/test_fetchone_guard.py`, the scan over every first-party file plus 21 cases of its own (12 flagged shapes, 8 allowed, the function named); 3 reachable missing rows (`review_set` with an unknown set, the pipeline report with its first simulation not stored, `python main.py reproduce` after a set is removed by hand). Full suite: 4,362 passed, 10 skipped.
- The scan now finds no keyed `fetchone()[...]` in `main.py`, `domains/`, `shared_kernel/` or `webapp/`: the 15 always-one-row reads stay as they are, the 9 keyed reads use `one_row`.
- No real data needed: no number, stored row or command output changes.
