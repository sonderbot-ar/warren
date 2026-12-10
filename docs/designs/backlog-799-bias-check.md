# Backlog #799 item 1: would correcting the forecast's recent one-way misses have helped?

Issue: https://github.com/sonderbot-ar/warren/issues/799 · Branch `backlog-799-bias-check` · Follows v0.10.118 (`docs/designs/backlog-785-streak.md`) and v0.10.119 (`docs/designs/backlog-799-streak-why.md`).

## Problem

v0.10.118 found that Warren's quarter-ahead misses persist: a streak of four or more one-way quarter-1 misses is on in 46% of company-months for revenue and 39% for EBIT, and Apple's forecast sat above reported revenue for ten quarters running. The textbook response is a tracking signal (Brown 1959; Trigg 1964) that flags a forecast whose errors have stopped averaging out, or a bias correction that shifts the forecast by its own recent average miss.

Either would change the forecasts or the ranges Warren shows, and changing the baseline is a decision for the owner (Structure Guide Decision 4: the deterministic engine; Decision 7: the evaluation that judges it). So this item does not build either. It measures, on the misses Warren already stores, whether a simple correction **would have** lowered the error, with the test fixed here before any result is seen. If it would, the Results say so and a decision card goes to the owner with the evidence. If not, the idea is closed with its numbers.

Information only: no rule, forecast, range, stored row, note or shown number changes.

## The question, fixed before results

**The correction.** For a company, an item and an origin date D, the company's *usable history* is its reported quarters, oldest to newest, each with one quarter-1 miss: the median of the stored horizon-1 misses (`baseline_errors`, status `ok`) of that quarter whose actual was filed on or before D, exactly as `streak.streak` reads them. A quarter is left out of the history when a change-of-basis flag on it is public by D (`run_ranges.basis_flag_dates`, the flag's own date, as `streak` reads flags). The correction is

> b(D) = the mean of the newest four usable quarters' misses (a fiscal year; the same four-quarter line as the streak).

With fewer than four usable quarters, or when the company's coverage has ended by D (`universe.coverage_ends`), there is no correction and the row is left out of the test (counted by reason).

**The corrected miss.** The stored miss is `e` (revenue: ln(actual / forecast); EBIT: margin points, (actual − forecast) / actual revenue). The corrected forecast moves by b in the miss's own unit, so its miss is `e − b`. For revenue that is exactly the forecast multiplied by exp(b). For EBIT it is the forecast EBIT plus b × the actual revenue: a shift of b margin points measured against the revenue that was reported. That uses the reported revenue only to put the shift in the miss's unit, the way every range in M9 does; read it as "would moving the margin forecast by b points have helped", not as a forecast that could have been made exactly that way.

**Scored rows.** Stored misses with status `ok`, origin dates from 2021-01-01 (`ranges.ROLLING_FROM`, M9's warm-up), forecast origin `ok`, and no change-of-basis flag on the scored quarter as of the newest filing (a change of basis is not a miss, as the track record treats it). Each origin's correction uses only quarters filed by the origin's own date, so it never sees the quarter it is scored on.

**The measure.** Skill = 1 − Σ|e − b| / Σ|e| over the rows: the share of the mean absolute miss the correction removes (positive is better). A 90% interval from a cluster bootstrap by the calendar quarter of the scored quarter's period end (`ranges_report.calendar_quarter`; `backtest.BOOTSTRAP_DRAWS` 10,000 draws, `BOOTSTRAP_SEED`), each draw summing numerator and denominator over the resampled quarters. The cluster count is reported: with about 23 quarters a percentile cluster bootstrap tends to be too narrow (Cameron, Gelbach & Miller 2008), so the interval is a guide.

**The verdict, one per item, judged on horizon 1 only** (the forecast made one quarter ahead: the horizon the history itself is built from, and the least overlapped reading). **"The correction would have helped"** when the horizon-1 skill and the lower end of its interval are both above zero. No other reading is judged; no rule is tuned after results.

**Also reported, not judged:**

- Skill at horizons 2, 3, 4 and all together (the same b applied to every horizon of the origin).
- Per company (200 draws), and without Apple (the case that prompted the streak work).
- **Persistence.** The least-squares slope of `e` on `b` at horizon 1 (with an intercept), with its bootstrap interval. A slope near 1 means the past year's average miss carries over in full; near 0, not at all; between, a part (the correction should then be shrunk, and the full correction overshoots).
- **The tracking signal.** Trigg's signal on the usable history: smoothed miss over smoothed absolute miss, both exponentially smoothed with α = 0.2 from the oldest usable quarter, so the signal runs from −1 to +1. A gated correction applies b only when |signal| ≥ 0.5 (Trigg 1964's usual alarm region for α near 0.2) and 0 otherwise; its horizon-1 skill and the share of rows it fires on.
- Rows per group, and the rows left out by reason (`short_history`, `coverage_ended`, `basis_change`).

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor. Exit: review recorded below.

