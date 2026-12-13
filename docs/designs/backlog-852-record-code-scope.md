# Backlog #852: the track record's code-version note says whose forecasts it covers

Status: merged (dec.13.2026) as v0.10.139, PR #856 (merge `64f8bc8`). Branch `backlog-852-record-code-scope`. From the #849 design review (analyst, suggestion 2).

## Problem

`track_record` (`domains/evaluation/track_record.py`, around line 772) adds the note `code_differs` when the company's past forecasts behind the record's rows were made with more than one code version (`record_code_versions`, the origins in `_group_rows`, since v0.10.138). Its text says "the past forecasts were made with more than one code version". But the record also shows, on every row, the pooled p10–p90 range that forecast had (`rows_for` through `_range_index(scored, ticker)`), and each of those ranges was built from every company's misses known on the forecast's own date (`run_ranges.scored_origin_rows` → `ranges.subject_rows` → `ranges.known(..., on=subject.as_of)`). Those other companies' forecasts can carry code versions the note never names. A student reading "the past forecasts" can take the note to cover the ranges too.

The issue's second point (`run_ranges`'s `code_differs` and `choices_differ` read every horizon and pool in `known`, an upper bound when a horizon or pool builds no range) is already said in `run_ranges.known_origin_ids`'s docstring and in #849's design (Step 1); this item does not change it.

## Plan

