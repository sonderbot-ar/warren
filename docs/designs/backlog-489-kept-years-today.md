# Backlog #489: say when an older run's tax years are not the ones today's rule keeps

Issue: https://github.com/sonderbot-ar/warren/issues/489 (from the analyst's review of #477 item 3, PR #488) · Branch `backlog-489-kept-years-today` · Version v0.10.165 when merged.

## Problem

Since #393 (a loss year left out) and #400 (a year whose own rate is outside 0%–50% left out), the effective tax rate reads only the window's *kept* years. Runs stored before those rules pooled every year of the window. A stored run keeps its own rows, so it reproduces to the cent; but the inputs behind its answer (`inputs_behind`, the tax chart) mark the run's three years as used and draw the reference line through them, and the line equals the run's row. Nothing says that today's rule, on the very same figures, would have left a year out and given another rate:

- `XOM_2019-08-19_1` pools FY2016–FY2018 to 13.8%; today's rule keeps FY2018 only, 30.8% (`XOM_2019-08-19_2`).
- `CAT_2019-10-23_1` pools to 43.4%; today 21.7%.

`run_read_differently` does not fire: the run read each year's figures the same as today. The difference is the *rule* that picks years, not a reading. So the chart looks checked while the rate it explains is one Warren no longer computes.

## What changes

All additive; no stored row, run or number changes, and nothing is renamed or removed.

1. **A new note on the tax cells, `kept_years_differ_today`.** In `inputs_behind`, for the `tax_rate` and `debt_tax_rate` cells (each decided on its own rows), when every row of the cell is an effective rate from history (`years_sum_ratio` or `years_sum_ratio_kept_years`), apply today's rule to **the run's own stored figures** and compare the years it keeps with the years the run used. The window is the three fiscal years the row's derived source names (kept or not, `inputs._used` with the plain method); the figures are the run's `history:pretax`, `history:tax` and `history:revenue` rows for those years, read by period (outside the statutory branch the tax sources name tax and pretax only). The run's years are the rows' `used`: the window on a run stored before #393, the kept years of its own stored note on a run stored between #393 and #400. When they differ, the cell carries the note, first among the cell's notes (on the tax cells `run_read_differently` sits on the chart's points, not on the cell, so the two never compete for first place). Params:
   - `period`: the window, e.g. `FY2016-FY2018`, as in the other tax notes.
   - `run_years`: the years the run pooled; `run_value`: the run's row (the rate its answer is computed with).
   - `today_method`: `years_sum_ratio`, `years_sum_ratio_kept_years` or `statutory_tax_rate`; `today_years`: the years today's rule keeps (empty when statutory).
   - `loss_years`; `outside_years` (only those today's rule leaves out) with `outside_rates` (each year's own rate), `low` and `high` (`TAX_RATE_BOUNDS`).
   - `today_rate`: Σ tax ÷ Σ pretax over `today_years` (`fm.pooled_ratio`) before the clip; `today_value`: the same held to the bounds; `today_clipped`.
   - Statutory only: `pretax_sum`, `revenue_sum`, `pretax_margin`, `floor`, and the law row (`jurisdiction`, `law`, `enacted_on`, `applies_from`, `source`), as `tax_rate_statutory` carries them; `today_rate` and `today_value` are the law's rate (`statutory_rate(TAX_JURISDICTION, as_of)`, the engine's own lookup).
   - `today_run_id`: the newest other baseline of the same company and date (not a what-if) whose tax rate equals `today_value` to 1e-9 relative, so the app can offer it; null when there is none.