**Step 1. The measures** (`domains/evaluation/bias_check.py`: `history`, `correction`, `trigg`, `scored_rows`, `skill_draws`, `slope`, `run_check`, `render`; `python -m domains.evaluation ranges bias-check [--out FILE]`). Reuses `streak.h1_rows`, `run_ranges.basis_flag_dates`, `streak.coverage_end`, `ranges_report.calendar_quarter`. Tests on synthetic rows: the history takes the median of a quarter's horizon-1 misses filed by D and skips a quarter filed after D; a flag dated after D is not read and one dated on or before D drops the quarter; b is the mean of the newest four usable quarters and is None with three; a row whose correction would need its own quarter never sees it; a constant miss is removed in full (skill 1 when b equals e on every row); b of zero gives skill 0 and an interval of exactly 0; skill sums over rows, not over company means; the slope is 1 on e = b and 0 when e does not depend on b; Trigg's signal is +1 for a run of positive misses, 0 for alternating equal ones, bounded in [−1, 1]; the gate fires only at |signal| ≥ 0.5; the verdict needs both the point and the lower end; left-out rows are counted by reason; the report renders every number; nothing is written to the database. Exit: `pytest -q`, ruff green.

**Step 2. Real run** on the restored snapshot. Exit: results written below, whichever way they fall, posted on #799. If the verdict holds for an item, a decision card to the owner (adopting a correction changes the baseline); otherwise #799 item 1 closes with the numbers.

## Alternatives considered

- **Build the correction into the baseline now.** Changes every forecast and range Warren shows and the M3–M10 records; an owner decision, and not worth asking before the evidence.
- **An exponentially smoothed correction as the judged one.** Needs α chosen now, and a second knob; the four-quarter mean is the plainest and matches the streak's line. The smoothed signal is reported through Trigg's gate.
- **A Mincer–Zarnowitz regression of actual on forecast** as the test. Answers "is the forecast biased on average", not "would a correction made in real time have helped"; the slope reading covers persistence.
- **Correcting the ranges' centre instead of the forecast.** The same arithmetic on the miss, so the skill above answers it; a range's coverage under the shift is a later question if the verdict holds.
- **A Diebold–Mariano test.** With overlapping horizons and about 23 clusters, the cluster bootstrap on the skill is the method the other range reports already use.

## Files to change

- `domains/evaluation/bias_check.py` (new), `domains/evaluation/__main__.py` (`ranges bias-check`)
- `tests/evaluation/test_bias_check.py` (new)
- this doc; then `docs/versions.md`, `docs/team-sync.md`, a comment on #799

## Product impact

None: a report only, no output added to any query, nothing renamed or removed, no brief question changes. If the verdict holds and the owner adopts a correction, every model estimate (brief Q3, Q5, Q6) would move, and that would be its own design with the front-end lead.

## Results

(Step 2.)

## Design review

(Step 0.)