**Step 0. This doc and its review.** Explainer and analyst (a provenance note: no method, firing rule or number changes, so the professor is not needed, as for #849); the product lead on *Product impact*. Exit: review recorded below.

**Step 1. The note names its scope and the pooled ranges' versions.**
- New helper `pooled_code_versions(conn, pairs, rows)`: the code versions of the origins behind every pair (`ranges.ErrorPair`: one origin's revenue and EBIT miss for one forecast quarter, `filed_at` the later of the two filings) filed on or before `latest`, where `latest` is the newest `RangeHeld.made_on` over the record's rows, items and pools: the date of the newest range the record actually shows (the group's first origin scored in M9's rolling test, `dedup_scored`, `track_record.py` `_held`). A shown range dated d was built from the pairs filed by d (`ranges.known(..., on=subject.as_of)`), so the union over the shown ranges is exactly the pairs filed by `latest`, up to the horizon and pool upper bound #849 already admits. No range shown (every row warm-up before 2021, or `no_history`): an empty list (analyst B1: not the latest origin behind the rows, whose later repeats and warm-up origins draw no range on screen). The company and scaled pools read subsets of the pooled pairs (`ranges.py` `known`, `run_ranges.py` scaled). The ranges are recomputed today from the stored misses (`scored_origin_rows`), so the versions listed are those of the forecasts behind the misses, not of the code that draws the range (analyst S3).
- When the note fires (unchanged rule: the company's rows carry more than one version), its params become `{"origins_code_versions": [...], "scope": "company", "pooled_code_versions": [...]}`: `origins_code_versions` as today; `scope` always `"company"` (the list is the company's own forecasts behind the rows); `pooled_code_versions` sorted, empty when the record shows no range (the text then drops its second clause). Text: "the company's past forecasts behind these rows were made with more than one code version: A, B; their pooled ranges were built from every company's past misses, made with A, B, C".
- `run_ranges`'s `code_differs` is not touched (it already compares with every company's origins behind `known`).

Tests (`tests/evaluation/test_track_record.py`): the two existing `code_differs` tests assert the new params (their `origins_code_versions` unchanged); new: another company's origin whose miss is filed by the newest shown range's date shows in `pooled_code_versions` and not in `origins_code_versions`; one filed after that date (but before the record's date, and before a later repeat origin of the same group) does not; a warm-up-only record gives `[]`; the note still does not fire when the company has one version and another company a second (firing unchanged); the text names "the company's" and the pooled list.
Exit: tests green; `pytest -q`, `ruff check .`, `ruff format --check .` clean.

**Step 2. Real data.** On the restored snapshot, for every company on the 1st of every month from jan.2019 to dec.2026 where the note fires: the two lists side by side, counted (how many dates have a pooled list longer than the company's, and which versions it adds). Firing counts must equal v0.10.138's (#849 Results). Also count the dates where the latest origin behind the rows (the plan before review) would give a different list (analyst S2). Exit: counts in Results.

## Alternatives considered

- **Text only.** Says the scope but leaves the app no way to show which versions built the ranges; the param costs one query.
- **Fire also when only the pooled ranges mix versions.** Changes when the note appears (on most dates, since the pool spans eight companies rebuilt at different times), which is a product choice beyond this issue; the product lead can ask for it in a `front-end` issue. The new param lets the app see it either way when the note fires.
- **Rename the code to `company_code_differs`.** Breaks the app's catalogue for a wording fix; a `scope` param does the job.

## Files to change

`domains/evaluation/track_record.py`, `tests/evaluation/test_track_record.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.

## Product impact

Serves Q6 (how has Warren done on this company) in `docs/product/brief.md`. On `TrackRecord.notes`, `code_differs` gains two params, `scope` (`"company"`) and `pooled_code_versions` (sorted list of code versions; empty means no row shows a range, and the app drops the pooled clause), and its English fallback text changes; nothing renamed or removed, and it fires exactly when it did. `RunRanges.notes`' `code_differs` is unchanged. The brief has Spanish only for the range note (Q5); if the app shows the track record's note, it should say it covers the company's own past forecasts, and may say the ranges also read other companies' forecasts. No version string is shown to students (brief, Q5).

## Design review

dec.13.2026: explainer, analyst, and the product lead on *Product impact*.

- Analyst NO-GO on one blocker, accepted: B1, `latest` was the latest origin behind the rows, which counts later repeats of a forecast and warm-up origins that draw no range on screen; now the newest shown range's date, and an empty list when none is shown. S1 (tests for a later repeat and a warm-up-only record), S2 (Step 2 counts how much the old `latest` overstated) and S3 (the versions are the misses' forecasts', ranges recomputed today) taken. S4 (a shown range from an origin outside `_group_rows` when its other item is not ok) is covered by reading the dates off the shown ranges.
- Product lead: accept; asked that an empty `pooled_code_versions` be described (done in *Product impact*). No app change: nothing in `webapp/` reads `track_record` notes; the brief owes Q6's Spanish once this merges (brief.md: "its wording waits for #852").
- Explainer gaps: the latest date (now defined as a shown range's `made_on`), what a pair is, the empty case, the text when the list is empty (answered in Step 1). The others are terms defined in the cited files and #849's doc; left as references.

## PR review

dec.13.2026: gatekeeper GO on PR #856 (718 evaluation tests passed, ruff clean; 4 tests of the file fail on `main`, the firing test passes on both by design). Suggestions taken: the Results sentence on which tests fail on `main`, and the later-date test pins the whole params.

## Results

dec.13.2026, snapshot of dec.10.2026 (restored; 2,764 of 2,764 stored runs reproduce to the cent). The track record for each of the 8 companies on the 1st of every month, jan.2019 to dec.2026 (768 dates): the note fires on 94 (Walmart 75, Exxon 19, none elsewhere), the same rule as before. On 35 of them the pooled ranges read misses of forecasts made with a version the company's own rows do not carry (`2d4baef` on 19 dates, `c178da8` on 16); on the other 59 the pooled list adds nothing. The plan before review (the latest origin behind the rows) would have given a different pooled list on 8 of the 94 (analyst B1, S2). Tests: 4,130 passed, 10 skipped; `ruff check .` and `ruff format --check .` clean. Two of the three new tests fail on the old code, with the two extended ones (no `scope` or `pooled_code_versions` param, old text); the third passes on both, as it pins the unchanged firing rule.
