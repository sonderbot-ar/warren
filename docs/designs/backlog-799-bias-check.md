# Backlog #799 item 1: would correcting the forecast's recent one-way misses have helped?

Issue: https://github.com/sonderbot-ar/warren/issues/799 · Branch `backlog-799-bias-check` · Follows v0.10.118 (`docs/designs/backlog-785-streak.md`) and v0.10.119 (`docs/designs/backlog-799-streak-why.md`).

## Problem

v0.10.118 found that Warren's quarter-ahead misses persist: a streak of four or more one-way quarter-1 misses is on in 46% of company-months for revenue and 39% for EBIT, and Apple's forecast sat above reported revenue for ten quarters running. The textbook response is a tracking signal (Brown 1959; Trigg 1964) that flags a forecast whose errors have stopped averaging out, or a bias correction that shifts the forecast by its own recent average miss.

Either would change the forecasts or the ranges Warren shows, and changing the baseline is a decision for the owner (Structure Guide Decision 4: the deterministic engine; Decision 7: the evaluation that judges it). So this item does not build either. It measures, on the misses Warren already stores, whether a simple correction **would have** lowered the error, with the test fixed here before any result is seen. If it would, the Results say so and a decision card goes to the owner with the evidence. If not, the idea is closed with its numbers.

Information only: no rule, forecast, range, stored row, note or shown number changes.

## The question, fixed before results

**The origin.** An origin is a row of `forecast_origins` with status `ok`; its date D is its `as_of` (the same as `baseline_errors.origin_date`).

