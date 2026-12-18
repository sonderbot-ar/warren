# Backlog #862: range cells built by name, and one count of calendar quarters

Items 1 and 2 of #862 (from the PR #860 gatekeeper, backlog #845). Item 3, a Kupiec / Christoffersen frame for every verdict, changes every verdict and needs its own design; it stays open on #862.

## Problem

1. `track_record.range_cell` builds its `RangeCell` (27 fields) from positional arguments (`domains/evaluation/track_record.py`, the `return RangeCell(...)` in `range_cell`). #845 had to pad the non-scaled case with `(None,) * 4` so `bound` landed in its slot. A new field added in the middle of the dataclass would shift every later value one slot without an error, as long as the types happen to fit. `run_ranges.coverage_cells` builds its `Cell` (25 fields) the same way.
2. A judged cell's `n_clusters` (the calendar quarters the bootstrap resamples) and the `k` of its edge read (`ranges_report.edge_read`, shown to the student as "the N calendar quarters" in the `all_or_none` and `surer_than_perfect` notes) are counted in two places. They agree today, but nothing pins it. In `run_ranges.coverage_cells` they could even drift: `n_clusters` and `n_quarters` count every row passed in, while `edge_read` and the cover count only scored rows. Every row `scored_origin_rows` returns is scored, so no stored number differs, but `coverage_cells` is public and does not say it needs scored rows.

## Plan

**Step 0.** This doc.

**Step 1. Build both cells by name.** `range_cell` and `coverage_cells` pass every field as a keyword; the scaled-only tuple becomes a dict of the four names (`_fallback_fields` returns it), so no padding is needed. Test (`tests/evaluation/test_cells_by_name.py`): an AST scan of `track_record.py` and `run_ranges.py` fails on any `RangeCell(...)` or `Cell(...)` call with a positional argument or a `*` spread; the existing track record and run ranges tests (unchanged) show every value still lands where it did. Exit: the scan passes, the suite is green.

**Step 2. One count of calendar quarters.** A new `ranges_report.n_clusters(rows)` (the scored rows' distinct calendar quarters, `len(_clusters(rows))`; a scored row is one with `status == "ok"`, `ranges_report.scored`) is what `edge_read`, `range_cell` and `coverage_cells` use. `coverage_cells` keeps only scored rows once per item (`rs = RR.scored(...)`), so `n_quarters`, `n_fallback`, the basis-change count (whose `is_inside` reads `actual`, absent on an unscored row) and `by_horizon` all count the same rows as the cover; the width stays on every row, as now. `n_quarters` stays distinct `(ticker, period)` in `coverage_cells` and distinct `period` in `range_cell`: the first can cover every company, the second covers one, so the two are not one helper. Tests: on both cells (`test_cluster_count.py`), for an all-inside, an all-outside and a surer-than-perfect cell, `edge_read(...).k == cell.n_clusters` and the note's `n_calendar_quarters` equals it; for an unjudged cell (fewer than 12 scored quarters, `few_scored`) there is no edge note and `n_clusters` still equals `n_clusters(rows)`; a `coverage_cells` call with unscored rows mixed in (a calendar quarter with only an unscored row, one carrying a flagged basis change) gives the same cell, field for field (`n`, `n_quarters`, `n_clusters`, `n_fallback`, `basis_changes`, interval, notes), as without them. The existing tests in `tests/evaluation/test_track_record*.py` and `test_run_ranges*.py` stay unchanged. Exit: tests green; `reproduce --all` on the restored snapshot unchanged; no stored or shown number changes.

**Result (dec.18.2026).** ruff, ruff format and `mypy` (113 files) clean; 4,485 passed and 10 skipped locally; gatekeeper GO, its two notes (the field counts here, a docstring on the width) taken (13 new in `test_cluster_count.py`, 3 in `test_cells_by_name.py`); the unscored-rows test raised `TypeError` in `is_inside` on the old `coverage_cells`. On the snapshot of dec.10.2026, `reproduce --all` gives 2,764 of 2,764 runs reproduced to the cent, and the track record of all eight companies (as of 2026-11-02, scaled on) and `run_ranges` of six recent runs (scaled on) are byte-for-byte the same JSON on `main` and on this branch.

## Design review (dec.18.2026)

- **Explainer:** 13 places it had to guess; fixed the ones that changed the plan (`n_clusters` is new, what "scored" means, the unjudged cell's expectation, the test files). Kept the issue numbers: they link the history.
- **Analyst: GO.** No production caller passes unscored rows (`run_ranges.py` feeds `scored_origin_rows`, which keeps `status == "ok"` only; `webapp/` never builds a cell), so no number changes. Accepted both suggestions: `n_fallback` and the basis-change count also ran on every row (and `is_inside` would fail on an unscored flagged row), so Step 2 filters once; and the doc now says why the two `n_quarters` differ.
- **Professor:** not run; no method changes, only how cells are built and counted.

## Alternatives considered

- **Keep the edge read's `k` on the cell** and assert in code. A runtime assert would fire in a student's request; a test pins it without a new failure mode on the screen.
- **Make `RangeCell` keyword-only (`kw_only=True`).** Stronger, since Python then refuses a positional call anywhere, but `Cell` and `RangeCell` are also built in tests and by `asdict` round trips elsewhere; the scan covers the two builders that matter without touching other callers. Can follow if a third builder appears.
- **Leave `coverage_cells` counting all rows** and document that it takes scored rows. A comment does not stop a caller; counting on scored rows matches the cover and costs nothing.

## Files

`domains/evaluation/track_record.py`, `domains/evaluation/run_ranges.py`, `domains/evaluation/ranges_report.py`, `tests/evaluation/test_cells_by_name.py`, `tests/evaluation/test_cluster_count.py`, this doc.

## Product impact

None. No field, code, text or number the app reads changes: the cells keep the same fields in the same order, and every row the app's calls pass is already scored. The notes' "N calendar quarters" and the cell's `n_clusters` are now pinned to be the same number, which the answer screen (#861) already assumes.
