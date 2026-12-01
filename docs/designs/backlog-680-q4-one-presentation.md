# Backlog #680 item 1: a derived fourth quarter from one presentation

Issue: https://github.com/sonderbot-ar/warren/issues/680 (item 1, the front-end's first ask among the #679 follow-ups) · Branch `backlog-680-q4-one-presentation` · Version v0.10.78 when merged.

Status: Done (dec.01.2026). Merged as v0.10.78 (PR #687, merge `d4aaaed`); gatekeeper NO-GO on the two-recast limit, fixed, then GO; CI green.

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

Words used here. For one axis and one part (FY, Q1, Q2 or Q3), each filing on or before the request's `as_of` that reports a member of that period on the axis gives a *view* (rules 2 and 3: its tag, members and total). That includes a later filing's comparative column: next year's Q1 10-Q repeats this year's Q1, and the next 10-K repeats this year's FY. Periods are matched as today (`_in_period`: same length, period end within 7 days).

A part *changes* at a filing when that filing's view differs from the view that opened the part's current split (its first filing, or its last change): in members, or in any value by more than the larger of the two filings' half rounding units. Comparing against that anchor, not the previous filing, keeps differences each within rounding from adding up unnoticed (professor). A tag switch with the same members and values is not a change. A change is a *relabel* when every member in both views keeps its value (members renamed, added or dropped: Coca-Cola dropping its Corporate and Eliminations lines in 2026, Caterpillar renaming Machinery, Energy and Transportation to Machinery, Power and Energy); otherwise it is a *move*.

*Renames.* In a relabel, a member dropped and one added with the same value within rounding, the only such pair for both, is a rename; renames chain to the newest name. Each view used is read under the newest names, and a renamed member is noted on that source as `member_renamed` (`{member, filed_as}`), so the year and three quarters filed under two names can be subtracted. This answers the front-end's question on #680 for renames the filings themselves show; a rename no filing repeats a period under stays with the app's word list.

A *presentation* is a cut-off date, one of the filing dates on the axis: the four parts as the newest filing on or before that date gives each. It is *one presentation* when no part is behind a recast, found this way, using only filings on or before the cut-off:

- Walk the parts' moves in filing-date order (moves on the same date are one). A move is a *recast*, dated by its filing, unless the part's previous filing came before the latest recast so far: then it is that recast reaching that part (its first filing since; the year's restated figure only comes with the next 10-K, months after the quarters'). This is the ASC 280-10-50-34 pattern: one reorganisation, restated in each period the next time it is shown. A part that had a filing after the latest recast and moves later is a new recast. Relabels are not recasts.
- The cut-off is one presentation when every part's newest filing on or before it is on or after the latest recast on or before it (with no recast, always).
- A company that does not restate (impracticable, ASC 280-10-50-35) never re-presents the part, so the rule falls back to the first presentation.
- **The rule's limit** (gatekeeper). Any part's first filing after a recast, 10-Q or 10-K, is assumed to be on that recast's basis. A second reorganisation first shown in such a filing (Q1 restated in January, then a new split first shown in April's restated Q2, carried into Q3 and the year) cannot be told from the first reaching that part by dates alone, so the quarter is derived with Q1 on the first basis and no note unless a member falls below zero. A test pins this case so a fix changes it on purpose; the stronger guard is #685's cross-check of Q1 + Q2 + Q3 against the Q3 10-Q's nine-month column. On the eight companies, no derived quarter shows the below-zero sign but Caterpillar FY2024Q4's All Other.

The derivation tries the cut-offs from the newest filing date on the axis, as of `as_of`, back to the first date all four parts exist, and takes the newest one presentation whose four views also pass today's tag and member checks (`q4_tags_differ`, `q4_members_differ`; members compared under their newest names). When none does, the axis is refused with the code the newest cut-off failed on, checked in this order: not one presentation (`q4_recast`), tags, members; `q4_missing_quarter` unchanged. So after this change `q4_recast` means narrower: a recast is partway through (it has not reached every part) or a second recast came before the first one finished, and no earlier presentation passes either (product lead).

What changes on a derived view:

