# Backlog #738: one date check for every command line

Issue: https://github.com/sonderbot-ar/warren/issues/738 (from PR #737, `docs/designs/backlog-735-as-of-arg.md`, and its gatekeeper) · Branch `backlog-738-as-of-everywhere` · Version v0.10.96 when merged.

Status: Done (dec.05.2026). Merged as v0.10.96 (PR #740, merge `97c17b7`); gatekeeper GO (3,525 passed, 10 skipped; ruff clean); CI green. Follow-up #741.

## Problem

v0.10.95 made the fundamentals command lines refuse a mistyped `--as-of` in the parser (`_day` in `domains/fundamentals/__main__.py`). The other three command lines still parse their dates after the parser, with `date.fromisoformat`:

- `domains/analysis/__main__.py`: `dcf` (a repeatable `--as-of`), `fallbacks`, `debt-checks`, `misdated-scan`, `reported`, `series`. A bad date ends in a `ValueError` traceback.
- `domains/evaluation/__main__.py`: `backtest --actuals-as-of`, `rescore --actuals-as-of`, `track-record --as-of`, `past-events --as-of`, and the day bounds `ranges origins --from/--to`, `grid --end`, `run-grid --from/--to`. A traceback too.
- `domains/orchestration/__main__.py` (`python main.py run --as-of`) catches the error itself and exits 2, but with its own message.

All of them, through `date.fromisoformat` in Python 3.11, also read forms the help does not promise (`20191201`, `2019-W48-7`) silently. A date typed in another form is worse read than refused.

A second, smaller gap from the issue: no test shows that `revenue-parts show --period … --as-of` hands a `date` to `revenue_parts` (`cmd_revenue_parts_show`, the `--period` branch).

## Plan

**Step 0. This doc.**

**Step 1. One date type in the shared kernel** (`shared_kernel/cli.py`, `domains/fundamentals/__main__.py`, `tests/shared_kernel/test_cli.py`, `tests/fundamentals/test_revenue_parts.py`).

- Move `_day` to `shared_kernel/cli.py` as `day(text) -> date`, unchanged: exactly `[0-9]{4}-[0-9]{2}-[0-9]{2}` (ASCII digits) and a real calendar day, else `argparse.ArgumentTypeError("expected YYYY-MM-DD, got '…'")`. A command-line helper with no data rule in it, so it sits beside, not inside, `shared_kernel/calendar.py`.
- The fundamentals command line imports it; its #735 tests run unchanged.
- Unit tests of `day` itself: good days (including 29 February in a leap year), and the refused forms from #735 plus `2019-2-1`, ` 2019-02-01` (a space) and `2019-02-01T00:00`.
- The missing `revenue-parts show --period FY2019 --as-of 2019-06-30` test: a stubbed `revenue_parts` receives `date(2019, 6, 30)`.
- Exit: the suite green.

**Step 2. Analysis, evaluation and orchestration parse their dates in the parser** (the three `__main__.py`, tests beside each command line's existing tests).

- Every day-valued option listed above takes `type=day`; the command functions receive a `date` or `None` (for `dcf`, a list of dates) and drop their own `date.fromisoformat`. Options that are not days are untouched (`run-grid --since` is a UTC time).
- `_actuals_as_of` in the evaluation command line takes a `date | None` instead of text; its "has not ended yet" refusal is unchanged. Its test passes dates instead of strings, same assertions.
- `cmd_run` in orchestration drops its own `try/except`; the parser refuses the date, with exit code 2 as before. `main()` now raises `SystemExit(2)` for it instead of returning 2; `main.py` passes either to `sys.exit`, so the shell sees 2 both ways. Its test `test_a_bad_date_exits_2` asserts the same code through `SystemExit`, and now also the error line.
- An empty value (`--as-of ""`) is now refused everywhere, as in #735. Before, the analysis and evaluation commands read it as "no date" (`if args.as_of`). Leaving the option out is the one way to get the default day.
- `rescore --actuals-as-of` keeps its current behaviour (no "has not ended" check): adding one is a rule change, not parsing, and is out of scope.
- `misdated-scan` keeps its `try/except ValueError` around `scan`: it catches the scan's own refusals, not the date.
- The defaults stay the same: `ranges.FIRST_ORIGIN`, `ranges.LAST_ORIGIN` and `grid.GRID_END` are already `date`s.
- Help texts that misstate the default or the form are corrected on the way: `fallbacks --as-of` says "default: today" but uses the last day ended in New York; `ranges origins --from/--to` say "origin month" for a day.
- Tests (new `tests/analysis/test_cli_dates.py`, `tests/evaluation/test_cli_dates.py`, and `tests/orchestration/test_cli.py`): every command that takes a day option, given `2019-13-01`, exits 2 with argparse's usage block and the line `error: argument <option>: expected YYYY-MM-DD, got '2019-13-01'` on standard error (the option as typed: `--as-of`, `--actuals-as-of`, `--from/--to`, `--end`), nothing on standard output, no traceback, and no database opened (the connection is a stub that fails if called); and a good date reaches the command's query as a `date` on one command per module (the existing tests already run `dcf`, `reported`, `series`, `debt-checks`, `misdated-scan`, `track-record`, `past-events`, `rescore`, `ranges origins` and `run` with good dates end to end, so they show the commands still work with a parsed `date`).
- Exit: full suite, `ruff check .` and `ruff format --check .` green (unused `date` imports removed); `grep -n "fromisoformat" domains/*/__main__.py` finds only the analysis module's parse of a stored download time (`chosen_day_notes`), not a typed day.

## Alternatives considered

- **Keep each command line's own parsing and only catch `ValueError`.** Leaves four copies of one rule and still reads week dates silently. Rejected.
- **Put `day` in `shared_kernel/calendar.py`.** That module holds the day-end rule every data source shares; a parser helper there blurs it, and the day-end import scan (v0.9.2) watches that module's names. A separate module is clearer.
- **Leave `--from/--to/--end` alone** (the issue names `--as-of`). They are days typed on the same command lines with the same traceback; one rule for every day option is simpler to explain than a list of exceptions. Taken in.

## Files to change

- New `shared_kernel/cli.py`; `domains/fundamentals/__main__.py`, `domains/analysis/__main__.py`, `domains/evaluation/__main__.py`, `domains/orchestration/__main__.py`.
- Tests: new `tests/shared_kernel/test_cli.py`, new `tests/analysis/test_cli_dates.py` and `tests/evaluation/test_cli_dates.py`, `tests/fundamentals/test_revenue_parts.py`, `tests/evaluation/test_backtest_batch.py`, `tests/orchestration/test_cli.py`, and a new date-refusal test per command line.
- On merge: `docs/versions.md`, `docs/team-sync.md`. The build plan has no row for backlog items.

## Design review (dec.05.2026)

- **Explainer**, three blockers, all taken: every `date.fromisoformat` on a parsed option goes in the same edit (including `dcf`'s list and `_actuals_as_of`); unused `date` imports go so ruff stays green; the exit scan now looks for any `fromisoformat` in the four command lines, not only `fromisoformat(args`. Ideas taken: the test files are named; the error is argparse's usage block plus one line, not one line; the empty value becomes a refusal (said in Step 2); `rescore` gets no new "not ended" check; `misdated-scan`'s `try/except` stays; the default constants are already dates; `main.py` passes a `SystemExit` through unchanged; two wrong help texts fixed. Checked and not a break: no test builds a `Namespace` with a string date and calls a `cmd_*` directly (`grep -rn "Namespace(" tests`).
- Analyst and professor not run: argument parsing on engine-only command lines, no number or method.

## Product impact

None. The app never goes through these command lines (it calls the queries directly); no output, field or code changes. No brief question is served, changed or broken.

## Data

None needed: argument parsing only, checked with stub connections.
