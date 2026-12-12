# Backlog #31: say when a simulation's average value is not the typical one

Status: merged (dec.12.2026) as v0.10.135, PR #842 (merge `0143242`). Branch `backlog-31-skewed-value`. From the M4 design review (analyst), PR #30, `docs/designs/m4-shock-model.md` review log.

## Problem

Value per share is convex in the discount rate: cutting the rate by a point adds more value than raising it by a point takes away. So a risk-premium shock with a wide downside (a rate that can fall a lot) gives a right-skewed spread of values, and the average of the samples sits above the middle one (p50). The average is the expected (probability-weighted) value, and that is right for expected-value reasoning, but a reader who takes it as the *typical* value then overstates what most samples give; the typical value is the middle one, p50.

Every simulation already stores the mean of each output beside p10, p50 and p90 (`simulation_outputs.mean`, `montecarlo.Band.mean`, `montecarlo.py:193`), but neither report shows it: the simulation report (`domains/analysis/sim_report.py:55`) and the pipeline report (`domains/orchestration/report.py:95-107`) show p10, p50 and p90 only. The issue asks for a flag when mean / p50 of value per share is above 1.5 or below 1 / 1.5.

**What the stored simulations show** (snapshot of dec.10.2026; `SELECT sim_id, p50, mean FROM simulation_outputs WHERE name = 'value_per_share'`: 118 simulations, every one with p50 above zero): the largest gap between the mean and p50 of value per share is 0.06% (`XOM_2023-10-11_1_sim1`). The AI's shocks are small and mostly on revenue growth, so on today's runs the note would never fire. It matters for hand-entered shocks (the `simulate --shocks` CSV) and for any later screen where a student enters a wide risk-premium range.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor (the step has a rule with a threshold in it). Exit: review recorded below.

**Step 1. The mean on show, and the note.**

- `montecarlo.skew_note(band: Band) -> str | None`, one home for the rule, used by both reports, on the `('value_per_share', SINGLE)` band (`simulation_outputs` row `value_per_share`, period `single`):
  - **Band above zero (p10 > 0):** fires when |mean − p50| ≥ `SKEW_GAP` × p50, `SKEW_GAP` = 0.10 (written as a product, not a ratio, so 110 against 100 fires exactly at the line). The sentence gives the gap as a percent of p50, (mean / p50 − 1), one decimal: "The average value per share (X) is N% above the middle value (p50, Y). Value rises faster when the discount rate falls than it drops when the rate rises, so a few samples far out pull the average up. p50 is the typical value; the average is the probability-weighted one." ("below" and "down" when the mean is lower.)
  - **Band reaching zero or below (p10 ≤ 0):** a percent of a middle near zero reads as nonsense (the analyst: Exxon 2021 runs have value per share as low as 3.80, `XOM_2021-04-01_2`, and shares are not floored, `financial_math.py:194-197`). Fires when |mean − p50| ≥ `SKEW_GAP` × (p90 − p10), and the sentence gives the two values in money without a percent: "The average value per share (X) is far from the middle value (p50, Y) on a range that reaches zero or below …" with the same two closing sentences.
  - Otherwise `None`. The gap compares two stored numbers for display, like the report's existing "p50 vs baseline" column (`sim_report.py:95`); it is not a model number and feeds nothing.
- The simulation report's summary line (`sim_report.py:55-56`) becomes "baseline B; with the shocks p10 … · p50 … · p90 … · mean … (USD)". Under **Warnings**, the note comes first as "- {note}" when it fires, then the rate-check lines as today; when the rate check is clean and the note fires, the rate line drops its leading "None." and becomes a bullet ("- No sample has a cost of equity at or below the risk-free rate …"). With no note, Warnings is unchanged.
- The pipeline report's "1. Value per share" table (`report.py:95-107`) adds a `Mean` column, empty on the Baseline row and on a variant whose `state.sim` entry is missing ("no shock"), and for each simulated variant in `sims` order a line "- {variant} simulation warning: {note}" before its rate warnings (`report.py:111-115`), reading the band with `load_bands` as the "2. Paths" section already does (`report.py:124`). `SimSummary` (pipeline state) is unchanged, so stored checkpoints still load.

Tests (in `tests/analysis/test_montecarlo.py` and `tests/orchestration/`):
- `skew_note` on hand-made bands: fires above at +10% and below at −10% (boundary included), silent at +9.99%; the sign word and the percent (one decimal) in the sentence; a band with p10 ≤ 0 (p50 at, near and below zero) fires at 10% of the band's width with money values and no percent, and is silent below it.
- A simulation with a wide risk-premium downside on `tests/analysis/test_montecarlo.py`'s `company` fixture (a risk-premium shock in basis points, its low at −200 bp, 0 and 0 over 20 quarters, 2,000 samples, seed 1: the average is 10.6% above p50; at −150 bp it is 7.3%, and −250 bp already hits the r ≤ g stop on 1 sample) shows the note in Warnings; the existing `RANGE` simulation shows the mean in the summary and no note. If no allowed shock on the fixture reaches 10%, the test edits the stored mean instead and the doc says so.
- The pipeline report shows the `Mean` column and the note for a skewed variant: an `UPDATE simulation_outputs SET mean = …` on a stored simulation in the existing report test's fixture is enough, since the report reads only stored rows.

