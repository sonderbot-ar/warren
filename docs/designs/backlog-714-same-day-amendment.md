# Backlog #714 item 2: a same-day amendment comes after its original

Issue: https://github.com/sonderbot-ar/warren/issues/714 (design review of PR #713, backlog #711) · Branch `backlog-714-same-day-amendment` · Version v0.10.89 when merged.

Status: In progress (dec.04.2026).

## Problem

Since v0.10.87 (#711), Warren treats every filing of a company filed on one day as one group when it looks for relabelled revenue parts, because it keeps no filing time and accession numbers need not follow it. Elsewhere it still picks "the newest filing" on a day by accession number (`_filings_on_axis`, `_left_out`, `_not_read` in `domains/fundamentals/revenue_parts.py`), which is the same unsupported order.

One same-day order is known without a time: an amendment is always filed after the filing it amends. When a company files a 10-K and, the same day, a 10-K/A of that 10-K (a corrected exhibit, a missing XBRL file), the amendment is the newer view. Today Warren groups the two when it looks for relabels (so if the amendment fixes a name the original got wrong, the two contradict each other and neither rename is applied), and picks the newest of the two by accession number.

The analyst's point on #713: Warren stores the form (`Row.form`), so this pair can be ordered. None of the eight companies has two filings on one day today (#711 Results), so this is hardening: it changes no output now.

Item 3 of #714 (store the SEC's acceptance time, which orders any same-day filings) is not taken here; see *Alternatives*.

## Plan

**Step 0. This doc.**

**Step 1. A tier for an amendment of a same-day original, and every same-day order by it** (`domains/fundamentals/revenue_parts.py`, `tests/fundamentals/test_revenue_parts.py`).

- A filing's *own period* is the latest `period_end` among its revenue rows (the FSN's `ddate`, month-end rounded the same way in both filings). A 10-K/A and a 10-K with the same own period amend the same year; a 10-K/A for last year's 10-K filed beside this year's 10-K does not amend it.
- `_tiered(rows)`: for each CIK and filing day, when the day holds exactly one original filing (`10-K` or `10-Q`) and every other filing that day is an amendment of the same form (`10-K/A` of a `10-K`, `10-Q/A` of a `10-Q`) with the same own period, those amendments get `tier` 1; every other row keeps `tier` 0. Any other same-day mix (two originals, an amendment of another period, a 10-Q/A beside a 10-K) stays one unordered group, as today. Two amendments of one original on one day are both tier 1, unordered between them.
- `Row` gains `tier: int = 0`; `_rows` returns `_tiered(...)`. All of a filing's rows share its filing date, so the tier does not depend on `as_of`.
- One ordering key, `_order(r) = (filed_at, tier, accession_no)`, in `_filings_on_axis`, `_left_out` and `_not_read` (rows). The accession number stays the last tie-break only inside a tier, where nothing orders the filings (unchanged behaviour there).
- `_relabels` keys by `(filed_at, tier)` instead of `filed_at`: the original's relabels are one group, its same-day amendments' the next, so an amendment that renames a member back is a later relabel, as on a later day (#700), not a contradiction (#711). `_rename_conflicts` still returns the filing day (the key's date), so `rename_conflict`'s `filed_at` is unchanged in meaning.
- Tests: a 10-K/A filed the same day as its 10-K, reverting the 10-K's relabel, gives the 10-K/A's name (today: no rename); the same pair with the accession numbers swapped gives the same; a 10-K/A of another own period on the same day stays grouped (no rename); two originals and an amendment on one day stay grouped; a 10-Q/A beside a 10-K stays grouped; the newest view of a part on such a day is the amendment's whatever the accession numbers (`axis_view`); `_tiered` keeps rows and their order, and gives tier 1 only to amendments; a Hypothesis property: the tiers and the renames do not depend on the accession numbers of the day's filings.

Exit: tests green; `ruff check .`, `ruff format --check .`.

**Step 2. Results on the eight companies.** On the restored snapshot, `main` against this branch, as of 2026-11-30: `revenue-parts show --years 10 --json` for every company, compared; and a count of days with two filings of one company in `revenue_part_facts`. Expected: no such day, so byte for byte the same output.

## Alternatives considered

- **Store the SEC's acceptance time (#714 item 3).** `sub.tsv` carries `accepted`, which orders every same-day pair, not only an amendment after its original. It needs a migration, a change to the filtered cache files, and a fresh download of every FSN zip since 2009 (the cached copies keep only `SUB_COLUMNS`; the zips are 15 MB to 350 MB each, about 70 of them), for a case that occurs on none of the eight companies. Not now: kept open in #714 for the day a same-day pair that is not an amendment shows up, or the universe grows.
- **Every amendment after every original filed that day.** Simpler, but a 10-K/A of last year filed beside this year's 10-K, or a 10-Q/A beside a 10-K, carries no such order; the rule would make one up. The tier needs the amendment and the original to be of one form and one own period.
- **Order by accession number (as before #711).** Accession numbers come from the filer agent's sequence, not the SEC's clock; #711 dropped this for relabels.

## Files to change

- `domains/fundamentals/revenue_parts.py`: `Row.tier`, `_tiered`, `_order`, `_rows`, `_filings_on_axis`, `_left_out`, `_not_read`, `_relabels`, `_rename_conflicts`.
- `tests/fundamentals/test_revenue_parts.py`: examples and one property.
- `docs/team-sync.md`, `docs/versions.md`, `docs/build-plan.md` on merge.

## Product impact

The revenue-parts views (`revenue_parts`, `revenue_parts_series`, the revenue-parts box planned for the first screen, and #698's part-change card). **No output is added, renamed or removed**; `tier` stays inside the engine. On a day with a filing and its same-day amendment, the amendment's split is the one shown and its relabels apply after the original's, so a member the original misnamed and the amendment corrected matches the year earlier (`member_renamed`) instead of showing as removed and added with `rename_conflict`. None of the eight companies has such a day (Step 2), so nothing changes on screen today. Brief questions served: Q5 (what moved revenue) through card B and C, unchanged.

## Results

(Step 2, to fill.)

## Review notes

(Design review, to fill.)
