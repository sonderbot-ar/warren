# Backlog #653 items 4 and 5: two tests for the nested-period check

Issue: https://github.com/sonderbot-ar/warren/issues/653 (items 4 and 5, from the PR #667 gatekeeper) · Branch `backlog-653-zero-and-print` · Version v0.10.72 when merged.

Status: Done (nov.30.2026). Merged as v0.10.72 (PR #669, merge `85a7d29`); gatekeeper GO, CI green. Items 2 and 3 of #653 stay open (they need ecfr.gov and xbrl.us).

## Problem

v0.10.71 made the nested-period check compare two negative figures in one filing by size, and skip a pair with one side below zero (`domains/fundamentals/nested_periods.py`, `_same_side`). Two shapes the code already handles have no test:

4. **A zero shorter period inside a negative longer one** (Q3 0 inside nine months −250M). `_same_side(0, -250e6)` is false, so the pair is skipped as a sign question. Only the mirror (negative inside zero) is tested today (`test_a_negative_figure_on_one_side_only_is_not_compared`).
5. **The full-dollar print for two negative figures that round to the same millions** (−250,000,004 inside −250,000,000). `_nested_clash_line` compares the printed millions, sign included, so both print in full dollars. Only the positive case is tested (`test_the_quality_report_shows_a_small_excess_in_full`).

Items 2 and 3 of #653 still need ecfr.gov and xbrl.us, which the cloud runs cannot reach; they stay open.

## Plan

**Step 0. This doc.**

**Step 1. The two tests** (`tests/fundamentals/test_nested_periods.py`), tests only, no code change:

- `test_a_zero_quarter_inside_a_negative_period_is_not_compared`: Q3 0.0 and nine months −250M in one 10-Q; also −0.0 against −250M (a negative zero is not below zero in Python, so it is treated as zero). Expect no clash. (Gatekeeper: a zero is never larger in size, so this pins the result, not the skip; `test_a_negative_figure_on_one_side_only_is_not_compared` guards the skip. Docstring says so.)
- `test_the_quality_report_shows_a_small_negative_excess_in_full`: Q3 −250,000,004 and nine months −250,000,000; the report line prints "-250,000,004 USD for 2011-07-01", "larger in size than -250,000,000 USD for" and "both negative as filed".
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

No real-data step: no code or figure changes, the reading rules' fingerprint does not move (tests are outside its import closure), and no run reads the check.

## Alternatives considered

- **Fold the zero case into the existing one-side test.** It already holds three pairs; a named test says what the rule is for a zero, which the gatekeeper asked about.

## Product impact

None. Tests only; the check prints in the fundamentals quality report, which the app does not read.

## Files to change

`tests/fundamentals/test_nested_periods.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.
