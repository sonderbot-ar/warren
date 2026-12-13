# Backlog #852: the track record's code-version note says whose forecasts it covers

Status: in progress (dec.13.2026). Branch `backlog-852-record-code-scope`. From the #849 design review (analyst, suggestion 2).

## Problem

`track_record` (`domains/evaluation/track_record.py`, around line 772) adds the note `code_differs` when the company's past forecasts behind the record's rows were made with more than one code version (`record_code_versions`, the origins in `_group_rows`, since v0.10.138). Its text says "the past forecasts were made with more than one code version". But the record also shows, on every row, the pooled p10–p90 range that forecast had (`rows_for` through `_range_index(scored, ticker)`), and each of those ranges was built from every company's misses known on the forecast's own date (`run_ranges.scored_origin_rows` → `ranges.subject_rows` → `ranges.known(..., on=subject.as_of)`). Those other companies' forecasts can carry code versions the note never names. A student reading "the past forecasts" can take the note to cover the ranges too.

The issue's second point (`run_ranges`'s `code_differs` and `choices_differ` read every horizon and pool in `known`, an upper bound when a horizon or pool builds no range) is already said in `run_ranges.known_origin_ids`'s docstring and in #849's design (Step 1); this item does not change it.

## Plan

**Step 0. This doc and its review.** Explainer and analyst (a provenance note: no method, firing rule or number changes, so the professor is not needed, as for #849); the product lead on *Product impact*. Exit: review recorded below.

**Step 1. The note names its scope and the pooled ranges' versions.**
- New helper `record_origin_ids(conn, ticker, on)`: the origin ids behind the rows (what `record_code_versions` reads today), with the latest of their dates (`forecast_origins.as_of`). `record_code_versions` keeps its result.
- New helper `pooled_code_versions(conn, pairs, latest)`: the code versions of the origins behind every pair filed on or before `latest` (`run_ranges.code_versions(conn, [p for p in pairs if p.filed_at <= latest])`). A row's pooled range was built from the pairs filed by its own origin's date, so the union over the rows is exactly the pairs filed by the latest of those dates; like #849's set it is an upper bound across horizons and pools that draw no range. The company pool and the scaled pool read subsets of it.
- When the note fires (unchanged rule: the company's rows carry more than one version), its params become `{"origins_code_versions": [...], "scope": "company", "pooled_code_versions": [...]}`: `origins_code_versions` as today; `scope` always `"company"` (the list is the company's own forecasts behind the rows); `pooled_code_versions` sorted, possibly empty only if no pair is filed by then (then the rows' ranges are all `no_history`). Text: "the company's past forecasts behind these rows were made with more than one code version: A, B; their pooled ranges were built from every company's past misses, made with A, B, C".
- `run_ranges`'s `code_differs` is not touched (it already compares with every company's origins behind `known`).

Tests (`tests/evaluation/test_track_record.py`): the two existing `code_differs` tests assert the new params (their `origins_code_versions` unchanged); new: another company's origin whose miss is filed by the company's latest row date shows in `pooled_code_versions` and not in `origins_code_versions`; one filed after that date (but before the record's date) does not; the note still does not fire when the company has one version and another company a second (firing unchanged); the text names "the company's" and the pooled list.
Exit: tests green; `pytest -q`, `ruff check .`, `ruff format --check .` clean.

**Step 2. Real data.** On the restored snapshot, for every company on the 1st of every month from jan.2019 to dec.2026 where the note fires: the two lists side by side, counted (how many dates have a pooled list longer than the company's, and which versions it adds). Firing counts must equal v0.10.138's (#849 Results). Exit: counts in Results.

## Alternatives considered

- **Text only.** Says the scope but leaves the app no way to show which versions built the ranges; the param costs one query.
- **Fire also when only the pooled ranges mix versions.** Changes when the note appears (on most dates, since the pool spans eight companies rebuilt at different times), which is a product choice beyond this issue; the product lead can ask for it in a `front-end` issue. The new param lets the app see it either way when the note fires.
- **Rename the code to `company_code_differs`.** Breaks the app's catalogue for a wording fix; a `scope` param does the job.

## Files to change

`domains/evaluation/track_record.py`, `tests/evaluation/test_track_record.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.

## Product impact

Serves Q6 (how has Warren done on this company) in `docs/product/brief.md`. On `TrackRecord.notes`, `code_differs` gains two params, `scope` (`"company"`) and `pooled_code_versions` (sorted list of code versions), and its English fallback text changes; nothing renamed or removed, and it fires exactly when it did. `RunRanges.notes`' `code_differs` is unchanged. The brief has Spanish only for the range note (Q5); if the app shows the track record's note, it should say it covers the company's own past forecasts, and may say the ranges also read other companies' forecasts. No version string is shown to students (brief, Q5).

## Design review

## PR review

## Results
