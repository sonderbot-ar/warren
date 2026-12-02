# Backlog #680 item 3: a subtotal only when it holds in other periods too

Issue: https://github.com/sonderbot-ar/warren/issues/680 (item 3 of the #679 follow-ups; items 1, 2, 4 and 5 merged as v0.10.78 and v0.10.79) · Branch `backlog-680-chance-subtotals` · Version v0.10.80 when merged.

Status: Done (dec.02.2026). Merged as v0.10.80 (PR #692, merge `85b9c13`); gatekeeper GO; CI green (3,274 passed).

## Problem

v0.10.76 (#472) splits revenue by segment, product and region (`domains/fundamentals/revenue_parts.py`). On an axis, a member whose value equals the sum of two or more other members (within the rounding allowance, `subtotal_of`) is marked a subtotal: `subtotal_of` lists the parts, and when the axis has no split that adds up, the gap leaves the member out so it is not counted twice. Apple's `Product` line (iPhone + Mac + iPad + Wearables) is the case this was built for.

The test is one period's arithmetic, so any member that happens to equal a sum of others is marked, and the gap changes. The gatekeeper on PR #679 flagged it; the front-end's analyst found two on real data (#680 comment, dec.01.2026, as of 2026-10-30):

- **Microsoft FY2023 Q1, product axis.** `Product` (15,741M) is marked the sum of Dynamics, EnterpriseAndPartnerServices, Gaming, LinkedInCorporation and Windows (15,740M). Product and Service is a separate presentation; the match is a coincidence within the 3M allowance for five members.
- **Coca-Cola FY2025 Q1, segment axis.** `NorthAmericaSegment` (4,361M) is marked the sum of three other segments, which also changes that period's gap.

The app shows `subtotal_of` as fact and hides any split whose gap is over a tenth of the total, so a chance match changes what a student sees.

## What the filing's presentation can and cannot say

The issue suggests confirming a subtotal from the filing's presentation (`pre.tsv` in the SEC's notes data sets). We read the October 2026 notes file (`2026_10_notes.zip`, downloaded for this check and deleted; not ingested):

- `pre.tsv` lists, per filing and report (one table of the filing), each element with its line number and label, members included. It has no parent or depth for a member (`inpth` only marks a parenthetical), so it cannot say that one member contains others. The calculation file (`cal.tsv`) relates line items, not members.
- Microsoft's 10-Q filed 2026-10-28 (0001193125-26-436133) puts `ProductMember` and `ServiceOtherMember` in the income statement (report 2) and the product lines (Azure, XBOX, …) in their own note (report 84). Apple's 10-Ks do the same: `Products` and `Services` in the income statement, iPhone, Mac, iPad, Wearables and Services in the revenue note. So "in another table" is true of Apple's real subtotal and of Microsoft's coincidence alike.
- Coca-Cola's 10-Q filed 2026-10-28 (0001628280-26-067844) puts all five segments in one table (report 69), so "in the same table" is true of its coincidence.

So the presentation can neither confirm nor refute a subtotal on these filings. What separates Apple from the two coincidences is that Apple's sum is an identity: it holds in every period the company files. A coincidence holds in one.

## Plan

**Step 0. This doc.**

**Step 1. The check across periods** (`revenue_parts.py`, tests).

A member that a period's arithmetic marks as the sum of some parts (a *candidate*, found exactly as today) is a subtotal only when the same sum holds in other periods the company filed, as known on `as_of`:

1. **Periods compared.** Every filed period on the same axis (each distinct period end and length, quarters and years, filed on or before `as_of`), read as today's rule 2 reads a period: the newest filing that reports it, its tag with the most members. The period being read is not compared with itself, and a derived fourth quarter is never used as evidence (it is FY − Q1 − Q2 − Q3, so the sum would hold by construction when it holds in its parts).
2. **Held or failed.** A compared period counts when it reports the candidate and every one of its parts. It *holds* when the candidate is within that period's allowance of the parts' sum (`split_tolerance(len(parts), decimals)`, the same rule as `find_split`, at that period's coarsest stated precision); else it *fails*. A period missing the candidate or any part is not counted.
3. **Confirmed** when at least one other period holds and none fails. Otherwise the candidate is not a subtotal: `subtotal_of` is empty, it counts in the gap like any member, and the axis gets the note `subtotal_not_confirmed` with `{member, parts, periods_held, periods_failed, first_failed}` (`first_failed`: the newest failing period's `period_end`, `quarters` and filing accession, or `null`).

Why none may fail: a real subtotal is an accounting identity of the filer's own presentation, so one failure means the parts are not its parts (or the presentation changed, which is a recast the app must not paper over either). Why one other period is enough: a coincidence within a few million dollars on a sum of several members repeating in another period is very unlikely (the Results report how often candidates repeat). A member reported in one period only is never confirmed; the note says so with `periods_held` 0 and `periods_failed` 0.

Details (explainer's questions):

- **The candidate and its parts** are found as today (`subtotal_of`): when the axis adds up, a member outside the split is tried against the split's members; otherwise each member against all the others; the largest set that adds up wins. Compared periods test *those* part names; the search is not run again there, and other members a compared period reports do not matter.
- **The compared period's split** is its newest filing's tag with the most members (rules 2 and 3), whatever the candidate's tag; its allowance uses that view's coarsest stated precision over its members and total, half a dollar for exact figures, as `split_tolerance` does everywhere.
- **A derived fourth quarter can be a candidate.** Its match is checked against the filed periods like any other (front-end lead 5); it is only never evidence for another period.
- **Recasts are not split out.** Every filed period counts, before or after a reorganisation; a real subtotal that a reorganisation changed fails in the periods before it and is not confirmed, and `first_failed` shows where (professor 1, analyst 2). Nothing on the eight companies hits this today (Results); restricting the comparison to one presentation is backlog.
- **`first_failed`** is the newest failing period, with the accession of the filing read for it (that period's newest filing as of the date).
- **The invariant** (front-end lead 4): `subtotal_of` is non-empty exactly when `subtotal_check.confirmed` is true; every subtotal test asserts it.
- **Evidence counts distinct period ends and lengths.** The stored rows hold quarters and years only (the download keeps no six- or nine-month columns), but a year is the sum of its quarters, so a year holding after its four quarters hold is not independent evidence (professor 5): read `periods_held` as "times checked", not as independent trials.

Each member gains `subtotal_check`: `null` when it is not a candidate; else `{confirmed, periods_held, periods_failed}`, so the app can show why a line is left out of the gap or not. `subtotal_of` keeps its name and meaning, now confirmed parts only.

Tests: Apple's Product holding in two years (and the invariant in every subtotal test) is confirmed and left out of the gap; a candidate that holds in its own period and fails in another is not a subtotal, counts in the gap, and the note names the failing period; a candidate with no other period is not confirmed; a period missing one part is not counted; a later filing filed after `as_of` is not evidence (point in time); a derived Q4 is not evidence; a part renamed in the other period leaves no evidence and says so (analyst 1); a period holds at exactly its allowance and fails one dollar past it. The existing single-period test (`test_without_a_split_a_subtotal_is_not_counted_twice...`) changes on purpose: with one period, Goods is now counted in the gap; a second year added to it keeps its old assertion.

Exit: on the eight companies (the Phase 1 universe, `domains/fundamentals/universe.csv`), last five fiscal years as of 2026-11-30, Microsoft's FY2023 Q1 `Product` and Coca-Cola's FY2025 Q1 `NorthAmericaSegment` are not subtotals, and every candidate is listed in Results as confirmed or not, with Apple's Product confirmed.

**Step 2. Results on the eight companies, review notes, docs.** Every candidate in the last five years as of 2026-11-30, confirmed or not, and how the gaps change; `docs/team-sync.md` and `docs/versions.md` on merge.

## Alternatives considered

- **The filing's presentation (`pre.tsv`)**, as the issue proposed. It holds no member hierarchy, and on the real filings above it gives the wrong answer both ways (above).
- **The member's name** (a `Product` or `Total` member is a subtotal). Microsoft's coincidence *is* named `Product`. Names are a filer's choice.
- **The XBRL definition linkbase of each filing**, where Dimensions 1.0 domain-member arcs can nest members under a parent member. Not checked here: it needs a download per filing (the notes data sets do not carry it), and whether these eight filers nest their members is unverified. Backlog, if the arithmetic check ever proves too weak. XBRL US's data quality rules DQC_0070 and DQC_0117 check that members add to the reported total, the same tie-out in the other direction (professor 2).
- **Never leave a member out of the gap.** Simpler, but Apple's Product would double-count every quarter it has no split.
- **A majority of periods instead of none failing.** It would let a candidate survive a failed period; a real identity never fails, so a failure is information the app should get, not out-vote.

## Results (Step 2)

All eight companies, the last five fiscal years, as of 2026-11-30 (`revenue_parts_series`; script run against the restored snapshot of dec.01.2026). Before this change 53 member-periods were marked subtotals; now 46 are confirmed and 7 are not.

| Company | Member (axis) | Periods | Before | Now | Gap change |
|---|---|---|---|---|---|
| Apple | Product (product) | 23 quarters and years | subtotal | confirmed; held in 35–36 other periods, failed in none | none (the axis adds up) |
| J&J | NonUs (region) | 23 | subtotal | confirmed; held in 39–40, failed in none | none (adds up) |
| Microsoft | Product and ServiceOther (product) | FY2023 Q1, FY2024 Q4, FY2026 Q2 | subtotal | not confirmed; ServiceOther failed in 11, 3 and 11 periods, Product in 0, 5 and 6 | none (adds up) |
| Coca-Cola | NorthAmericaSegment (segment) | FY2025 Q1 | subtotal | not confirmed; failed in 9 periods | 4,111M before, −250M now, of an 11,129M total |

Walmart, P&G, Caterpillar and Exxon have no candidate.

- **Microsoft's pairs.** Product + ServiceOther is the total, so a chance match on one forces one on the other: each of the three periods has both. FY2023 Q1 `Product` (15,741M, from 10-Q 0001564590-22-035087) matched five lines (15,740M) that exist only in the recast filed 2023-10-24 (0000950170-23-054855); no other period reports those five names, so it has 0 held and 0 failed (analyst, checked against the filing). Because the axis adds up, the gap does not move; only `subtotal_of` empties and the note appears.
- **Coca-Cola FY2025 Q1.** Asia Pacific 1,421M + Bottling 1,463M + Latin America 1,477M = 4,361M, North America's figure, in 0000021344-25-000029; it fails in nine other quarters. With North America counted again the gap is −250M: the newest filing (0001628280-26-028802) tags the segments on two axes and leaves Corporate (26M) and Eliminations (−276M) out, so the members add to 11,379M against 11,129M. `adds_up` stays false, honestly; that is #680 item 6's ground, not a subtotal (analyst 4). The front-end's rule (hide a split whose gap is over a tenth of the total) hid this bar before (37%) and shows it now (2.2%).
- **Why one-period matches happen** (professor 4). Microsoft's product axis has about a dozen members, so each member can be tested against about 2,000 subsets; their sums spread over some 50,000M, and a five-member match is allowed 3M either way. That is about 2,000 × 6M ⁄ 50,000M ≈ 0.24 chance matches per member per period: a coincidence somewhere is expected. The same subset matching again in another period has odds of about 6M ⁄ 50,000M ≈ 1 in 10,000. That is why the second period settles it.
- **Speed.** All eight companies' five-year series take 0.8 s together.

## Review notes

- **Explainer.** Eleven guesses, answered in Step 1's details: the candidate pool and parts (1, 2, 7), the tag and precision (3, 4), a derived Q4 as candidate (5), recasts (6), `first_failed` (8), the universe and date (9, 10), the exit (11: the two named cases, every candidate listed).
- **Analyst.** GO, no blockers. 1 (a rename leaves no evidence) taken as a test and stated; 2 (one failure vetoes) kept on purpose, `first_failed` shows it; 3 (list all seven) and 4 (Coca-Cola's −250M) in Results; 5 (the front-end doc's branch) fixed.
- **Professor.** GO, no blockers. 1 (compare within one presentation) and 3 (try the next subset before rejecting) to backlog, with no case on the eight today; 2 (definition linkbase) reworded without the unverified claim; 4 (the odds) in Results; 5 (overlapping periods) stated; 6 (a student sentence that does not call it a coincidence) for the front-end.
- **Gatekeeper, PR #692.** GO: checks, point in time, the invariant, no test weakened, Results equal to the script. Ideas: one period tagged with two end dates in two filings would be counted twice in `periods_held` (none today; #693).
- **Front-end lead.** No blockers. Invariant stated (4); derived Q4 as candidate stated (5); Coca-Cola's gap before and after in Results (3); the note's sentence is the front-end's (6), and must not say "coincidence", since a real subtotal filed once is also unconfirmed.

## Files to change

`domains/fundamentals/revenue_parts.py`, `tests/fundamentals/test_revenue_parts.py`, this doc, `docs/versions.md`, `docs/team-sync.md`.

## Product impact

Serves brief Q1 and Q2 (what a company sells and where) on card B of the revenue parts box (`docs/designs/f2-revenue-parts.md` on the front-end branch `f2-revenue-parts`).

- **Changes** `subtotal_of`: now confirmed subtotals only, so it is empty for a chance match, and that member now counts in the axis's `gap` (Microsoft FY2023 Q1 products, Coca-Cola FY2025 Q1 segments). An app that hides splits whose gap is over a tenth of the total may hide or show different periods.
- **Adds** per member `subtotal_check` (`null`, or `{confirmed, periods_held, periods_failed}`) and the axis note code `subtotal_not_confirmed` (params `member`, `parts`, `periods_held`, `periods_failed`, `first_failed`); a note code the app does not know needs a sentence, or it is shown with the generic text.
- Renames or removes nothing.
- Not in this item: a code for an axis whose split does not reconcile (Caterpillar's segment gap larger than revenue); that is #680 item 6 (which pairs or aggregation members can stand for a one-axis member). `adds_up` false with the `gap` stays the signal meanwhile.