**The usable history.** For a company, an item and D: each reported quarter's quarter-1 miss is the median of the stored horizon-1 misses (`baseline_errors`, status `ok`) of that quarter whose actual was filed on or before D, exactly as `streak.streak` reads them. The history is the run of **consecutive** fiscal quarters (`math_engine.step_quarter`) ending at the newest quarter reported by D, walked back the way `streak.streak` walks, except that the sign does not matter: the walk stops at a quarter that is missing (`gap`, or `history` before the first reported one), has no ok miss (`no_miss`), or carries a change-of-basis flag public by D (`basis_change`; `run_ranges.basis_flag_dates`, a flag with no date counts as public, as `streak.py` reads it). A flagged quarter ends the history and is not skipped, so a correction never averages misses made on two bases (J&J after Kenvue). If the company's coverage has ended by D (`streak.coverage_end`), there is no history (`history_cut`; none of the eight today: Exxon is successor-linked, so its `coverage_ends` is empty and its quarters continue under the successor's filings).

**The correction.** With at least four quarters in the history,

> b(D) = the mean of the newest four quarters' misses (a fiscal year; the same four-quarter line as the streak).

With fewer, there is no correction and the row is left out of the test, counted by the reason the walk stopped. The mean is the best shift under squared error, the median under absolute error; the mean is kept because it is Theil's (1966) mean-bias correction, the textbook one, and an RMSE skill is reported beside the judged one so the loss's effect is visible (Hyndman & Koehler 2006). The prior from the literature: a correction helps only when the bias is large and stable (Goodwin 2000).

**The corrected miss.** The stored miss is `e` (revenue: ln(actual / forecast); EBIT: (actual − forecast) / actual revenue, a fraction, shown in margin points). The corrected forecast moves by b in the miss's own unit, so its miss is `e − b`. For revenue that is exactly the forecast multiplied by exp(b). For EBIT it is the forecast EBIT plus b × the scored quarter's stored actual revenue: a shift of b margin points measured against the revenue that was reported. The reported revenue enters only the scoring of that row, never b, the way every range in M9 puts a miss in its unit; read it as "would moving the margin forecast by b points have helped". Since the EBIT miss already holds part of the revenue miss, the two items are judged one by one, and adopting both corrections would be a separate question.

**Scored rows.** Stored misses with status `ok`, origin dates from 2021-01-01 (`ranges.ROLLING_FROM`, M9's warm-up), origin `ok`, and no change-of-basis flag on the scored quarter as of the newest filing (a change of basis is not a miss, as the track record treats it). That last filter only decides which rows are scored and never feeds b, so it is not look-ahead. Each origin's b uses only quarters filed by D, so it never sees the quarter it is scored on (that quarter's actual is filed after D by construction of a forecast).

**The measure.** Skill = 1 − Σ|e − b| / Σ|e| over the rows: the share of the mean absolute miss the correction removes (positive is better; none when Σ|e| is 0). A 90% interval (5th and 95th percentiles of the draws) from a cluster bootstrap by the calendar quarter of the scored quarter's period end (`ranges_report.calendar_quarter`), one item at a time across all companies, every horizon reading resampled the same way; `backtest.BOOTSTRAP_DRAWS` 10,000 draws and `BOOTSTRAP_SEED`, each draw summing numerator and denominator over the resampled quarters. The cluster count is reported: with about 23 quarters a percentile cluster bootstrap tends to be too narrow (Cameron, Gelbach & Miller 2008), and corrections at nearby origins share three of their four quarters, so the clusters are linked through b; the interval is a guide.

**The verdict, one per item, judged on horizon 1 only** (the forecast made one quarter ahead: the horizon the history itself is built from, and the least overlapped reading). **"The correction would have helped"** when, at horizon 1, (a) the skill and the lower end of its interval are both above zero, **and** (b) the skill stays above zero with each company left out in turn, so one company (Exxon's oil years, Apple's ten one-way quarters) cannot earn it alone. No other reading is judged; no rule is tuned after results.

**Also reported, not judged:**

- Skill at horizons 2, 3, 4 and all together (the same b applied to every horizon of the origin).
- The mean of per-company skills; per company (10,000 draws each), with its distinct scored quarters and its rows left out by reason.
- RMSE skill, 1 − √(Σ(e − b)² / Σe²), at horizon 1.
- **Persistence (weak efficiency, Nordhaus 1987).** The least-squares slope of `e` on `b` at horizon 1 (with an intercept), with an interval from the same draws (refitted on each). A slope near 1 means the past year's average miss carries over in full; near 0, not at all; between, a part (the correction should then be shrunk, and the full correction overshoots).
- **The tracking signal (Trigg 1964).** On the same consecutive history at D, oldest first: smoothed miss E and smoothed absolute miss M, E₀ = 0, M₀ = |first miss|, then E ← αe + (1 − α)E and M ← α|e| + (1 − α)M for every quarter from the first; the signal E / M (M of 0 gives 0) runs from −1 to +1. α = 0.1 and the alarm at |signal| ≥ 0.51, the approximate 95% limit Trigg gives for α = 0.1 (reproduced in Montgomery, Johnson & Gardiner, *Forecasting and Time Series Analysis*; for independent normal misses the limit is about 1.96 · √(α/(2 − α)) / 0.80 ≈ 0.56, the same order). A gated correction applies b only when the alarm is on and 0 otherwise; its horizon-1 skill and the share of rows it fires on.
- Rows per group, and the rows left out by reason (`history`, `gap`, `no_miss`, `basis_change`, `history_cut`), per company.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor. Exit: review recorded below.

**Step 1. The measures** (`domains/evaluation/bias_check.py`: `history`, `correction`, `trigg`, `scored_rows`, `skill_draws`, `slope`, `run_check`, `render`; `python -m domains.evaluation ranges bias-check [--out FILE]`). Reuses `streak.h1_rows`, `run_ranges.basis_flag_dates`, `streak.coverage_end`, `ranges_report.calendar_quarter`. Tests on synthetic rows: the history takes the median of a quarter's horizon-1 misses filed by D and skips a quarter filed after D; a flag dated after D is not read, one dated on or before D (or undated) ends the history there and older quarters are not used (a J&J-shaped case); a missing quarter ends it (`gap`); b is the mean of the newest four and is None with three; a row whose correction would need its own quarter never sees it; a constant miss is removed in full (skill 1 when b equals e on every row); b of zero gives skill 0 and an interval of exactly 0; skill sums over rows, not over company means; the slope is 1 on e = b and 0 when e does not depend on b; Trigg's signal is 1 − (1 − α)^n after n equal positive misses (E starts at 0), near 0 for long alternating equal ones, bounded in [−1, 1]; the gate fires only at |signal| ≥ 0.51; the verdict needs the point, the lower end and every leave-one-company-out skill above zero; left-out rows are counted by reason; the report renders every number; nothing is written to the database. Exit: `pytest -q`, ruff green.

**Step 2. Real run** on the restored snapshot. Exit: results written below, whichever way they fall, posted on #799. If the verdict holds for an item, a decision card to the owner (adopting a correction changes the baseline); otherwise #799 item 1 closes with the numbers.

## Alternatives considered

- **Build the correction into the baseline now.** Changes every forecast and range Warren shows and the M3–M10 records; an owner decision, and not worth asking before the evidence.
- **An exponentially smoothed correction as the judged one.** Needs α chosen now, and a second knob; the four-quarter mean is the plainest and matches the streak's line. The smoothed signal is reported through Trigg's gate.
- **A Mincer–Zarnowitz regression of actual on forecast** as the test. Answers "is the forecast biased on average", not "would a correction made in real time have helped"; the slope reading covers persistence.
- **Correcting the ranges' centre instead of the forecast.** The same arithmetic on the miss, so the skill above answers it; a range's coverage under the shift is a later question if the verdict holds.
- **Trigg's signal with α = 0.2 and a 0.5 alarm** (the first draft). At α = 0.2 the 95% limit is about 0.8, so 0.5 would fire about one time in ten on misses with no bias (professor); α = 0.1 with Trigg's own 0.51 is taken instead.
- **A Diebold–Mariano test.** With overlapping horizons and about 23 clusters, the cluster bootstrap on the skill is the method the other range reports already use.

## Files to change

- `domains/evaluation/bias_check.py` (new), `domains/evaluation/__main__.py` (`ranges bias-check`)
- `tests/evaluation/test_bias_check.py` (new)
- this doc; then `docs/versions.md`, `docs/team-sync.md`, a comment on #799

## Product impact

None: a report only, no output added to any query, nothing renamed or removed, no brief question changes. If the verdict holds and the owner adopts a correction, every model estimate (brief Q3, Q5, Q6) would move, and that would be its own design with the front-end lead.

## Results

dec.10.2026, on the dec.10 snapshot (schema 27, restored; misses filed to 2026-11-02, errors sha256 `4a6dc9f654a5`, the same misses v0.10.118 and v0.10.119 read). `ranges bias-check` takes 7 s; 522 revenue and 525 EBIT rows at horizon 1, 25 calendar-quarter clusters.

**The verdict is not met for either item. A correction by the last year's average miss would not have helped in a way this test can show, and beyond one quarter ahead it would have hurt badly.**

| Item, horizon 1 | Skill (MAE) | Skill (RMSE) | Slope of e on b | Lowest skill with one company left out | Mean of company skills | Trigg-gated skill (fires) | Verdict |
|---|---|---|---|---|---|---|---|
| Revenue | +8.5% (−0.7% to +17.5%) | +2.4% (−10.7% to +15.0%) | 0.53 (0.37 to 0.67) | +1.8% (without Exxon) | −0.9% | −6.3% (15% of rows) | not met |
| EBIT | −8.2% (−21.1% to +4.0%) | −7.3% (−26.6% to +6.5%) | 0.32 (0.11 to 0.66) | −14.7% (without Microsoft) | −7.7% | −6.8% (26%) | not met |

- **Revenue came close.** Pooled, the correction removed 8.5% of the average quarter-ahead miss and stayed positive with each company left out, but the interval reaches below zero (−0.7%), so the test is not passed. The company-by-company picture is split: Exxon +19.8%, Apple +13.4%, Coca-Cola +7.3%, Microsoft +6.6%, P&G +2.8%, Caterpillar −0.6%, Walmart −23.6%, J&J −33.2%. The mean of company skills is −0.9%: the pooled gain is carried by the companies with large misses.
- **EBIT is worse with the correction** (−8.2%), except Microsoft (+40.3%, 13.5% to 60.9%), whose margin forecast ran below reported margins for most of 2021–26.
- **The misses persist, but only about half carries over.** The slope of the next miss on the last year's average is 0.53 for revenue and 0.32 for EBIT at horizon 1, and falls to about 0 by four quarters ahead (revenue 0.01, EBIT −0.24). A full correction overshoots: it moves the forecast by the whole past average when only about half of it comes back. This is why RMSE skill is lower than MAE skill: the overshoots are the large errors.
- **Further ahead the correction hurts:** revenue −8.1%, −28.4%, −41.2% at horizons 2–4; EBIT −22.2%, −36.6%, −47.2%. Last year's bias says little about a quarter a year away.
- **Trigg's gate is worse than no gate** for both items (revenue −6.3%, EBIT −6.8%): when the signal fires the run is usually near its end, so the correction lands as the misses turn. It fires on 15% of revenue rows and 26% of EBIT rows (Walmart revenue 49%, Microsoft EBIT 86%).
- **Left out:** J&J 52 revenue and 67 EBIT rows (the Kenvue restatement ends the history) and 41 / 46 scored rows on a change-of-basis quarter; Coca-Cola 16 and 16; Exxon 32 revenue rows. No company ran short of history otherwise.

**What it means.** Goodwin's (2000) prior holds: a bias correction pays only when the bias is large and stable, and Warren's is neither for most companies. The forecasts stay as they are, and no decision goes to the owner. A shrunk correction (about half of b, as the slope suggests) is the obvious next idea, but choosing the half from these results and testing it on the same misses would be tuning after the fact; it needs misses that are not in this set (the quarters filed after 2026-11-02) and is filed as an idea, not run. For the app: nothing changes; the honest sentence for a student is that the forecast's one-way misses partly persist (about half the past year's average carries into the next quarter), but correcting for them by hand would not have made Warren more accurate. The full report is `data/reports/eval/bias_check_2026-11-02.md` (not committed; rebuilt by the command).

## Design review

dec.10.2026, on the first draft; all three changes made before any code or result.

- **Explainer:** gaps taken: undated flags count as public (as `streak.py`); gaps and missing misses end the history; the origin is `forecast_origins` `ok` and D its `as_of`; the EBIT unit is a fraction shown in points and the revenue behind it is the scored row's own, never b's; one cluster scheme per item, every horizon the same; the lower end is the 5th percentile; the slope's interval refits on the same draws; a zero denominator gives no skill; per-company draws are 10,000 (not 200); Trigg's start and timing stated; reason names match `streak.py`.
- **Analyst (NO-GO, both blockers taken):** 1. the history skipped gaps and flagged quarters, so J&J's b would mix the pre- and post-Kenvue bases; it is now consecutive quarters ending at the newest, stopped by a gap or a flag, as the streak is. 2. a pooled skill could be earned by one company; the verdict now also needs every leave-one-company-out skill above zero. Ideas taken: Exxon is successor-linked and never cut; distinct scored quarters and left-out rows per company. Idea taken in words only: the EBIT miss holds part of the revenue miss, so the items are judged one by one and a joint correction is a separate question. Idea 6 (0.51 at α = 0.2) rejected: see the professor.
- **Professor (NO-GO, blocker taken):** 1. 0.51 is Trigg's limit for α = 0.1, not 0.2 (at 0.2 it is about 0.8); now α = 0.1 with 0.51. Suggestions taken: the signal's start (E₀ 0, M₀ the first absolute miss); mean against absolute loss stated, with an RMSE skill beside it (Hyndman & Koehler 2006); Theil (1966) and Goodwin (2000) as the prior; the slope named a weak-efficiency test (Nordhaus 1987); linked clusters and the scored-row filter explained. Idea (Theil's bias share as a bar for students) left to the front-end.

## PR review

- **Gatekeeper (PR #816): GO** (full suite 3,999 passed, ruff clean; the real run reproduced every figure in the Results; the database's SHA-256 unchanged by the run). Ideas 1 and 2 taken before the merge (an unused tuple dropped, a legend for the left-out reasons). Idea 3 filed as #817: a shrunk correction tested only on quarters filed after 2026-11-02. Merged as v0.10.125 (merge `8d474c1`).
