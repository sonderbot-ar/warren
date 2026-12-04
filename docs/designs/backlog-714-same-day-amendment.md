# Backlog #714 item 2: a same-day amendment comes after its original

Issue: https://github.com/sonderbot-ar/warren/issues/714 (design review of PR #713, backlog #711) · Branch `backlog-714-same-day-amendment` · Version v0.10.89 when merged.

Status: Done (dec.04.2026). Merged as v0.10.89 (PR #718, merge `e236956`); gatekeeper GO; CI green. Follow-ups #719; #714 item 3 stays open.

## Problem

Since v0.10.87 (#711), Warren treats every filing of a company filed on one day as one group when it looks for relabelled revenue parts, because it keeps no filing time and accession numbers need not follow it. Elsewhere it still picks "the newest filing" on a day by accession number (`_filings_on_axis`, `_left_out`, `_not_read` in `domains/fundamentals/revenue_parts.py`), which is the same unsupported order.

One same-day order is known without a time: an amendment is always filed after the filing it amends (Exchange Act Rule 12b-15, 17 CFR 240.12b-15; the SEC's own `filed` date is only a date, and a filing accepted after 5:30 pm counts as the next business day, so that cutoff can split a pair across two days but never reverse it). When a company files a 10-K and, the same day, a 10-K/A of that 10-K (a corrected exhibit, a missing XBRL file), the amendment is the newer view. Today Warren groups the two when it looks for relabels (so if the amendment fixes a name the original got wrong, the two contradict each other and neither rename is applied), and picks the newest of the two by accession number.

The analyst's point on #713: Warren stores the form (`Row.form`), so this pair can be ordered. None of the eight companies has two filings on one day today (#711 Results), so this is hardening: it changes no output now.

Item 3 of #714 (store the SEC's acceptance time, which orders any same-day filings) is not taken here; see *Alternatives*.

## Plan

**Step 0. This doc.**

**Step 1. A tier for an amendment of a same-day original, and every same-day order by it** (`domains/fundamentals/revenue_parts.py`, `tests/fundamentals/test_revenue_parts.py`).

- A filing's *own period* is the latest `period_end` among all its stored rows in `revenue_part_facts` (any revenue tag, totals and axes alike; the FSN's `ddate`, which the SEC rounds to a month end the same way in both filings, so a 53-week year ending 2025-09-27 reads 2025-09-30 in both). A 10-K/A and a 10-K with the same own period amend the same year; a 10-K/A for last year's 10-K filed beside this year's 10-K does not amend it. A false match would need an amendment of another year to report revenue dated after that year; a 10-K/A that re-tags only the prior-year column gets another own period and stays grouped, so the stand-in fails safe (analyst). The SEC's own `period` field is the stricter test; see *Alternatives*.
- *Filings that day* are the filings with stored rows (`revenue_part_facts`, all the company's CIKs). A same-day 8-K, or a 10-K/A that adds only Part III and has no revenue row, is not seen and does not stop the order. An amendment is paired with an original by its form: `10-K/A` amends a `10-K`, `10-Q/A` a `10-Q` (the FSN keeps only these four forms, `fsn_client.FORMS`).
- `_tiered(rows)`: for each filing date, across all the company's CIKs (analyst 1: Exxon files under a successor CIK too), when the day holds exactly one original filing (`10-K` or `10-Q`) and every other filing that day is an amendment of the same form, CIK and own period, those amendments get `tier` 1; every other row keeps `tier` 0. Any other same-day mix (two originals, an amendment of another period, a 10-Q/A beside a 10-K) stays one unordered group, as today. Two amendments of one original on one day are both tier 1, unordered between them.
- `Row` gains `tier: int = 0`; `_rows` returns `_tiered(...)`. All of a filing's rows share its filing date, so the tier does not depend on `as_of`.
- One ordering key, `_order(r) = (filed_at, tier, accession_no)`, in `_filings_on_axis`, `_left_out` and `_not_read` (rows). The accession number stays the last tie-break only inside a tier, where nothing orders the filings (unchanged behaviour there: two same-day originals are still read in accession order, so the property below holds only for the tiered case). `_not_read`'s fallback to skipped facts, which carry no form, keeps the accession order.
- Since `_filings_on_axis` feeds `_history`, the newest view of a part on such a day is the amendment's: a split's `changed` and `moved`, a derived Q4's presentation and its `first_filing`, and `axis_view` all see the amendment as the later filing. That is intended: it is what "the newest filing wins" (rule 2) means once the day is ordered. `_recasts` works by filing day and is unchanged; an original and its same-day amendment that both move values give a change `(day, day)`, as two same-day filings already could, and only `recasts[-1]` is read, so a repeated date changes nothing (professor 4).
- `_relabels` keys by `(filed_at, tier)` instead of `filed_at`: the original's relabels are one group, its same-day amendments' the next, so an amendment that renames a member back is a later relabel, as on a later day (#700), not a contradiction (#711). `_rename_conflicts` still returns the filing day (the key's date), so `rename_conflict`'s `filed_at` is unchanged in meaning.
- Tests: a 10-K/A filed the same day as its 10-K, reverting the 10-K's relabel, gives the 10-K/A's name whichever accession number is higher (before: no rename, or the 10-K's, by accession number); a same-day amendment's relabel follows the original's as a chain; a 10-K/A of another own period, a second original, a 10-Q/A beside a 10-K, or an amendment under the company's other CIK on the same day leave every row tier 0; an amendment alone, or on the next day, is tier 0; the newest view on such a day is the amendment's (`axis_view`); `_tiered` keeps the rows and their order; a Hypothesis property over the accession numbers: with an amendment, the tier and the rename never depend on them, and without one every row is tier 0 (professor: the tier only refines the order).

Exit: tests green; `ruff check .`, `ruff format --check .`.

**Step 2. Results on the eight companies.** On the restored snapshot, `main` against this branch, as of 2026-11-30: `revenue-parts show --years 10 --json` for every company, compared; and a count of days with two filings of one company in `revenue_part_facts`. Expected: no such day, so byte for byte the same output.

## Alternatives considered

- **Store the SEC's acceptance time (#714 item 3).** `sub.tsv` carries `accepted`, which orders every same-day pair, not only an amendment after its original. The filtered cache keeps `SUB_COLUMNS`, which hold `period`, `fy` and `fp` but not `accepted`, so it needs a migration, a change to the cache files, and a fresh download of every FSN zip since 2009 (15 MB to 350 MB each, about 70 of them), for a case that occurs on none of the eight companies. Not now: kept open in #714 for the day a same-day pair that is not an amendment shows up, or the universe grows.
- **Store the SEC's `period` (and `fy`, `fp`) and use it as the own period (professor 2, analyst).** Stricter than the revenue-row stand-in, and cheaper than the acceptance time: the cached files already hold it, so a migration and a reload from the cache, no download. Not now, since the stand-in fails safe and no day needs it; filed as an idea. `prevrpt` must never be used: the SEC sets it as of the data set's later cut-off, so it looks past `as_of`.
- **Every amendment after every original filed that day.** Simpler, but a 10-K/A of last year filed beside this year's 10-K, or a 10-Q/A beside a 10-K, carries no such order; the rule would make one up. The tier needs the amendment and the original to be of one form and one own period.
- **Order by accession number (as before #711).** Accession numbers come from the filer agent's sequence, not the SEC's clock; #711 dropped this for relabels.

## Files to change

- `domains/fundamentals/revenue_parts.py`: `Row.tier`, `_tiered`, `_order`, `_rows`, `_filings_on_axis`, `_left_out`, `_not_read`, `_relabels`, `_rename_conflicts`.
- `tests/fundamentals/test_revenue_parts.py`: examples and one property.
- `docs/team-sync.md`, `docs/versions.md`, `docs/build-plan.md` on merge.

## Product impact

The revenue-parts views (`revenue_parts`, `revenue_parts_series`, the revenue-parts box planned for the first screen, and #698's part-change card). **No output is added, renamed or removed**; `tier` stays inside the engine. On a day with a filing and its same-day amendment, the amendment's split is the one shown: the filing panel, `derived_from` and `first_filing` name the 10-K/A, and its relabels apply after the original's, so a member the original misnamed and the amendment corrected matches the year earlier (`member_renamed`, with `filed_as` the name the year earlier used) instead of showing as removed and added with `rename_conflict`. So `rename_conflict` (v0.10.88) no longer covers "a 10-K and its 10-K/A on one day that disagree"; it still covers a filing that contradicts itself and two originals filed on one day, and its Spanish sentence still fits those. None of the eight companies has such a day (Step 2), so nothing changes on screen today. No brief question covers revenue parts yet; the engine calls (`revenue_parts`, `revenue_parts_series`) and the part-change card of #698 read them.

## Results

All eight companies as of 2026-11-30, on the snapshot of dec.01.2026 (restored this run), `main` against this branch: `python -m domains.fundamentals revenue-parts show --ticker T --as-of 2026-11-30 --years 10 --json`.

- **The output is byte for byte the same on all eight companies** (278 KB for Walmart to 1.8 MB for Microsoft).
- `revenue_part_facts` holds 285 filings on 285 company-days, counted across each company's CIKs (analyst idea 3): no day holds two filings, so no row is tiered. One filing of the 285 is an amendment (a 10-K/A), on a day of its own.

## Review notes

(Design review, dec.04.2026. Each reviewer saw only this doc and the code.)

- **Explainer**, 4 gaps called blockers, all wording, all fixed: which rows give the own period, which filings count on a day, that the order also reaches `_history` and a derived Q4's presentation (now stated as intended), and the skip-only fallback. Also answered: the forms (the FSN keeps four), pairing by form, `_relabels`' key type, and that two same-day originals stay in accession order (the property is for the tiered case).
- **Analyst**, READY. Taken: objection 1, the day is keyed across all the company's CIKs and an amendment must share its original's CIK (test with Exxon's successor CIK); objection 2, the cost of the SEC `period` field corrected in *Alternatives*. Checked on paper: a Part III-only 10-K/A has no rows, so it does not count; month-end rounding is alike in both filings; every failure falls back to today's group. Ideas: store `sub.period`; check a joint filing under two CIKs is listed once; Step 2 counts same-day pairs across CIKs.
- **Professor**, GO. Taken: Rule 12b-15 cited here and in `_tiered`; the `period` field and `prevrpt` in *Alternatives*; the skip-only fallback stated; `_recasts` explained (a repeated day is harmless); the converse property (no amendment, every row tier 0). Idea for the app: a lesson on how EDGAR dates filings (date, acceptance time, the 5:30 pm cut-off, amendments).
- **Front-end lead**, CHANGES, taken: the wrong brief citation replaced (no brief question covers revenue parts yet); `rename_conflict` now covers fewer cases, said here and to go in the team-sync entry; the filing panel names the 10-K/A on such a day. No app change needed.
- **Gatekeeper**, GO, no blockers (3,365 passed, 10 skipped; ruff clean): the code matches the doc, the tier is computed after the `as_of` filter so it cannot see a later filing, and nothing is weakened. Ideas filed as #719: the facts layer's same-day order (`facts.py`), the SEC's `period` as the own period, joint filings under two CIKs, and the professor's lesson on how EDGAR dates filings.