Exit: `pytest -q`, `ruff check .`, `ruff format --check .` green; `python -m domains.analysis reproduce-sim --sim-id …` still passes on a stored simulation (no stored number moves). One commit: the rule and both reports are small and tested together.

## Why 10% and not 1.5

The issue's 1.5 means the average is half again the middle: a sample spread that far would be useless anyway, and the note would fire after the damage. 10% is a working rule, not a sourced line: it is the size of gap a reader of a value per share would act on (a price target 10% off is a different call), and on today's 118 stored simulations it fires on none (largest gap 0.06%), so it adds no noise. On stored bands it is reachable only near the r ≤ g stop (`montecarlo.py:75-81`): the widest stored band, `XOM_2021-11-15_1_sim2` (p10 6.62, p50 8.85, p90 11.03), has a gap of 0.03%. It is a safety rail. It is recorded as a working rule in the code next to `SKEW_GAP`, as backlog #84 asks for warning lines without a source. No source sets a line: Damodaran reports a simulation's mean and median side by side without one ("Probabilistic Approaches: Scenario Analysis, Decision Trees and Simulations", NYU Stern).

## Alternatives considered

- **A quantile skewness (Kelly's: (p90 + p10 − 2·p50) / (p90 − p10)).** Scale-free and works at p50 ≤ 0, but it says the band is lopsided, not that the *average* misleads, which is the reader's mistake the issue is about; and "Kelly skewness 0.3" teaches less than "the average is 12% above the middle".
- **Mean minus p50 over the band width.** Same objection, and a narrow band makes a tiny gap look large.
- **Store the note with the simulation.** Notes are written at simulation time and hashed into `reproduce-sim`'s checks (`montecarlo.py:381`); a report-time note needs no migration and applies to every stored simulation at once.
- **Show the mean on every period's row too.** The issue and the convexity argument are about value per share; quarter lines from revenue shocks are close to linear in the shock. Left out to keep the tables readable.

## Design review

dec.12.2026, explainer, analyst and professor; analyst and professor GO, no blockers.

- Professor and analyst: the Problem section called the average a misread "expected value"; the mean *is* the expected value. Accepted: reworded, and the note now says p50 is the typical value and the average the probability-weighted one (Damodaran; Weitzman 1998 on low rates dominating expected present value), and names the cause in one clause (convexity).
- Analyst: on Exxon 2021, value per share is small, so a percent of p50 can explode, and the note went silent when p50 ≤ 0 with a mean above zero. Accepted: a band reaching zero or below uses the gap against the band's width and says it in money.
- Analyst: record that 10% is reachable only near the r ≤ g stop. Accepted (Why 10%).
- Explainer: sixteen gaps. Answered in the plan: where the gap is computed (in `skew_note`), the formula and rounding, the band's row, the boundary as a product, the summary and Warnings text, how "no shock" rows are found, the warning line's order, the fixture, the reproduce check, one commit, and sources for #84 and the 118-simulation query. Not taken: a split into several commits (the change is one rule in two reports).
- Professor's idea (let a student widen the risk-premium range and watch the gap grow) is for the front-end team; it goes in the team-sync entry.

## PR review

dec.12.2026, gatekeeper GO on PR #842 (4,089 passed, 10 skipped; ruff clean; `reproduce-sim` OK on `XOM_2023-10-11_1_sim1`; no test removed or weakened). Its four non-blocking notes were taken in a second commit on the PR rather than filed: the line now includes a gap a hair under it in binary (3.30 against 3.00; a factor of 1 − 1e-9 on the line, `_AT_LINE`), with a test; tests for the skew note beside stored rate warnings and beside the "Not checked" line, and for p10 exactly zero taking the width rule; the pipeline report reads each variant's band once.

## Files to change

- `domains/analysis/montecarlo.py` (`SKEW_GAP`, `skew_note`)
- `domains/analysis/sim_report.py` (summary mean, Warnings)
- `domains/orchestration/report.py` (Mean column, warning line)
- `tests/analysis/test_montecarlo.py`, `tests/orchestration/` (report test)
- this doc, then `docs/versions.md`, `docs/team-sync.md` and the issue on merge

## Product impact

None for the brief's questions today: no call the app reads changes (`domains/orchestration/simulations.py`'s list is untouched), and both reports are Markdown files the app does not show. If the app later shows a simulation's value range (brief Q7 in `docs/product/brief.md`, an event's effect), it should show p50 as the typical value and can ask for `skew_note`'s rule as a coded note; that would be a `front-end` issue, not this item.
