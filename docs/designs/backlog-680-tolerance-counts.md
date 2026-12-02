# Backlog #680 items 2, 4 and 5: the rounding allowed beside "adds up", counts of rows not read, a fixed clock in a test

Issue: https://github.com/sonderbot-ar/warren/issues/680 (items 2, 4 and 5 of the #679 follow-ups; item 1 merged as v0.10.78) · Branch `backlog-680-tolerance-counts` · Version v0.10.79 when merged.

Status: In progress (dec.02.2026): design review.

## Problem

v0.10.76 (#472) splits revenue by segment, product and region (`domains/fundamentals/revenue_parts.py`). Three gaps were left from its review:

1. **"Adds up" hides how loose it was (item 2, gatekeeper).** A split adds up when its members' sum is within half a rounding unit per member, plus one for the total, of the axis total (`find_split`). The rounding unit is the axis's coarsest stated `dcml`. When one member is filed rounded to hundreds of millions, the allowance grows with it: P&G's FY2025 regions, 42,700M + 41,600M = 84,300M against 84,284M, pass at `dcml` −8 with an allowance of 150M. `adds_up: true` alone says nothing of that.
2. **Rows Warren never reads are not counted (item 4, explainer and gatekeeper).** The #472 design doc (rule 4) promised a count. Two kinds are silent today:
   - a row whose period end and length match no fiscal period Warren reads revenue for, as of the date (no label, so no period shows it);
   - a row whose dimension hash has no row in the SEC file's `dim` table, so its axes are unknown; `load_file` drops it before it is stored.
3. **A test reads the real clock (item 5, gatekeeper).** `test_the_default_date_is_the_last_day_ended_in_new_york` calls `revenue_parts` without `now`, so it depends on the day CI runs.

Items 3 (chance subtotals, needs the filing's presentation file), 6 (segment × region pairs) and 7 (app notes) stay on #680.

## Plan

**Step 0. This doc.**

**Step 1. The allowance beside "adds up"** (`revenue_parts.py`, tests).

Each axis in the output gains two fields, next to `adds_up`:

- `tolerance`: the most the split's sum may differ from the axis total and still add up, in the result's currency: half the axis's rounding unit (`decimals`) for each member in the split, plus one for the total. `null` when the axis does not add up (no split, no total, or over 20 members).
- `split_difference`: the split's sum less the axis total, signed, in the currency; `null` when `tolerance` is. Always within ± `tolerance`.

`find_split` is unchanged; a new helper gives the allowance for a split of a given size, and `find_split` uses it, so the two cannot drift apart. No number Warren computes changes.

Tests: Apple FY2019 products (5 members at −6: allowance 3M, difference 0); the P&G FY2025 case (2 regions at −8: allowance 150M, difference +16M); an axis that does not add up (both `null`); a derived fourth quarter (allowance at the subtraction's own rounding, as `decimals` already says); a Hypothesis property that `|split_difference| <= tolerance` whenever both are set.

Exit: every axis on the eight companies' last five years has both fields, and the difference never exceeds the allowance.

**Step 2. Rows with unknown axes, kept as counts** (migration `0025_revenue_part_skips.sql`, `load_file`, tests).

New table `revenue_part_skips` (`source_file`, `cik`, `accession_no`, `filed_at`, `period_end`, `quarters`, `reason`, `rows`; key `source_file`, `accession_no`, `period_end`, `quarters`, `reason`). `load_file` writes one row per filing, period and reason for the `num` rows it drops because their hash has no `dim` row (`reason` `unknown_dimensions`); it counts after the same deduplication as stored rows (lowest `iprx`), and an accession already loaded from another file is skipped whole, as today. Loading a file again replaces its counts, so a reload is safe and gives the same counts. Only counts are kept, not the rows: their axes are unknown, so nothing could show them.

Existing data: re-running `python -m domains.fundamentals revenue-parts fetch` reads the cached filtered files (their `num` rows still hold the dropped rows) and fills the table; no new download. The migration is additive.

Tests: a file with a hash missing from `dim` stores nothing for it and counts it once per filing and period; a second load gives the same count; an accession loaded from another file adds no count; the migration test pins the table.

**Step 3. The counts in the output** (`revenue_parts.py`, `__main__.py`, tests).

- Each period in the output (`revenue_parts` and each of `revenue_parts_series(...).periods`) gains `not_read`: `{unknown_dimension_rows}`, the rows filed on or before `as_of` for that period (same length, period end within 7 days, as the shown rows are matched) whose axes are unknown. It sits beside `left_out`, which lists the axes Warren knows and does not show.
- `revenue_parts` and `revenue_parts_series` gain a top-level `unlabelled`: `{rows, periods: [{period_end, quarters, rows}]}`, the company's stored rows filed on or before `as_of` whose period matches no fiscal period Warren reads revenue for on that date, newest period first. Company-wide, because such a row belongs to no period the call returns. A period ignored on purpose (a quarter of a year outside the series window) is not counted: it has a label.
- The command prints the allowance (`adds up within 150M, off by +16M`), the unknown-axis count when above zero and the unlabelled count.

Tests: a stored row two weeks from any period end is counted under `unlabelled`, one 5 days away is read; a row filed after `as_of` is counted in neither; `not_read` counts only the period's own skips.

Exit: the counts on the eight companies are reported in Results.

**Step 4. The fixed clock** (tests only). The default-date test passes `now` at a fixed instant (2026-11-30 03:00 UTC, still 2026-11-29 in New York) and checks `as_of` is 2026-11-28, the last day ended there; the series call agrees. A second test checks the default `now` is timezone-aware (the bug v0.10.76 fixed) without asserting any date.

**Step 5. Results on the eight companies, review notes, docs.** Run the series on each company as of 2026-11-30, report the largest allowances, the counts, and update `docs/team-sync.md` and `docs/versions.md` on merge.

## Alternatives considered

- **Tighten the allowance instead of showing it** (one half-unit per member at that member's own rounding, not the axis's coarsest). Closer to what each figure states, but it changes which splits add up today, which is a separate decision with its own results; showing the allowance first lets the app and the next review see how often it matters. Left on #680.
- **Store the dropped rows with `segments` marked unknown.** It would let a later rule use them, but every read would have to filter them out, and nothing can use a row whose axes are unknown. Counts are enough.
- **Count unlabelled rows per period.** They belong to no period by definition; a company-wide count with their period ends is the honest place.

## Files to change

`domains/fundamentals/revenue_parts.py`, `domains/fundamentals/__main__.py`, `shared_kernel/migrations/0025_revenue_part_skips.sql`, `tests/fundamentals/test_revenue_parts.py`, `tests/shared_kernel/test_migration_0025.py`, this doc, `docs/versions.md`, `docs/team-sync.md`.

## Product impact

Serves brief Q1 and Q2 (what a company sells and where, from its filings) on card B of the revenue parts screen (`docs/designs/f2-revenue-parts.md`, branch `f2-revenue-parts`). Adds, renames or removes nothing the app reads today; it adds:

- per axis `tolerance` and `split_difference` (money, in `currency`, or `null`): lets the app say "adds up within rounding of 150M" when the allowance is large against the members, instead of a bare check mark;
- per period `not_read.unknown_dimension_rows` (int ≥ 0);
- top-level `unlabelled` (`rows`, `periods[]`).

No new codes, so no new sentences are required; the app may show the counts in its "what this leaves out" line.
