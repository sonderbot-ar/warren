# Backlog #765 item 1: a same-day amendment comes after its original in the notes and derived quarters too

Issue: https://github.com/sonderbot-ar/warren/issues/765 (item 1, the analyst's blocker 2 on the #719 design) · Branch `backlog-765-same-day-tiers` · Version v0.10.109 when merged.

Status: In progress (dec.07.2026).

## Problem

Since v0.10.105 (#719) the facts layer orders two filings of one day in one case: an amendment (10-K/A, 10-Q/A) filed the same day as the one original it amends comes after it (`facts._later_same_day`, a `tier` column on every row the facts query reads, `facts._order = (filed_at, tier, accession_no)`). That order decides which filing's figure is read and which filing is first.

Downstream, five places still compare filings by date alone, so on such a day they treat the original and its amendment as one moment:

1. `side_of_recast` (`domains/fundamentals/facts.py`): which side of a recast a figure sits on, `d >= recast.filed_at`, for the `series_mixes_vintages` note.
2. `version_dates`: the dates of the filings that reported a period under a tag, a set of dates, for (1).
3. `meaning_state`: which meaning of a changed tag a figure carries, `fact.filed_at < change.filed_at`, for the `tag_changed_meaning`, `series_mixes_meanings` and `run_mixes_meanings` notes.
4. `_Basis.place` and `_Basis._vintage`: which filing's year a derived quarter on one basis is taken from (`v.filed_at >= newest`). This one can change a figure a run reads.
5. The sorts of `Recast` and `MeaningChange` lists (`(filed_at, accession_no)`): the order notes are listed in, and which change dates a figure when two are found.

Example of the wrong reading (1): the original 10-K reports a period P; its amendment, filed the same day, recasts another period and does not report P. P was last reported in a filing that came before the recast, so it is "before"; by date alone it reads "after". The same for (3) with a tag that changed meaning in the amendment, and for (4) with a year recast in the amendment beside nine months in the original.

None of this happens on the eight companies today: no day holds a filing and its own same-day amendment (#719 Step 3; one candidate day, Apple's 2010-01-25, pairs a 10-K/A with a 10-Q of another period, which stays unordered). This item makes the rest of the facts layer agree with the order #719 set, before such a day appears.

## Plan

**Step 0. This doc.**

**Step 1. Filing dates that know a day's order.**

- `facts.filing_dates(conn, cik, as_of=None)` returns a `FilingDates`: a `dict[str, date]` (accession → filing date, exactly as today, so every caller and test that reads it as a dict is unchanged) with one more attribute, `later: frozenset[str]`, the accessions `_later_same_day(conn, cik, as_of or date.max)` orders after another filing of their day. A plain dict passed where a `FilingDates` is expected has no `later` and reads as today (tier 0 everywhere).
- One helper, `facts.moment(day, accession, later) -> (date, int)`: the filing's place in time, its date and 1 when it is in `later`, else 0. Every comparison below compares moments, not dates.
- `Recast` and `MeaningChange` gain `tier: int = 0` (last field, with a default, so code that builds them by hand is unchanged), set from the `tier` column of the row they are found in, and a `moment` property. Their list sorts and `meaning_state`'s choice among changes become `(filed_at, tier, accession_no)`.
- The `Fact` schema is not changed (the app reads it): a fact's tier is looked up from its accession number in `later`.
- Tests: `filing_dates` gives the same dict as before plus `later` on a same-day 10-K and 10-K/A; `later` is empty when their day is after `as_of` (point-in-time); a found recast or meaning change in the amendment carries `tier` 1; two changes on one day sort original first, whatever the accession numbers.
- Exit: tests green.

**Step 2. The notes read the order.**

- `version_dates` returns, per (start, end, tag), the moments of the filings that reported it, oldest first (a list of `(date, tier)`; its one caller, `reported._series_vintage_notes`, passes it straight to `side_of_recast`).
- `side_of_recast(fact, recast, versions, filed_at)`: a reported fact is "after" when its last moment is at or after the recast's moment; a derived quarter compares its inputs' moments (`filed_at` and its `later`). The fallback for a fact with no versions is its own moment.
- `meaning_state(fact, changes, filed_at)`: a fact is before a change when its moment is before the change's. A reported fact's moment is its filing date and its accession's tier; a derived quarter's is its newest input's (the latest date; tier 1 when any input of that date is in `later`). "mixed" compares the oldest input moment.
- The pinned test `test_a_recast_in_a_same_day_amendment_still_reads_as_one_moment` is replaced, on purpose, by two: (a) its own case still reads "after", correctly, because the amendment itself reported the period (the rule "reported in the recast's filing or later" holds with the day ordered); (b) the case above, a period reported only in the original beside a recast in its same-day amendment, now reads "before" (it read "after"). The same pair of tests for `meaning_state` ("old" now, "new" before) and for a derived quarter whose inputs are the original and the amendment ("mixed" when the recast is in the amendment and an input in the original).
- Exit: tests green; the `series_mixes_vintages` and meaning notes' fixtures unchanged.

**Step 3. Derived quarters on one basis read the order.**

- `_Basis` gains `later: frozenset[str] = frozenset()`, built where `_Basis` is (`facts._quarters`'s caller, from the rows' `tier` column); `_vintage` returns a moment and `place` keeps the versions at or after the newest subtracted input's moment.
- Test: a year recast in a 10-K/A filed the same day as the 10-K that first gave the nine months' basis: the quarter is taken from the amendment's year (by date alone the original's year, filed the same day, was taken first).
- `READING_RULES_VERSION` goes from 18 to 19 (`domains/analysis/reading_rules.md`): a derived quarter can read another filing's year on such a day, though none exists. Every stored run then counts as made under older rules, so the app and the pipeline build a fresh run the next time one is asked for, as after every earlier version.
- Exit: full suite and ruff green.

**Step 4. Results on the eight companies.** On the restored snapshot, as of 2026-12-01: `filing_dates(...).later` per company (expected empty), and every company's `item_recasts`, `tag_meaning_changes` and the reported series notes on revenue, `main` against this branch (expected identical); `python -m domains.analysis reproduce --all` (expected every run reproduces).

## Alternatives considered

- **A `tier` field on `Fact`** (the issue's wording). It would carry the order with every figure, but `Fact` is in what the app reads (`reported_period` lines), and every `Fact` built by hand (derivations, tests) would need it. The tier is a property of a filing, not of a figure, and is looked up by accession in one set; derived facts already carry their inputs' accessions. Rejected for now; nothing outside the facts layer needs the tier.
- **A new `tiers` parameter on each function.** Clearer at each signature, but it would be threaded through `meaning_of`, `state_for_change`, `dating_changes`, `_with_meaning_note`, `_meaning_note`, the series notes and the run's `_meaning_notes`, all of which already pass `filed_at`. Carrying `later` on the `filed_at` mapping reaches them all with no signature change. A plain dict still works and means "no tiers" — the risk is a caller building its own dict and silently losing the order; today both callers use `filing_dates`, and a test checks it.
- **Acceptance time instead of a tier.** EDGAR's acceptance timestamp would order every same-day pair, not only an amendment after its original, but Warren does not store it and companyfacts does not give it (#719, *Alternatives*).

## Files to change

- `domains/fundamentals/facts.py`: `FilingDates`, `moment`, `Recast.tier`, `MeaningChange.tier`, `version_dates`, `side_of_recast`, `meaning_state`, `_Basis`, the sorts.
- `domains/analysis/reading_rules.py` and `reading_rules.md`: version 19.
- `tests/fundamentals/test_same_day_facts.py` (the pinned test replaced; new tests), `tests/analysis/test_series_recast.py` (hand-built versions become moments).
- `docs/versions.md`, `docs/build-plan.md` (nothing: backlog items have no row), `docs/team-sync.md`.

## Product impact

None of the brief's questions changes on the eight companies: no day holds a filing and its same-day amendment. No output, field, code or English text is added, renamed or removed: `Recast.tier` and `MeaningChange.tier` are internal (no `to_dict` carries them), `version_dates` is read by one engine function. On a future same-day pair, the `series_mixes_vintages`, `series_mixes_meanings`, `tag_changed_meaning` and `run_mixes_meanings` notes would put a figure from the original before a change made in its amendment, and a derived quarter on one basis would take the amendment's year: the same "newest filing wins" the app already shows since v0.10.105. Stored runs are rebuilt on next ask (reading rules 19), as after every rules version.

## Review

(pending)