- Each source keeps the newest view as of the cut-off (`filing`) and, as `first_filing`, the filing that opened that split (its first filing, or its last change or relabel on or before the cut-off): "first reported in this presentation". With no change ever, both are as in v0.10.77. The #682 parts (`derived_from` on the axis and on each member) are these cut-off views.
- New `presentation` on the axis dict: `null` unless derived; else `{as_of, changed_later, members_match_newest}`. `as_of` is the cut-off date. `changed_later` lists the parts a filing after the cut-off (and on or before the request's `as_of`) moved, each `{fiscal_period, period, filing}` with the first such filing (`_filing_dict` shape); empty when the derived quarter is on the newest presentation. `members_match_newest` says whether the derived quarter's members are those of the newest filing on the axis (any period), so the app knows whether the bars beside it use the same split (product lead).
- A new axis note `q4_earlier_presentation` with params `{axis, as_of, periods: [{fiscal_period, period, filed_at}]}` when `changed_later` is not empty: the fourth quarter is on the basis before a later recast.
- A new axis note `q4_member_below_zero` with params `{axis, members}` when a derived member is below zero by more than rounding while its four filed values are all at or above zero. A second reorganisation first shown in the same 10-K that restates the year, the same members with moved values, looks to the walk like the first one reaching the year; this is its usual sign. It is said, not hidden (professor).
- `total_not_warren_revenue` on a derived axis allows four half-units, since the derived total adds four rounded figures (P&G FY2026Q4: 21,203M against 21,204M).
- The module docstring's rule 5 is rewritten to say this.

Tests: the unchanged case gives the same views, filings and first filings as v0.10.77 and `presentation.as_of` the newest filing date with nothing changed later; a recast of Q1 alone (in next year's first 10-Q) gives the first presentation, with `changed_later` naming Q1 and its filing, and the note; a recast reaching all four parts (Q1, Q2, Q3 in next year's 10-Qs, then the year in the next 10-K) gives the newest presentation, its four filings, and `first_filing` equal to the recast filings; a second recast before the first has reached every part does not mix bases (it falls back to the first presentation); a recast that reached Q1 and Q2 but not yet Q3 falls back to the first presentation; members that differ on the newest presentation but match on the first fall back to the first; point in time: the same rows as of a date before the year's restatement give the first presentation, and after it the newest; the read and the series carry `presentation` and the note; a member below zero from four positive values is noted; small differences each within rounding add up to a change; a renamed member with its values kept is a relabel, read under its new name and noted; a derived total within four half-units is Warren's revenue. One existing assertion changes with the rule: a Q1 restated in next year's 10-Q no longer refuses the quarter (`test_q4_unchanged_comparative_is_fine_but_a_recast_is_refused` becomes the new rule's tests); a mid-year recast before the 10-K is still refused (`test_q4_recast_before_the_year_is_filed_is_refused`).

Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. Check on the stored filings** (scratch script, not committed). On the restored snapshot, for the eight companies as of 2020-06-30, 2023-06-30 and 2026-10-30 (the dates the #682 check used), and as of 2026-11-30: how many fourth-quarter axes are derived before and after, on which presentation, and how many still refused and why; every derived member equals FY − Q1 − Q2 − Q3 from its own `derived_from` to the dollar; every filing on or before its as-of date; each derived total within rounding of Warren's own Q4 revenue or noted (`total_not_warren_revenue`). The five empty bars named above: which now fill. Gate for merge: every derived member equals its parts to the dollar and no filing is after its as-of date.

## Results (Step 2, dec.01.2026)

On the snapshot of dec.01.2026 (`warren-20261201T104217Z`), the eight companies' last three fiscal years as of each date, fourth-quarter axes:

| As of | Derived before | Derived after | `q4_recast` before → after | Still refused after |
|---|---|---|---|---|
| 2020-06-30 | 11 | 16 | 12 → 3 | 6 missing quarter, 6 members differ, 3 tags differ |
| 2023-06-30 | 17 | 22 | 6 → 0 | 8 missing quarter, 8 members differ |
| 2026-10-30 | 14 | 25 | 16 → 3 | 6 missing quarter, 4 members differ |
| 2026-11-30 | 14 | 25 | 16 → 3 | same |

- **Gate met.** 88 derived axes and 375 members over the four dates: every member equals FY − Q1 − Q2 − Q3 from its own parts to the dollar, every filing on or before its as-of date, and each `first_filing` on or before its `filing`.
- **The five empty bars (as of 2026-10-30).** Four fill: Microsoft FY2026Q4 by segment (the first presentation, as of the FY2026 10-K; Q1 was restated in October, so the note names it and `members_match_newest` is false), Coca-Cola FY2025Q4 on all three axes (by segment and region on the newest presentation, as of 2026-10-28, through the relabel; by product as of the 10-K, with the note), Caterpillar FY2025Q4 by product (through the rename) and P&G FY2026Q4 by segment (the first presentation, with the note). Microsoft by product stays empty (its October 2026 product lines are a real recast, and the year was filed with the old ones: members differ), and so does Walmart (a real recast that has not reached Q3 yet; its regions have no quarters).
- **Notes.** 12 derived axes on an earlier presentation; 9 whose members are not the newest split's. Renames found in the filings: Caterpillar's Machinery, Energy and Transportation to Machinery, Power and Energy, and its segment subtotal tag; Microsoft's Gaming to XBOX and Search and News Advertising to Search Advertising; Coca-Cola's International to NonUs. `q4_member_below_zero` fires twice, on one axis: Caterpillar FY2024Q4's All Other segment at −191M on the first presentation (its four filed values are positive; Caterpillar restated the year and Q3 later). It may be a real fourth-quarter adjustment or a second recast the walk cannot see; it is shown with the note.
- **Totals.** With four half-units for a derived total, three derived axes still differ from Warren's revenue (Coca-Cola FY2019Q4 and Exxon FY2018Q4 and FY2021Q4, by region), each a gap larger than rounding; P&G's 1M rounding no longer fires.
- **One filing with all four.** No 10-K row on these axes is a quarter for the eight companies, so the issue's first idea has nothing to read; the cut-off rule would use one if it appeared.
- **Recasts filed on 8-K** (professor). Warren reads 10-K and 10-Q notes only (`fsn_client`), so a recast first published on an 8-K (Microsoft's August 2024 resegmentation) reaches Warren with the next 10-Q. That is late, never early: no look-ahead.

## Review notes

Design review dec.01.2026, no blockers; all three GO with changes, taken before the build.

- **Explainer**, 13 points. Taken: "latest recast" is on or before the cut-off; the reach rule's wording (the part's previous filing before the latest recast); the change comparison described as the code does it; which filings count (comparatives, `_in_period`); cut-offs are filing dates and same-date moves are one; the failure code's order; `first_filing` and `changed_later` defined; the note's params shaped; the two `q4_missing_quarter` bars are said not to fill by this rule; the one existing assertion that changes is named; Step 2's gate.
- **Professor**. Taken: compare against the anchor of the current split, not the previous filing; ASC 280-10-50-35 in rule 5; the below-zero note as a guard against a second reorganisation shown first in the restating 10-K (a test with the same members and moved values); 8-K recasts reported in Results. Not claimed: vendor precedent for quarterly segment figures (Compustat's segment file is annual, from the 10-K); the lesson says so. Left for #685: the nine-month cross-check, which would catch that case for certain.
- **Gatekeeper** (PR #687), NO-GO, then fixed: a second reorganisation first shown in a 10-Q mixes bases with no note; the limit is now stated in the rule, rule 5's docstring and Product impact, and pinned by `test_q4_limit_a_second_recast_in_a_parts_first_filing_since_the_first_is_not_seen`. Also taken: `changed_later` counted relabels (now moves only, with a test; 14 earlier-presentation notes became 12), and a member of zero is no evidence of a rename (test). Coca-Cola FY2025Q4 by segment is derived but does not add up (gap −156M, the Eliminations line it dropped): shown, and named in the team-sync entry.
- **Product lead**. Taken: `members_match_newest`; the note's params with `axis` and `periods` as objects; the narrower meaning of `q4_recast` stated here and in the team-sync entry; `derived_from` uses the cut-off views (confirmed by a test). On a lesson entry for the new codes: the engine keeps no lessons for the `q4_*` codes today (they live in the app's copy, as for `q4_recast`); the team-sync entry gives each new code its meaning and reference (ASC 280-10-50-34) for the app's catalogue.

## Alternatives considered

- **One filing that gives all four** (the issue's first idea). A 10-K's segment note gives the year and the prior years, not the quarters; a 10-Q gives the quarter and the year to date. Checked on the snapshot in Step 2: whether any 10-K row on these axes is a quarter. The cut-off rule already uses such a filing if one exists, since it is just a newer view of a quarter.
- **Year less the nine months from the Q3 10-Q.** Two filings instead of four, and the Q3 10-Q's nine-month column is on one basis by construction. But the nine-month figure must be on the year's basis too, which needs the same recast check, and a period of three quarters is not one Warren labels today (`warren_periods` reads quarters and years). Kept for #685's cross-check.
- **Always the first presentation.** Simpler, never mixes bases inside the four parts, but after a reorganisation the fourth-quarter bar would stay on the old basis for good while the three quarters beside it show the new one. The newest presentation, when it exists, keeps the bars comparable.
- **Accept any change within a tolerance.** Hides real reorganisations; a member moved between segments can change values by far more than rounding.

## Product impact

Serves brief Q5 (card B's revenue-parts box, its four base quarters). Fills fourth-quarter bars that are empty today when the filings allow (as of 2026-10-30, 14 derived axes become 25; four of the five empty bars fill). Adds `presentation` (`as_of`, `changed_later`, `members_match_newest`) on each axis of `revenue_parts` and `revenue_parts_series`, two axis note codes, `q4_earlier_presentation` (`axis`, `as_of`, `periods`) and `q4_member_below_zero` (`axis`, `members`), and one source note code, `member_renamed` (`member`, `filed_as`), each needing a Spanish text; renames and removes nothing. `q4_recast` keeps its name with a narrower meaning: a recast partway through, or a second one before the first finished, with no earlier presentation passing. Members may now carry their newest name in a quarter filed under an older one. Limit the app should know: a second reorganisation first shown in a part's first filing since the first one is taken as one, so a derived quarter can mix two bases without a note (see the rule's limit). A derived quarter's `first_filing` now means "first reported in this presentation"; with no recast, unchanged. When the note fires, the app can say the fourth quarter is on the basis before the reorganisation and name the later filings.

## Files to change

`domains/fundamentals/revenue_parts.py`, `tests/fundamentals/test_revenue_parts.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.
