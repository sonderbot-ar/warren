# Backlog #93: a simulation's reproduce check reads its rate warnings too

Status: merged (dec.16.2026) as v0.10.153, PR #903, merge `2f1f7c1`. Branch `backlog-93-sim-rate-lines`. From the gatekeeper's and analyst's review of PR #92 (backlog #90, v0.5.5).

## Problem

Since v0.5.5 every stored simulation keeps, in `simulations.notes`, the band note and then either one line per failing rate check or the clean line (`domains/analysis/montecarlo.py`, `save_simulation`: `BAND_NOTE`, `rate_warnings`, `RATES_CLEAN`). Those lines reach the owner and a student: the simulation report's *Warnings* (`sim_report._warnings`), the pipeline report (`domains/orchestration/report.py`) and the `simulate` command.

1. **Reproduce ignores them.** `reproduce_simulation` re-runs `simulate`, which calls `simulate_checked` and throws its warnings away; it compares the shocks' hash and the bands only. A change to the checks that leaves every band alone (a dropped check, a new floor, a count off by one) passes every reproduce check while the stored warnings and today's code disagree.
2. **A sample exactly on the floor can go uncounted.** `rate_warnings` tests `rate <= floor`. A risk-premium shift of exactly −β × ERP should put the cost of equity exactly on the risk-free rate, but `(rf + β·ERP) + shift` can land a few units of rounding above `rf` and be missed: with rf 4%, β 1.0 and ERP 6.5%, a −650 bp shift lands 7 × 10⁻¹⁸ above. With continuous draws this has no practical effect; the check should still say what it means.

Neither changes a number: no band, value or stored row moves.

## Plan

**Step 0. This doc and its review.** Explainer and analyst (a small change to a reproduce check and a comparison; the professor has no method to judge). Exit: review recorded below.

**Step 1. Reproduce compares the stored rate-check lines (`domains/analysis/montecarlo.py`, `domains/analysis/__main__.py`).**

1. One function builds the notes text, `simulation_notes(warnings) -> str` (`BAND_NOTE`, then the warnings or `RATES_CLEAN`, joined by newlines), used by `save_simulation` and by reproduce, so the two can't drift.
2. `reproduce_simulation` calls `simulate_checked` and, when the stored notes hold a rate-check part (any non-empty line after the first), compares the stored text with today's. If they differ it adds one mismatch per line that is only in the stored text (`rate check stored: <line>`) and per line only in today's (`rate check now: <line>`), so the message says what moved.
   The whole text is compared in order, the band note included (it is the first line both write); a line repeated or moved, with no line missing on either side, gives the single mismatch `rate check: the stored note lines are in another order or repeated`. A clean line against a warning is the same rule: the clean line is only on one side, the warning only on the other.