2. **One shared rule.** The years are chosen by `math_engine.tax_years` itself, and the statutory switch (`pretax_sum <= PRETAX_MARGIN_FLOOR * revenue_sum`) moves into `math_engine.uses_statutory_tax(pretax_sum, revenue_sum) -> bool`, which both the engine and the note call, so the note can never disagree with what a fresh run does.
3. **Not on:** a statutory run (it read no years; the floor rule has not changed since it was added in #385), a cell with an owner's or a what-if value on any row (`owner_choice`; a what-if on `tax_rate` leaves `debt_tax_rate`'s note in place), a run whose window is missing a stored figure (no note rather than a guess). A fresh run never gets the note, by construction (same rule, same figures).

Using the run's own figures, not today's reading, keeps the two notes apart: `run_read_differently` says a figure was read differently; `kept_years_differ_today` says the same figures would be pooled differently. Both can appear on one cell.

## Plan

**Step 0. This doc and its review.** Explainer, analyst, professor, and the product lead on *Product impact*. Exit: objections answered.

**Step 1. `math_engine.uses_statutory_tax`.** The engine's tax block calls it instead of its inline floor test; behaviour unchanged. Tests: the floor's edges (`tests/analysis/test_kept_years_today.py`); the existing loss-year, outside-year and statutory tests unchanged. Exit: tests green.

**Step 2. The note.** `inputs.py`. Tests, on the synthetic company:
- a fresh run with a loss year (kept years) gets no note, nor does a fresh run with none;
- a run made to look older (its tax rows set to the all-years pooled rate and its kept-years note removed from `run_notes`, as a pre-#393 run stored them) gets the note first on both tax cells, with `run_years` all three years, `today_years` the two kept, `today_method` `years_sum_ratio_kept_years`, `loss_years` the loss year, `run_value` the row and `today_value` equal to the fresh run's row to 1e-12 (the synthetic company's sums are exact; the real check uses 1e-9 relative, as `run_read_differently` does); `today_run_id` null, then the id of a second run made afterwards, which itself gets no note;
- the same with an outside year (#400) names it in `outside_years` with its rate and the bounds;
- a run stored between #393 and #400 (a loss-year note keeping FY2017–FY2018, FY2017 outside the bounds) reads `run_years` from its own note, and today keeps FY2018 alone;
- a window today's rule would put on the statutory rate gives `today_method` `statutory_tax_rate`, empty `today_years` and the law's rate;
- a what-if that sets the tax rate gets no note on `tax_rate` and keeps it on `debt_tax_rate`; a run with a missing history row gets no note.
Exit: tests green; ruff, format, mypy clean.

**Step 3. Real check.** On the restored snapshot (dec.10.2026), `inputs_behind` on every stored baseline, asking for a quarter's NOPAT and the WACC (they reach both tax cells): count the runs that get the note, by company (the analyst's independent count is 192: XOM 74, MSFT 33, CAT 29, JNJ 28, KO 28); check `XOM_2019-08-19_1` (13.8% → 30.8%, FY2018) and `CAT_2019-10-23_1` (43.4% → 21.7%) against the issue; every noted run has a `today_run_id` (the newest fresh run of its date, often `_3`), and no run named as `today_run_id` gets the note itself. Exit: as stated, recorded in Results.

## Alternatives considered

- **Compare with today's reading of the figures** (the chart's points) rather than the run's stored figures. Rejected: it mixes two causes (a refiled figure and a rule change) that already have one note each, and a student could not tell which moved the rate.
- **Leave the fresh run to the app's newest-run pick.** Rejected after the product lead's review: that pick breaks after the next rules change until fresh runs are made again, so the note names the run (`today_run_id`).
- **Recompute old runs under today's rule.** Rejected: stored runs must reproduce to the cent (standing invariant).

## Files

`domains/analysis/math_engine.py`, `domains/analysis/inputs.py`, `tests/analysis/test_kept_years_today.py`, `docs/product/brief.md` (the code and its params only; the Spanish is the front-end team's), `docs/team-sync.md`, `docs/versions.md`, this doc.

## Product impact

Serves brief Q3, Q5 and Q8 and every *Estimación* card that shows the tax-rate chart, on an older run (picked by id: a link from the track record, or two runs side by side). Adds one cell note code, `kept_years_differ_today`, with the params above, on `tax_rate` and `debt_tax_rate`; the app words it from the params (Spanish owed by the front-end team) and can offer the run under today's rules (`today_run_id`). On the snapshot it shows on about 7% of stored runs (Exxon, Microsoft, Caterpillar, Johnson & Johnson and Coca-Cola runs made before nov.14; none for Apple, P&G or Walmart). On the default screen (the newest run, read under today's rules) it never shows. Nothing renamed or removed; no other field, code, text or number changes.

## Results (dec.19.2026)

Restored snapshot of dec.10.2026 (schema 29 after migrations). `inputs_behind` on all 2,764 stored baselines, asking for the first quarter's NOPAT and the WACC (27.6 minutes on 8 processes; none refused):

- **192 runs get the note, on both tax cells:** Exxon 74, Microsoft 33, Caterpillar 29, Johnson & Johnson 28, Coca-Cola 28; Apple, P&G and Walmart none. The same 192, by company, as the analyst's independent count at design time.
- All 192 are runs stored before #393; today's rule keeps fewer years on each (`years_sum_ratio_kept_years`): 148 leave a one-off year out, 44 a loss year; none switches to the statutory rate, none is clipped. The run's rate and today's differ by 14.1 points at the median, 26.3 at most.
- `XOM_2019-08-19_1`: 13.81% → 30.80% (FY2018), offers `XOM_2019-08-19_3`. `CAT_2019-10-23_1`: 43.42% → 21.71% (FY2018), offers `CAT_2019-10-23_3`. As the issue says.
- Every noted run has a `today_run_id`; none of the runs offered gets the note itself.
- Checks: ruff, ruff format, mypy (114 files) clean; 4,515 passed, 10 skipped locally; CI green. Gatekeeper's two notes taken (a missing row returns no note instead of a `KeyError`; a comment on why `debt_tax_rate` stands for the run's rate).

## Design review (dec.19.2026)

- **Explainer:** 13 places it had to guess; fixed the ones that changed the plan: the window and how it is recovered, the pooled formula, the statutory lookup, where the clip happens, the shared function's signature, per-row vs per-cell for a what-if, the tolerances, the Step 3 scope. The app's pick among several fresh runs is now `today_run_id`.
- **Analyst: GO.** Checked on the dec.10 snapshot read-only: `XOM_2019-08-19_1` 0.138065 → 0.307951 (FY2016 −5.1% and FY2017 −6.3% outside the bounds), `CAT_2019-10-23_1` 0.434194 → 0.217080 (FY2016 138%, FY2017 81.8%), both equal to today's runs. Across 2,764 runs, 192 would get the note, all made before #393, none missing a figure, none switching to the statutory rate, each matching its date's newest fresh run. All five suggestions taken: compare with the newest fresh run, not `_2`; a test for a run made between #393 and #400; a what-if on `tax_rate` alone; the counts in Results and team-sync; `history:revenue` read by period.
- **Professor:** not run; no method changes (the rule is #393's and #400's, already reviewed); the note only applies it to old figures.
- **Front-end lead: NO-GO on params, all five blockers taken:** `period`; `outside_rates`, `low`, `high`; `today_rate` before the clip; the statutory law and margin params; the order of first notes stated. Also taken: `today_run_id`, Q5 in place of Q4, and the brief edit limited to the code entry.
