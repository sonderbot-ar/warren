# Backlog #789: the year-end check of the change-of-basis flags, as a command

Status: built, PR open (dec.09.2026). Branch `backlog-789-basis-flags-check`.

## Problem

v0.10.114 (#785 items 1 and 4) leaves pairs whose quarter was a change of reporting basis out of an information-only line. The flags come from `run_ranges.basis_flags` (the `restated_basis` code of `domains/evaluation/hindsight.py`), read once per company with the filings public on the build's `actuals_as_of`. Its design doc (`docs/designs/backlog-785-apple-basis.md`, Results) claims the flags are point in time: read at each year end 2019–2025 they equal the final flags restricted to the pairs filed by then (56 checks, no difference). That check was a one-off script and is not in the repo (PR #787 gatekeeper), so nobody can run it again after the next ingest. #789 asks for it as a command or a data test.

## What the check says

For a company and a day Y (below, "which days"), a flag is a triple (origin, period, item). Two sets:

- **read on Y:** `basis_flags(conn, ticker, Y)`, recomputed with only the filings public on Y;
- **final, cut at Y:** `basis_flags(conn, ticker, F)` with F the build's `actuals_as_of` (default: the newest build), keeping the triples whose origin is dated before Y (`as_of < Y`, the rule `basis_flags` itself uses, `run_ranges.py`) and whose item's actual was filed on or before Y (`baseline_errors.actual_filed_at`, the latest filing among the actual's inputs, stored per origin, period and item since M9; the comparison is the same "on or before" as `ranges.known`, which is not called).

The flags are point in time when the two sets are equal on every day checked; one *check* is one company on one day. A difference is listed by its kind:

- `later_only`: due by Y but not read on Y (a flag that needed a later filing to appear, so the line without changes of basis would have dropped a pair nobody could yet call a change of basis);
- `look_ahead`: read on Y although its item's actual was filed after Y. **This is what a leak looks like** (professor, item 1): the flag used a filing not yet public;
- `taken_away`: read on Y and gone from the final flags (a later filing took it away). Not a leak, but a sign that #785 should read flags by date rather than once at F (analyst, suggestion 3);
- `undated`: a final flag with no stored `actual_filed_at` for its item, so it cannot be cut by date (the check fails rather than guessing; the flag is left out of both sides);
- `date_mismatch`: a final flag whose own date, the newest filing behind its quarter's revenue and EBIT actuals (the day `hindsight` reads the year-before figure on, `hindsight.py`), is not its stored `actual_filed_at` (analyst, suggestion 2: the two dates come from separate code paths).

The last two are found once, on F. `undated` and `date_mismatch` need `basis_flag_dates`, a sibling of `basis_flags` (same loop, same answer as a set) that also returns each flag's own date.

**Which days** (analyst blocker 1, professor suggestion 2). Year ends alone can pass while a flag is wrong: the ranges use pairs on every origin day, and a flag that appeared after a later filing in the same calendar year (J&J's FY2023Q3 pair filed 2023-10-27, its 10-K 2024-02-16) would be read correctly by December 31. So a company is checked on each December 31 from `--from-year` (default 2019) to `--to-year` (default F's year), **and on every day one of its actuals was filed in those years (`baseline_errors.actual_filed_at`, all of the company's misses, flagged or not) and the day before**. Flags can only appear or go when an actual is filed, so this sees every state the flags pass through, including one that comes and goes between two year ends. Days on or after F are skipped (on F the sets are one). Year ends are calendar, not fiscal: they are only extra days now.

**What it cannot catch** (analyst suggestion 1, professor suggestion 3). Both sides come from the same `basis_flags` and read facts through the same `filed_at` filter, so the check tests the dating in the flag logic, not the dates stamped on the facts (an amendment stamped with its original's date would pass), nor whether `restated_basis` itself is right (the same wrong flag at every date passes).

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor. Exit: review recorded below.

**Step 1. The check** (`run_ranges.basis_flag_dates`; `scaled_ranges.check_days`, `basis_flags_check`, `BasisCheck`, `BasisDifference`, `render_check`; the command `python -m domains.evaluation ranges basis-flags-check [--build B] [--ticker T] [--from-year YYYY] [--to-year YYYY]`, with a shared `year` type in `shared_kernel/cli.py`; exit 0 with "N checks, no difference", 1 with every difference listed, 2 on a usage error or a reversed year range). Tests on a fake `basis_flag_dates` (monkeypatched) and a small in-memory store: a flag read on its own filing day passes; one that appears after its filing in the same calendar year is `later_only` (a year end alone would miss it); one read before its filing is `look_ahead`; one that comes and goes inside a year is `taken_away` twice; `undated` and `date_mismatch`; an origin dated on the day is not due that day; an EBIT flag filed after revenue is cut by its own item's date (analyst, suggestion 4); the days rule. Exit: `pytest -q`, `ruff check .` and `ruff format --check .` green.

**Step 2. Real run.** On the dec.08 snapshot, build `ranges_2026-11-25_1`: record the checks, any difference and the run time below and in the #785 doc's Results. Exit: results written, whichever way they fall.

## Alternatives considered

- **A slow pytest marked for data runs.** CI starts with an empty `data/`, so it would always skip there; a command is what a person or a cloud run actually types after an ingest, and its exit code serves a script. The unit tests keep the comparison logic in CI.
- **Cutting the final flags by the pair's `filed_at` (the later of the revenue and EBIT filing dates).** Coarser: an EBIT flag could be expected only once revenue is also filed. Per item is what `against_actuals` itself does. Both are the same day for the eight companies today; the per-item rule is the stricter test.
- **Year ends only (v0.10.114's 56 checks), or each flag's own filing day only.** Year ends miss a flag that comes late in the same year (analyst, blocker 1); a flag's own filing day misses one that comes and goes, since a flag gone by F has no day of its own (found by Step 1's test). Every filing day costs about 2 minutes instead of 22 s; `--ticker` and the year options narrow it.

## Design review

dec.09.2026, on the first draft. Explainer: 15 gaps; taken where they were real (what one check is; "filed" defined; the default build; the cut copies `known`'s comparison and does not call it; year ends are calendar; undated flags leave both sides; how the test fakes the flags); left: the restore step is CLAUDE.md's, the eight companies are the universe file's, and brief Q3, Q6 and #785 item 5 are named where they live. Professor: GO; suggestions 1 (say which kind is a leak: `look_ahead`), 2 (filing days, not only year ends) and 3 (the limit) taken; the student card "Could Warren have known this then?" left to the front-end team. Analyst: NO-GO on one blocker, taken (filing days); suggestions 1 to 4 taken (`date_mismatch`, the limit, `taken_away` worded as a cue, the EBIT-after-revenue test). The analyst's read-only run on J&J, Coca-Cola, Exxon and P&G found no difference on each flag's filing day.

## Files to change

- `domains/evaluation/run_ranges.py` (`basis_flag_dates`; `basis_flags` keeps its answer), `domains/evaluation/scaled_ranges.py`, `domains/evaluation/__main__.py`, `shared_kernel/cli.py`
- `tests/evaluation/test_scaled_ranges.py`, `tests/shared_kernel/test_cli_options.py` (the two plain-text options listed)
- `docs/designs/backlog-789-basis-flags-check.md`, `docs/designs/backlog-785-apple-basis.md` (one line under Results), then `docs/versions.md`, `docs/team-sync.md` on merge

## Product impact

None: an engine-only check command. No stored row, field, code, text or number the app reads is added, renamed or removed. It keeps true a claim behind brief Q3 and Q6 (how sure a forecast is, and how Warren's ranges have done) once #785 item 5 makes a scaled range the shown one.

## Results

dec.09.2026, on the dec.08 snapshot (schema 26), build `ranges_2026-11-25_1` (final day 2026-11-24): `python -m domains.evaluation ranges basis-flags-check` gives **546 checks, no difference** (exit 0) in 2 min 11 s.

| Company | Flags (origin, quarter, item) | Days checked |
|---|---|---|
| Apple | 0 | 67 |
| Caterpillar | 0 | 67 |
| J&J | 87 | 69 |
| Coca-Cola | 68 | 69 |
| Microsoft | 0 | 69 |
| P&G | 6 | 69 |
| Walmart | 0 | 67 |
| Exxon | 43 | 69 |

No flag is read before its actual was filed, none comes late, none is taken away by a later filing, every flag has a stored filing date and each flag's own date equals it. A first build of the command that checked only year ends and each flag's own filing day gave 84 checks, no difference, in 22 s; v0.10.114's one-off year-end script gave 56. Nothing in the app or any stored row changes.

## PR review

Gatekeeper GO on PR #790 (3,866 passed; J&J and P&G re-run: 138 checks, no difference, matching the table). Taken: note 1, filing days after `--to-year` are no longer checked (the default `--to-year` is F's year, so the result above is unchanged). Left to backlog (#791, v0.10.116: the stored date is already the quarter's, so the real case is a flag read from part of a quarter, now `partial_quarter`; `no_filing`; the property test): a flag's own date per item rather than per quarter (a company that files revenue before EBIT would show a false `date_mismatch`), a clearer kind for a flag with no filing behind it, and a property test of the days rule.
