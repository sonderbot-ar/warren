# Backlog #765 item 1: a same-day amendment comes after its original in the notes and derived quarters too

Issue: https://github.com/sonderbot-ar/warren/issues/765 (item 1, the analyst's blocker 2 on the #719 design) · Branch `backlog-765-same-day-tiers` · Version v0.10.109 when merged.

Status: Done (dec.07.2026). Merged as v0.10.109 (PR #774, merge `d807621`); gatekeeper GO (3,797 passed, 10 skipped; ruff clean); CI green.

## Problem

Since v0.10.105 (#719) the facts layer orders two filings of one day in one case: an amendment (10-K/A, 10-Q/A) filed the same day as the one original it amends comes after it (`facts._later_same_day`, a `tier` column on every row the facts query reads, `facts._order = (filed_at, tier, accession_no)`). That order decides which filing's figure is read and which filing is first.

Downstream, these places still compare filings by date alone, so on such a day they treat the original and its amendment as one moment:

1. `side_of_recast` (`domains/fundamentals/facts.py`): which side of a recast a figure sits on, `d >= recast.filed_at`, for the `series_mixes_vintages` note.
2. `version_dates`: the dates of the filings that reported a period under a tag, a set of dates, for (1).
3. `meaning_state`: which meaning of a changed tag a figure carries, `fact.filed_at < change.filed_at`, for the `tag_changed_meaning`, `series_mixes_meanings` and `run_mixes_meanings` notes.
4. `_Basis.place` and `_Basis._vintage`: which filing's minuend a derived quarter on one basis is taken from (`v.filed_at >= newest`). This can change a figure a run reads.
5. `_quarters_for_flow`'s first-reported rule (`derived.filed_at < q[period].filed_at`): whether a quarter reported on its own only in a later filing gives way to its derivation, which was public first (analyst, design review). This can change a first-reported quarter.
6. `math_engine.period_accessions` (`max(..., key=(filed_at, accession_no))`): which filing a refusal names as the newest Warren read for a missing line (analyst). A filing link, not a number.
7. The sorts of `Recast` and `MeaningChange` lists, and `meaning_state`'s and `dating_changes`'s order among changes (`(filed_at, accession_no)`): the order notes are listed in, and which change dates a figure when two are found.

Example of the wrong reading (1): the original 10-K reports a period P; its amendment, filed the same day, recasts another period and does not report P. P was last reported in a filing that came before the recast, so it is "before"; by date alone it reads "after". The same for (3) with a tag that changed meaning in the amendment.

None of this happens on the eight companies today: no day holds a filing and its own same-day amendment (#719 Step 3; one candidate day, Apple's 2010-01-25, pairs a 10-K/A with a 10-Q of another period, which stays unordered). This item makes the rest of the facts layer agree with the order #719 set, before such a day appears.

## Plan

**Step 0. This doc.**

**Step 1. Filing dates that know a day's order, and one moment per figure.**

- `facts.FilingDates`: a `dict[str, date]` (accession → filing date) with one more attribute, `later: frozenset[str]`, the accessions `_later_same_day` orders after another filing of their day. The #719 rule, `filing_order.later_same_day`: an amendment of the same form, CIK and SEC fiscal year and period as the one original filed that day. A filing with no fy/fp, or with no label row, gets no tier, as in #719; two amendments of one original are both tier 1 and stay in accession order between them, as #719 left them. `filing_dates(conn, cik, as_of=None)` returns one, built with `as_of` (or `date.max` without it), and stays a `FilingDates` when it filters by `as_of`. Every caller that reads it as a dict is unchanged; a plain dict has no `later` and reads as today (tier 0).
  - Point-in-time: the two filings of a pair share a date, so both are public or neither is; with `as_of`, `later` never names a filing after it. `reported._Filings` calls it without `as_of` (as today for the dates): `later` may then name pairs after the question's date, but only accessions of the query's facts are looked up, and those are public, so nothing later is read.
- One rule for a figure's place in time, `facts.fact_moment(fact, filed_at) -> (date, int)`: a reported fact is `(filed_at, 1 if its accession is in later else 0)`; a derived fact (no accession) is its newest input's: the latest of its inputs' dates in `filed_at`, tier 1 when any input of that date is in `later`; with no input in `filed_at`, `(fact.filed_at, 0)` as today. `facts.moment(accession, filed_at)` gives a filing's. Every comparison below compares moments.
- Inside the facts layer, where figures come from database rows, the same object is built from the rows (`_dates_of(periods)`: accession → `filed_at`; `later` = the accessions whose `tier` column is 1) and passed down `get_facts` → `_quarterly(..., filed_at=)` → `_quarters_for_flow(..., filed_at=)` and `_Basis(..., filed_at=)`.
- `Recast` and `MeaningChange` gain `tier: int = 0` (last field, with a default, so code that builds them by hand is unchanged): the tier of the filing they were found in (one value per accession: every row of an accession shares its `tier`), and a `moment` property. Their list sorts, and the order among changes in `meaning_state` and `dating_changes`, become `(filed_at, tier, accession_no)`.
- The `Fact` schema is not changed (the app reads it).
- Tests (`tests/fundamentals/test_same_day_facts.py`): `filing_dates` gives the same dict as before plus `later` on a same-day 10-K and 10-K/A, keeps `later` with an `as_of` on or after the day and has none before it; `fact_moment` on a reported fact, a derived fact with an input in `later` on its newest date, one with that input on an older date (tier 0), and one with no known inputs; a recast and a meaning change found in the amendment carry `tier` 1; two changes on one day sort the original's first whatever the accession numbers.
- Exit: tests green.

**Step 2. The notes read the order.**

- `version_dates` returns, per (start, end, tag), the moments of the filings that reported it, oldest first (its one caller, `reported._series_vintage_notes`, passes it straight to `side_of_recast`).
- `side_of_recast(fact, recast, versions, filed_at)`: a reported fact is "after" when its last moment is at or after the recast's; with no versions, its own `fact_moment`. A derived quarter compares each input's moment, "mixed" when they fall on both sides; with no known input, its own `fact_moment`.
- `meaning_state(fact, changes, filed_at)`: "old" when `fact_moment` is before the change's moment; "mixed" when a derived fact's oldest input moment is before it.
- The pinned test `test_a_recast_in_a_same_day_amendment_still_reads_as_one_moment` is replaced, on purpose, by: (a) its own case still reads "after", correctly, because the amendment itself reported the period (the rule "reported in the recast's filing or later" holds with the day ordered); (b) a period reported only in the original beside a recast in its same-day amendment now reads "before" (by date "after"); (c) a figure reported only in the original, beside a tag change found in its same-day amendment, has the old meaning (by date the new one); (d) a derived quarter with inputs from the original and from the amendment, recast in the amendment, reads "mixed" (by date "after").
- Exit: tests green; the existing note tests unchanged.

**Step 3. Derived quarters and the refusal's filing read the order.**

- `_Basis` gains `filed_at` (a `FilingDates`, default empty); `_vintage` returns a moment (a reported input: the moment of the first filing of its value; a derived input: its `fact_moment`), and `place` keeps the minuend versions at or after the newest subtracted input's moment. The order changes the result only when the subtracted input's vintage is the amendment (analyst, design review): Q3 = M9 − H1 where a 10-Q/A filed the same day as its 10-Q recasts H1, and both give M9. By date the original's M9, on the old basis, is kept beside the amendment's H1; by moment the amendment's M9 is taken. A 10-K/A that recasts a year beside its own 10-K changes nothing here: the 10-K's year is already at or after the nine months' vintage, and `_filing_order` (tiered since #719) lists it before the amendment.
- `_quarters_for_flow`'s first-reported rule compares `fact_moment`s: a Q4 reported on its own only in a 10-K/A, derivable from the same day's 10-K and earlier nine months, gives way to the derivation (public first, in the original); by date it did not.
- `math_engine.period_accessions` takes the run's `filing_dates(conn, cik, as_of)` (built once in `_build_inputs` and reused by the meaning notes) and picks the newest by `(moment, accession_no)`.
- Tests: the Q3 case above (the amendment's M9; by date the original's); the Q4 case in first-reported mode; `period_accessions` names the amendment over its same-day original with a higher accession number.
- `READING_RULES_VERSION` goes from 18 to 19 (`domains/analysis/reading_rules.md`): a derived quarter can read another filing's figure on such a day, though none exists.
- Exit: full suite and ruff green.

**Step 4. Results on the eight companies** (Apple, Microsoft, Walmart, Coca-Cola, Procter & Gamble, Johnson & Johnson, Exxon Mobil, Caterpillar). On the restored snapshot (dec.01.2026), as of 2026-12-01: `filing_dates(...).later` per company (expected empty); `main` against this branch on every company's `get_facts` for every mapped item (latest and first-reported, reported and quarterly, quarterly with one basis), `item_recasts`, `tag_meaning_changes` and the revenue series notes (expected identical); `python -m domains.analysis reproduce --all` (rebuilds each stored run from its stored assumption rows and checks the outputs to the cent, so the rules version does not affect it; expected all reproduce); and one fresh valuation per company on this branch against `main`, row for row (expected identical, so a stored run on rules 18 and a new one on 19 never differ on these companies). This step can only show "no change": the protection for a future same-day pair is the synthetic tests.

## Results (Step 4, dec.07.2026)

On the snapshot of dec.01.2026 (restored, schema 25), as of 2026-12-01, `main` (`f9752cd`) against this branch:

- `filing_dates(...).later` is empty for all eight companies: no day holds a filing and its own same-day amendment, as #719 found.
- Every company's `get_facts` for all mapped items, latest and first-reported, reported, quarterly and annual, and quarterly on one basis (1,626 to 2,097 reported facts a company): identical. `item_recasts` on every item (2 to 76 a company) and `tag_meaning_changes` (Exxon's one) identical apart from the new `tier` field, 0 everywhere.
- Fresh valuation inputs (`build_inputs`, every assumption row and note) for each company on 2020-03-02 and 2024-06-03: 16 of 16 identical. As of 2026-11-25 every company is refused on both sides (`market_data_not_refreshed`: the snapshot's prices stop before it), so the newest date checked is 2024-06-03.
- `python -m domains.analysis reproduce --all`: 2,764 of 2,764 runs reproduce to the cent.

The steps were built in one commit (Steps 1–3 share `FilingDates` and `fact_moment`; the tests are split by step in `tests/fundamentals/test_same_day_tiers.py`). A check during the build confirmed the Step 3 case: with the order switched off, the Q3 test reads 130 (the original's nine months beside the amendment's half year), 120 with it. Full suite: 3,797 passed, 10 skipped; ruff clean.

## Alternatives considered

- **A `tier` field on `Fact`** (the issue's wording). It would carry the order with every figure, but `Fact` is in what the app reads (`reported_period` lines), and every `Fact` built by hand (derivations, tests) would need it. The tier is a property of a filing, not of a figure, and is looked up by accession in one set; derived facts already carry their inputs' accessions. Rejected; nothing outside the facts layer needs the tier.
- **A new `tiers` parameter on each function.** Clearer at each signature, but it would be threaded through `meaning_of`, `state_for_change`, `dating_changes`, `_with_meaning_note`, `_meaning_note`, the series notes and the run's `_meaning_notes`, all of which already pass `filed_at`. Carrying `later` on the `filed_at` mapping reaches them all with no signature change. A plain dict still works and means "no tiers"; the risk is a caller building its own dict and silently losing the order. Today every caller gets it from `filing_dates`, and a test calls each note path with a `FilingDates` on a same-day pair.
- **The amendment always wins over its same-day original in `_Basis`**, instead of "the first filing on the newest basis" (#264). A different rule; nothing here needs it, so `_Basis` keeps its rule with moments in place of dates.
- **Revenue parts' cutoffs** (`revenue_parts.py`, which cut at whole dates where a split is read as of a filing) have the same gap; out of this item, filed as a follow-up (analyst idea).
- **Acceptance time instead of a tier.** EDGAR's acceptance timestamp would order every same-day pair, not only an amendment after its original, but Warren does not store it and companyfacts does not give it (#719, *Alternatives*).

## Files to change

- `domains/fundamentals/facts.py`: `FilingDates`, `moment`, `fact_moment`, `Recast.tier`, `MeaningChange.tier`, `version_dates`, `side_of_recast`, `meaning_state`, `dating_changes`, `_Basis`, `_quarters_for_flow`, `_quarterly`, `get_facts`, the sorts.
- `domains/analysis/math_engine.py`: `period_accessions`, one `filing_dates` per run.
- `domains/analysis/reading_rules.py` and `reading_rules.md`: version 19.
- `tests/fundamentals/test_same_day_facts.py` (the pinned test renamed), `tests/fundamentals/test_same_day_tiers.py` (the new tests, by step), `tests/analysis/test_series_recast.py` (hand-built versions become moments).
- `docs/versions.md`, `docs/team-sync.md`.

## Product impact

None of the brief's questions changes on the eight companies: no day holds a filing and its same-day amendment (Step 4 checks every figure and note). No field, code or English text is added, renamed or removed: `Recast.tier` and `MeaningChange.tier` are internal (no `to_dict` carries them), and `version_dates` is read by one engine function.

On a future same-day pair (the same "newest filing wins" the app shows since v0.10.105):

- `reported_period` (brief Q1): a derived quarter on one basis can take another filing's figure, which moves its `value`, `basis_note`, the filings in `inputs` (now the 10-Q/A or 10-K/A) and `changed` against `first_reported`; in first-reported mode a quarter can be the derivation instead of the amendment's own figure. *Fuente* should show the amendment's form (10-K/A, 10-Q/A), which shares its date with the original, not "the 10-K of {date}" alone.
- The `series_mixes_vintages`, `series_mixes_meanings`, `tag_changed_meaning` and `run_mixes_meanings` notes put a figure from the original before a change made in its amendment; their `accession_no` and `form` can name an amendment dated the same day as the original.
- A refused run's `filings` names the amendment as the newest filing read.

Stored runs are never rebuilt: they keep their own figures. Reading rules go to 19 with this version (18 came with v0.10.105), so a run asked for again is built fresh beside the stored one, as after every rules version; if the two differ, the app's "both versions recorded and different" note applies, and the newer one is on the corrected rules. On the eight companies they are identical (Step 4). The brief's list of reading-rules versions (`docs/product/brief.md`, "Two runs of the same date") stops at 17 and can add 18 (v0.10.105) and 19 (this version).

## Review

Design review, dec.07.2026:

- **Explainer**, 4 blockers, all taken: how `_Basis` gets the order (now `filed_at` passed down `get_facts` → `_quarterly` → `_quarters_for_flow`); one rule for a derived figure's moment (`fact_moment`, used everywhere); the Step 3 test named by forms and periods; `reproduce --all` checks stored rows, so the rules version does not affect it (Step 4). Ideas taken: the tier rule restated, `dating_changes` listed, the `_Filings` caller without `as_of` explained, the eight companies named.
- **Analyst**, NO-GO with 2 blockers, both taken: the Step 3 case was wrong (a 10-K/A beside its 10-K changes nothing in `_Basis`; the case is a 10-Q/A recasting the subtracted half year); two more date-only places, the first-reported rule in `_quarters_for_flow` and `period_accessions`, are now in Step 3. Ideas taken: `filing_dates` keeps `later` with `as_of` (tested), `_vintage` of a derived input explicit; revenue parts' cutoffs filed as a follow-up.
- **Professor**, GO (Rule 12b-15; Croushore and Stark 2001 on ordered data vintages). Ideas: a note comparing two same-day filings could say "the amendment filed the same day" (a text change, for the front-end); the lesson for #719 item 4 can use a same-day 10-K and 10-K/A. The two-amendments order is left as #719 left it (now said in Step 1).
- **Gatekeeper** (PR #774), GO, no blockers (3,797 passed, 10 skipped; ruff clean; reading rules 19 match the fingerprint; no test weakened). Ideas filed as #776: a real equality check in the `filing_dates` test, and a guard that every caller passes a `FilingDates`; this doc's file list (fixed).
- **Product lead**: 3 gaps, all taken: stored runs are never rebuilt (Product impact reworded as in team-sync v0.10.105), the reading-rules versions named, and the fields a derived quarter's change touches listed.
