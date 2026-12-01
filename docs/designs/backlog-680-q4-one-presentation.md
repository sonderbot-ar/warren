# Backlog #680 item 1: a derived fourth quarter from one presentation

Issue: https://github.com/sonderbot-ar/warren/issues/680 (item 1, the front-end's first ask among the #679 follow-ups) · Branch `backlog-680-q4-one-presentation` · Version v0.10.78 when merged.

Status: In progress (dec.01.2026).

## Problem

v0.10.76 (#472) gives revenue by segment, product and region, and derives a missing fourth quarter as FY − Q1 − Q2 − Q3 per member (`domains/fundamentals/revenue_parts.py`, rule 5). It derives only when no filing, up to the as-of date, ever changed any of the four splits (`_unchanged`). Companies recast their segments often (ASC 280-10-50-34: after a reorganisation the comparatives are restated), so most fourth quarters are refused with `q4_recast`.

The front-end's card B shows the last four reported quarters. As of 2026-10-30 the fourth quarter has no split on any axis for five of the eight companies (`docs/designs/f2-revenue-parts.md` on branch `f2-revenue-parts`, "What the real data gives"): Microsoft FY2026Q4, Coca-Cola FY2025Q4 and Caterpillar FY2025Q4 for `q4_recast`, Walmart and P&G FY2026Q4 for `q4_missing_quarter` and `q4_recast`. The box shows an empty, labelled bar.

A recast does not make the fourth quarter unknowable. Two cases:

1. **The four splits as first presented.** When the 10-K came out, its year and the three 10-Qs before it were on one basis. FY − Q1 − Q2 − Q3 from those four filings is a valid fourth quarter on that basis, as of that date. A later recast of Q1 does not change what the original four said.
2. **The four splits as re-presented.** After a reorganisation, each period is restated the next time a filing shows it: Q1 in the next year's first 10-Q, Q2 in the second, and the year in the next 10-K. Once all four have been restated, FY − Q1 − Q2 − Q3 on the new basis is valid too, and matches the quarters the box shows beside it.

The rule today accepts neither once any filing changed any part.

## Plan

**Step 0. This doc.**

**Step 1. One presentation** (`domains/fundamentals/revenue_parts.py`, `tests/fundamentals/test_revenue_parts.py`).

Words used here. For one axis and one part (FY, Q1, Q2 or Q3), each filing that reports a member of that part on the axis gives a *view* (rule 2 and 3: its tag, members and total). A part *changes* at a filing when that filing's view differs from the part's previous filing's view in members, or in any value by more than rounding (the comparison `_unchanged` already makes, done between consecutive filings).

A *presentation* is a cut-off date: the four parts as the newest filing on or before that date gives each. It is *one presentation* when no part is behind a recast, found this way:

- Walk the parts' changes in filing-date order. A change on a part is a *recast*, dated by its filing, unless it is that part's first filing on or after an earlier recast's date: then it is the same recast reaching that part (the year's restated figure only comes with the next 10-K, months after the quarters'). This is the ASC 280 pattern: one reorganisation, restated in each period the next time it is shown.
- The cut-off is one presentation when every part's newest filing as of the cut-off is on or after the latest recast's date (when there is no recast, always).

The derivation tries every cut-off from the newest filing date on the axis, as of `as_of`, back to the first date all four parts exist, and takes the newest one presentation whose four views also pass today's tag and member checks (`q4_tags_differ`, `q4_members_differ`). When none does, the axis is refused as today, with the code the newest cut-off failed on (`q4_recast`, `q4_tags_differ` or `q4_members_differ`; `q4_missing_quarter` unchanged).

What changes on a derived view:

- Each source keeps the newest view as of the cut-off (`filing`) and, as `first_filing`, the oldest filing whose view equals it since the part's last change (the filing that first reported those figures in that presentation). With no change ever, both are as in v0.10.77.
- New `presentation` on the axis dict: `null` unless derived; else `{as_of, changed_later}`. `as_of` is the cut-off date. `changed_later` lists the parts a filing after the cut-off (and on or before the request's `as_of`) changed, each `{fiscal_period, period, filing}` with the first such filing (`_filing_dict` shape); empty when the derived quarter is on the newest presentation.
- A new axis note `q4_earlier_presentation` with params `{as_of, periods}` when `changed_later` is not empty: the fourth quarter is on the basis before a later recast, so it may not match the quarters shown beside it.
- The module docstring's rule 5 is rewritten to say this.

Tests: the unchanged case gives the same views, filings and first filings as v0.10.77 and `presentation.as_of` the newest filing date with nothing changed later; a recast of Q1 alone (in next year's first 10-Q) gives the first presentation, with `changed_later` naming Q1 and its filing, and the note; a recast reaching all four parts (Q1, Q2, Q3 in next year's 10-Qs, then the year in the next 10-K) gives the newest presentation, its four filings, and `first_filing` equal to the recast filings; a second recast before the first has reached every part does not mix bases (it falls back to the first presentation); a recast that reached Q1 and Q2 but not yet Q3 falls back to the first presentation; members that differ on the newest presentation but match on the first fall back to the first; point in time: the same rows as of a date before the year's restatement give the first presentation, and after it the newest; the read and the series carry `presentation` and the note; the existing tests stay as they are.

Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. Check on the stored filings** (scratch script, not committed). On the restored snapshot, for the eight companies as of 2020-06-30, 2023-06-30 and 2026-10-30 (the dates the #682 check used), and as of 2026-11-30: how many fourth-quarter axes are derived before and after, on which presentation, and how many still refused and why; every derived member equals FY − Q1 − Q2 − Q3 from its own `derived_from` to the dollar; every filing on or before its as-of date; each derived total within rounding of Warren's own Q4 revenue or noted (`total_not_warren_revenue`). The five empty bars named above: which now fill.

## Alternatives considered

- **One filing that gives all four** (the issue's first idea). A 10-K's segment note gives the year and the prior years, not the quarters; a 10-Q gives the quarter and the year to date. Checked on the snapshot in Step 2: whether any 10-K row on these axes is a quarter. The cut-off rule already uses such a filing if one exists, since it is just a newer view of a quarter.
- **Year less the nine months from the Q3 10-Q.** Two filings instead of four, and the Q3 10-Q's nine-month column is on one basis by construction. But the nine-month figure must be on the year's basis too, which needs the same recast check, and a period of three quarters is not one Warren labels today (`warren_periods` reads quarters and years). Kept for #685's cross-check.
- **Always the first presentation.** Simpler, never mixes bases inside the four parts, but after a reorganisation the fourth-quarter bar would stay on the old basis for good while the three quarters beside it show the new one. The newest presentation, when it exists, keeps the bars comparable.
- **Accept any change within a tolerance.** Hides real reorganisations; a member moved between segments can change values by far more than rounding.

## Product impact

Serves brief Q5 (card B's revenue-parts box, its four base quarters). Fills fourth-quarter bars that are empty today when the filings allow (counts in Step 2). Adds `presentation` on each axis of `revenue_parts` and `revenue_parts_series` and one note code, `q4_earlier_presentation` (params `as_of`, `periods`), for which the app needs a Spanish text; renames and removes nothing. A derived quarter's `first_filing` now means "first reported in this presentation"; with no recast, unchanged. When the note fires, the app can say the fourth quarter is on the basis before the reorganisation and name the later filings.

## Files to change

`domains/fundamentals/revenue_parts.py`, `tests/fundamentals/test_revenue_parts.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.
