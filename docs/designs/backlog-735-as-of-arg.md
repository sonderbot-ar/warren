# Backlog #735: a mistyped date in the fundamentals commands gives one line, not a traceback

Issue: https://github.com/sonderbot-ar/warren/issues/735 (from the gatekeeper on PR #734, `docs/designs/backlog-732-spelling-followups.md`) · Branch `backlog-735-as-of-arg` · Version v0.10.95 when merged.

Status: In progress (dec.05.2026).

## Problem

`python -m domains.fundamentals revenue-parts show --ticker XOM --as-of 2019-13-01` and `revenue-parts halves --as-of 2019-13-01` end in a raw `ValueError` traceback from `date.fromisoformat`, raised deep inside `_as_of` (`domains/fundamentals/revenue_parts.py`). `report --as-of` fails the same way in `cmd_report` (`domains/fundamentals/__main__.py`). The command line already knows the expected form (its help says `YYYY-MM-DD`), so it should refuse a bad date itself, in one line, before any database work.

Also, `date.fromisoformat` in Python 3.11 accepts more than the help promises (`20191201`, `2019-W48-7`). A date typed in another form would be read silently. The help says `YYYY-MM-DD`; the command should take exactly that.

## Plan

**Step 0. This doc.**

**Step 1. Parse `--as-of` once, in the parser** (`domains/fundamentals/__main__.py`, `tests/fundamentals/test_revenue_parts.py`).

- A small argparse type, `_day(text) -> date`: `text` must match `\d{4}-\d{2}-\d{2}` in full and be a real calendar day (`date.fromisoformat`); otherwise `argparse.ArgumentTypeError("expected YYYY-MM-DD, got '2019-13-01'")`. argparse then prints the usage line and `argument --as-of: expected YYYY-MM-DD, got '2019-13-01'` to standard error and exits with code 2, the usual code for a usage error.
- `report`, `revenue-parts show` and `revenue-parts halves` take `--as-of` with `type=_day`. Their functions now receive a `date` (or `None`); `cmd_report` drops its own `date.fromisoformat`. `revenue_parts`, `revenue_parts_series` and `unpaired_flat_halves` already accept a `date` (`_as_of`), so nothing below the command line changes.
- Tests: each of the three commands with `2019-13-01` exits 2 with one `expected YYYY-MM-DD` line on standard error and no traceback, before any database call (the connection is a stub that fails if opened); `20191201` and `2019-W48-7` are refused too; a good date still reaches the query as a `date` (the existing halves test, unchanged, plus `report --as-of` passing a `date` to `build_report`).
- Exit: full suite, `ruff check .` and `ruff format --check .` green.

## Alternatives considered

- **Catch `ValueError` around the query** and print it. Would also swallow real bugs that raise `ValueError` deep in the reading rules. Rejected.
- **A shared helper in `shared_kernel` for every command line** (analysis, evaluation, orchestration have the same `date.fromisoformat` pattern; orchestration already catches it). Worth doing, but it touches four command lines and the analysis one takes a repeatable `--as-of`. Kept to the issue's scope; filed as a follow-up so the fundamentals helper can move to the kernel then.
- **Accept every ISO form `fromisoformat` takes.** The help promises one form, and a silently read week date is worse than a refusal. Rejected.

## Files to change

- `domains/fundamentals/__main__.py`: `_day`; three `--as-of` arguments; `cmd_report`.
- `tests/fundamentals/test_revenue_parts.py`: the command-line tests.
- On merge: `docs/versions.md`, `docs/team-sync.md`. The build plan has no row for backlog items.

## Product impact

None. The app never goes through these command lines; no output, field or code changes. No brief question is served, changed or broken.

## Data

None needed: argument parsing only, checked with stub connections.