3. A simulation stored before v0.5.5 holds the band note alone (or no notes): it has nothing to compare (no non-empty line after the first non-empty one, or `NULL`; the same rule `sim_report._warnings` uses for "Not checked"), and reproduce says so instead of failing, even if today's code would warn on it: it never stored an answer to disagree with. `SimReproduction` gains `rates_checked: bool` (default `True`, so other constructors are unchanged). `reproduce-sim` prints `rate check not stored (simulated before v0.5.5): numbers only` under the OK line when it is `False`.
4. **A what-if child simulated before backlog #212** (v0.9.26, nov.06.2026; a run whose WACC is set directly) may hold a cost-of-equity line that today's code no longer writes (`rate_warnings`, the `checks = checks[1:]` branch). It now fails with `rate check stored: …` and nothing under `rate check now`. That is a real change of the check, and the failure is the intended answer; no stored simulation on the dec.10 snapshot is on a what-if child, so none fails today.
5. The other callers read `.ok` and get the stricter check. `python main.py reproduce` (`domains/orchestration/__main__.py`) printed only OK or MISMATCH for a simulation; it now prints each mismatch under the line, as `reproduce-sim` does. `backtest_batch` already carries every mismatch, and `orchestration/simulations.py` (the app's list) already passes `mismatches`; neither gains `rates_checked`: every batch and pipeline simulation was stored after v0.5.5, and a new field on the app's list is a product change nobody has asked for.

Tests (`tests/analysis/test_montecarlo.py`; `simulation_notes` lives in `montecarlo.py`): a stored simulation with warnings and a clean one reproduce, with `rates_checked`; an edited warning line (a count changed by hand) fails with both the stored and today's line named and no band mismatch; a clean line edited to a warning fails the same way; notes set to the band note alone, and to `NULL`, reproduce OK with `rates_checked` false; the command prints the "not stored" line; a what-if child's stored cost-of-equity line (written by hand, as before #212) fails with `rate check stored:` only; `python main.py reproduce` prints a simulation's mismatches; `save_simulation` stores exactly `simulation_notes(...)`.

**Step 2. Count a sample exactly on the floor (`domains/analysis/montecarlo.py`).**

`rate_warnings` compares `rate <= floor + RATE_TOLERANCE`, with `RATE_TOLERANCE = 1e-12` (a hundred-millionth of a basis point): far above the rounding of a rate near 10% (about 10⁻¹⁷), far below any rate a student or a shock can name (Warren's shock unit is one basis point, 10⁻⁴). The constant is named and explained beside the check. The run-stopping check in `_check_samples` (Y5's rate at or below terminal growth) is left alone: it stops a run, and loosening or tightening it is another question (see Alternatives).

`no_premium` (the run's own β × ERP at or below zero) stays exact: it picks only which advice the line gives, and β and ERP are stored inputs, not sums of a shift.

Step 1 lands before Step 2 (its own commit), so if any stored simulation had a sample within 10⁻¹² of a floor, Step 2 would show up as a reproduce mismatch rather than pass unseen.

Tests: with rf 4%, β 1.0, ERP 6.5% and a −650 bp shift for every sample, today's `<=` misses every sample (the test computes `costs_of_equity(...) <= rf` itself to show the miss) and `rate_warnings` now counts all of them; a shift of −649 bp (one basis point short) still counts none; a rate exactly at zero and one 10⁻¹⁸ above zero both count in the discount-rate check.

Exit: `reproduce-sim` fails when a stored rate-check line differs from what today's code says, and every stored simulation on the real database still reproduces (or says its rate check was not stored).

## Alternatives considered

- **Compare counts, not text.** Parse each line's count and periods and compare those, so a wording change alone passes. Rejected: the text is what the reports show, and a wording change to a stored warning is a change the owner should see; v0.5.5's wording has not changed since it merged (`git log -L` on `rate_warnings`: the only later change, v0.9.26's backlog #212, drops the cost-of-equity check on runs whose WACC is set directly).
- **Store the warnings as codes (a JSON column) and compare those.** Cleaner for the app, but a migration and a backfill for a field nothing in the app reads yet; it can follow if a screen shows simulation warnings.
- **A relative tolerance, or `math.isclose`.** The floors are the risk-free rate (a few percent) and zero; an absolute tolerance works at zero, where a relative one does not.
- **The same tolerance on the Y5 rate versus terminal growth.** That check refuses the whole simulation, because the perpetuity only converges above growth; a sample a hair above growth is a valid, huge value. Changing which samples stop a run is a rule change, not a counting fix, so it stays as it is.

## Files to change

`domains/analysis/montecarlo.py`, `domains/analysis/__main__.py`, `domains/orchestration/__main__.py`, `tests/analysis/test_montecarlo.py`, `tests/orchestration/` (the reproduce printout), this doc; on merge `docs/versions.md`, `docs/team-sync.md`.

## Product impact

None today. No call, field, code, text or number the app reads changes: the app does not show simulation warnings yet (`docs/product/brief.md` Q5, the forecast's shocked range, reads the bands). A stored simulation whose warnings no longer match today's code now fails its reproduce check, so a screen that later shows those warnings can trust them. `SimReproduction` gains `rates_checked`.

## Review

dec.16.2026, Step 0.

- **Analyst: GO with changes**, no blocker. Replayed all 118 stored simulations on the dec.10 snapshot, read-only: every stored notes text equals today's, none `NULL`, none before v0.5.5, none on a what-if child. Taken: the pre-#212 what-if child as an expected mismatch, with a test (Step 1 item 4); the pipeline's reproduce printout now shows mismatches (item 5); why `no_premium` stays exact, and Step 1 before Step 2. Not taken: `rates_checked` on the batch and the app's list (item 5 says why).
- **Explainer:** 12 points. Fixed: the tolerance's unit (a hundred-millionth of a basis point, not a millionth); what is compared and in what order; how a pre-v0.5.5 simulation is detected and that it never fails; where `simulation_notes` lives; how the raw comparison is shown; the brief named. Points 2 and 3 are the analyst's #212 case and the Step 1-before-Step 2 order. Point 11 (the report and command claims) checked: `orchestration/report.py` lines 114–118 and `analysis/__main__.py` `cmd_simulate` print the stored lines.

## Gatekeeper

dec.16.2026: NO-GO on one doc line (it said a repeated line is named; the code gives the "another order or repeated" mismatch). Fixed in the doc, with a test for a repeated line. Follow-up taken: `_rate_lines_stored` now drops empty lines before skipping the band note, as `sim_report._warnings` does, so the two agree on every shape. Noted: `python main.py reproduce` gives no "not stored" line for a pipeline simulation; none predates v0.5.5.

## Results

dec.16.2026.

- Tests: 15 new in `tests/analysis/test_montecarlo.py` (Step 1: notes built once, clean and warned simulations reproduce, an edited count, a clean line where today warns, a reorder, three pre-v0.5.5 shapes, the command's "not stored" line, a pre-#212 what-if child; Step 2: −650 bp on rf 4%, β 1.0, ERP 6.5% lands about 10⁻¹⁷ above rf and is now counted, −649 bp is not, a discount rate of 0 and 10⁻¹⁸ count), 1 new and 1 stronger in `tests/orchestration/test_cli.py`. Full suite: 4,333 passed, 10 skipped.
- Real data (the dec.10 snapshot): all 118 stored simulations reproduce with their rate-check lines compared, after both steps (`rates_checked` true on all 118; none stored before v0.5.5, none on a what-if child). No stored sample sits within 10⁻¹² of a floor.
