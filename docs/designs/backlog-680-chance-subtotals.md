# Backlog #680 item 3: a subtotal only when it holds in other periods too

Issue: https://github.com/sonderbot-ar/warren/issues/680 (item 3 of the #679 follow-ups; items 1, 2, 4 and 5 merged as v0.10.78 and v0.10.79) · Branch `backlog-680-chance-subtotals` · Version v0.10.80 when merged.

Status: In progress (dec.02.2026).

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

Each member gains `subtotal_check`: `null` when it is not a candidate; else `{confirmed, periods_held, periods_failed}`, so the app can show why a line is left out of the gap or not. `subtotal_of` keeps its name and meaning, now confirmed parts only.

Tests: Apple's Product holding in two years is confirmed and left out of the gap; a candidate that holds in its own period and fails in another is not a subtotal, counts in the gap, and the note names the failing period; a candidate with no other period is not confirmed; a period missing one part is not counted; a later filing filed after `as_of` is not evidence (point in time); a derived Q4 is not evidence. The existing single-period test (`test_without_a_split_a_subtotal_is_not_counted_twice...`) changes on purpose: with one period, Goods is now counted in the gap; a second year added to it keeps its old assertion.

Exit: on the eight companies' last five years, Microsoft's FY2023 Q1 `Product` and Coca-Cola's FY2025 Q1 `NorthAmericaSegment` are not subtotals, and every candidate is listed in Results as confirmed or not, with Apple's Product confirmed.

**Step 2. Results on the eight companies, review notes, docs.** Every candidate in the last five years as of 2026-11-30, confirmed or not, and how the gaps change; `docs/team-sync.md` and `docs/versions.md` on merge.

## Alternatives considered

- **The filing's presentation (`pre.tsv`)**, as the issue proposed. It holds no member hierarchy, and on the real filings above it gives the wrong answer both ways (above).
- **The member's name** (a `Product` or `Total` member is a subtotal). Microsoft's coincidence *is* named `Product`. Names are a filer's choice.
- **The XBRL definition linkbase of each filing**, which can nest members under a parent member. Filers usually list the members flat under the domain (Apple's iPhone is not under Product), and it needs a download per filing. Not worth it while the arithmetic check works.
- **Never leave a member out of the gap.** Simpler, but Apple's Product would double-count every quarter it has no split.
- **A majority of periods instead of none failing.** It would let a candidate survive a failed period; a real identity never fails, so a failure is information the app should get, not out-vote.

## Files to change

`domains/fundamentals/revenue_parts.py`, `tests/fundamentals/test_revenue_parts.py`, this doc, `docs/versions.md`, `docs/team-sync.md`.

## Product impact

Serves brief Q1 and Q2 (what a company sells and where) on card B of the revenue parts box (`docs/designs/f2-revenue-parts.md`).

- **Changes** `subtotal_of`: now confirmed subtotals only, so it is empty for a chance match, and that member now counts in the axis's `gap` (Microsoft FY2023 Q1 products, Coca-Cola FY2025 Q1 segments). An app that hides splits whose gap is over a tenth of the total may hide or show different periods.
- **Adds** per member `subtotal_check` (`null`, or `{confirmed, periods_held, periods_failed}`) and the axis note code `subtotal_not_confirmed` (params `member`, `parts`, `periods_held`, `periods_failed`, `first_failed`); a note code the app does not know needs a sentence, or it is shown with the generic text.
- Renames or removes nothing.
- Not in this item: a code for an axis whose split does not reconcile (Caterpillar's segment gap larger than revenue); that is #680 item 6 (which pairs or aggregation members can stand for a one-axis member). `adds_up` false with the `gap` stays the signal meanwhile.
