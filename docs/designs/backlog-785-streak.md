# Backlog #785 item 5, part 2a: a streak of one-way misses, and whether it earns its warning

Issue: https://github.com/sonderbot-ar/warren/issues/785 · Branch `backlog-785-streak` · Follows v0.10.117 (part 1, `docs/designs/backlog-785-scaled-on-runs.md`, section C).

## Problem

v0.10.114 found why Apple's scaled range is too narrow: its forecast missed one way for years (2021–2023: 81 of 93 rows outside the range). The front-end team asked (#785, dec.09.2026) for a coded streak so the screen can say: "En los últimos {n} trimestres reportados, Warren pronosticó {más | menos} de lo que {empresa} reportó, siempre en la misma dirección. Cuando pasa esto, el rango puede quedarse corto."

Part 1's first draft of the rule (the sign of each fiscal quarter's mean miss over every horizon, 4 in a row) was dropped at design review: it was on for 45% of company-item-months, because one quarter's misses from overlapping origins were counted together, and it read J&J's Kenvue change of basis as four misses. The front-end team then set four constraints (#785, comment of dec.09.2026 13:25 UTC):

1. **Each quarter counted once.** One miss per reported quarter, so overlapping origins never count the same miss twice.
2. **A change of basis is not a miss.** A flagged quarter breaks the run or is skipped, never extends it.
3. **The warning must earn its sentence.** "El rango puede quedarse corto" is shown only if the scaled range's coverage while a streak is on is shown to be worse than while it is off, on the same runs.
4. **Rare enough to mean something.** The rule is the engine's, fixed before results; if it fires often, the front-end decides whether it goes on screen. Nobody retunes N after seeing the results.

This part builds the streak (opt-in, beside part 1's scaled band) and the test of constraint 3. Part 1's other leftover (a stored scaled pool, `ranges reproduce`, Q6 on the scaled pool) becomes part 2b.

## The rule, fixed here before any result

For a company, an item (revenue or EBIT) and a date D (the run's `as_of`):

1. **The quarters reported by D.** Read the stored horizon-1 rows of M9's `baseline_errors` for that company and item, **any status**, whose `actual_filed_at` is on or before D (the item's own filing date, not the later of the two items that `R.load_pairs` keeps). A quarter is reported by D when any of its horizon-1 rows is. Horizon 1 is the first quarter of an origin's run, so a quarter's horizon-1 origins are those dated between the previous quarter's filing and this quarter's filing (up to about three monthly origins). Between two filings the run reads the same filings, so these forecasts are usually equal.
2. **One miss per quarter.** The quarter's miss is the median (`statistics.median`) of its horizon-1 rows with status `ok` for that item. A reported quarter with no `ok` row (status `excluded`, or a row dropped by its origin) has no miss. Other horizons are never read, so one quarter is one miss.
3. **The sign.** Misses are M9's: revenue ln(actual / forecast), EBIT (actual − forecast) / revenue forecast. Negative: Warren forecast more than the company reported (`forecast_above`); positive: less (`forecast_below`).
4. **Changes of basis.** A quarter is a change of basis for the item when any of its horizon-1 rows carries `restated_basis` for that item (`run_ranges.basis_flag_dates`, v0.9.7, the coverage cells' flags) and the flag is public by D: its own date is on or before D, or, for a flag with no date, the row's `actual_filed_at` is.
5. **The run.** Start at **the newest quarter reported by D** (`last_period`). Walk back through consecutive fiscal quarters (`harness.parse_label`, `math_engine.step_quarter`) while each has a miss, is not a change of basis, and has the same nonzero sign as `last_period`'s miss. The count is `n`; the reason the walk stopped is `ended_by`: `sign` (a miss of the other sign), `zero` (a miss of exactly 0), `basis_change`, `no_miss` (reported, no `ok` row), `gap` (a quarter not reported, or reported only after D), or `history` (the first stored quarter; origins start 2019-04-01, `R.FIRST_ORIGIN`). If `last_period` itself stops the walk, `n` is 0: Warren never counts from an older quarter, so "the last n reported quarters" is always true of the stored misses.
6. **A company whose filings stop.** When the universe says Warren's copy of the company's filings stops on or before D (`UniverseCompany.coverage_ends()`, today only Exxon from 2026-08-03), `n` is 0 with `ended_by` `history_cut`: the newest quarter Warren holds is not the newest the company reported.
7. **A streak is `n ≥ 4`.** Four quarters is a fiscal year; the front-end said 2 is not a streak for a student; and if successive quarter-1 misses were coin flips, four of one sign ending at a given quarter would happen 1 time in 8 (2 × 0.5⁴), for one company and item. Across 16 company-items, two would be on by chance on any date. This is a teaching line, Warren's own rule, not a test of bias; the idea is a runs or sign check on bias (Wald & Wolfowitz 1940; Campbell & Ghysels 1995).

No size threshold: the sentence says "siempre en la misma dirección", which a small one-way miss satisfies. Whether such streaks hurt coverage is what the test below measures. The rule was prompted by Apple's 2021–2023 record (v0.10.114), so the test is in-sample on the case that inspired it; it is also reported without Apple (not judged on).

## What the app gets

With `run_ranges(..., scaled=True)` only (as part 1), whether or not `coverage` is asked: `RunRanges.notes` gains, after the existing notes, one coded note per item whose `n ≥ 4`, revenue first:

`forecast_streak` with params `item`, `direction` (`forecast_above` or `forecast_below`), `n_quarters` (n), `first_period` and `last_period` (labels as the run's, e.g. `FY2023Q2`), `last_filed_at` (the newest quarter's filing date), `min_quarters` 4, `horizon` 1, `ended_by` (as above), `basis_checked` (false when the call was made with `check_basis=False`: no flag is read then, as for the coverage cells), and `test`: the stored result of the test below for that item, `{earned, coverage_on, coverage_off, difference, interval, n_on, n_off, fire_share, measured_to, errors_sha256}`, or null when no result is stored. `earned` is the verdict: true means the screen may say "el rango puede quedarse corto". English text: "the forecast made a quarter ahead was above (below) what the company reported in each of the last {n} reported quarters, {first_period} to {last_period}".

The test result is a checked-in file, `domains/evaluation/streak_test.json`, written only by `ranges streak-test --write` on real data, so the app never computes a number or picks a threshold. A run whose misses differ from the file's (`errors_sha256`) still gets the stored result; the result says on what data it was measured.

**Lessons** (`run_ranges.RANGE_LESSONS`, the run-warning `Lesson` shape with `group`, `why`, `params`, `reference`, `warren_rule`): one for `forecast_streak` (`min_quarters` 4, `horizon` 1 named as the forecast made one quarter ahead, `warren_rule` set, references Campbell & Ghysels 1995 and Christoffersen 1998), and, closing #796 item 1, one each for part 1's `scale_not_yet`, `scale_at_floor` and `range_very_wide`, each with `warren_rule`.

Nothing else changes: without `scaled=True` no note is added and no band, number or coverage cell moves.

## Does it earn its sentence? The test, fixed before results

On the scaled track record of part 1 (`scored_origin_rows(..., scaled=True)`, cut at the newest actual's filing date in the stored misses: every company, horizons 1–4, origins dated 2021-01-01 or later, the scaled row or its pooled fallback), each row is marked **on** when its company and item had a streak (`n ≥ 4`) **as of the origin's own date** (what the screen would have shown beside that range, from misses and flags public by then), and **off** otherwise. Flags are read once per company at the cut date and filtered by their own date (rule step 4).

This is a conditional-coverage check (Christoffersen 1998): a calibrated range's hit rate should not depend on what was known at the origin.

- **The difference is measured within companies**, so a company whose range is too narrow anyway (Apple) cannot make streaks look harmful for everyone: for each company with both on and off rows, `off_c − on_c` (coverage shares), averaged with weights equal to its on-row counts. Its 90% interval comes from a cluster bootstrap by calendar quarter of the actual (M9's clusters, 2,000 draws, M9's seed), resampling the quarters once per draw for on and off rows together.
- **The warning earns its sentence for an item** when (a) the weighted difference is above zero, (b) its interval lies wholly above zero, and (c) with each company left out in turn the weighted difference stays above zero (Cameron, Gelbach & Miller 2011 on one dominant cluster). Otherwise `earned` is false and the front-end has said it would then not show the second clause.
- **Also reported, not judged:** pooled coverage on and off; the same without Apple; per company on and off; among rows outside while on, the share outside on the streak's side (a `forecast_above` streak and an actual below p10; null when none is outside); how often the rule fires, as the share of company-item-months on (origin dates, the 1st of each month, from 2021-01 to the newest origin), all and per company; the distribution of `n` when on, and for 2021 apart (most changes of basis fall in 2019–20).
- **Output:** a Markdown report (`--out FILE`) and, with `--write`, `streak_test.json` per item as above.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor; the front-end lead on *Product impact*. Exit: review recorded below.

**Step 1. The streak and the lessons** (`domains/evaluation/streak.py`: `h1_rows`, `quarter_misses`, `streak`; `run_ranges(..., scaled=True)` adds the notes; `RANGE_LESSONS`). Tests: three horizon-1 misses for one quarter give one miss, their median; other horizons are ignored; a row filed after D is not read; four negative quarters give `forecast_above` with `n` 4 and the right first and last periods; three do not fire; a flagged quarter ends the run (`basis_change`) and is not skipped, modelled on J&J 2023–24; a flag dated after D does not; a flag with no date is public from its row's filing; a reported quarter with no `ok` row (`no_miss`), a missing quarter (`gap`), a zero and a sign change end it; the newest quarter stopping gives `n` 0 rather than counting from an older one; a company with `coverage_ends` on or before D gives `history_cut`; labels roll from Q4 to the next year's Q1 for Apple-like and Walmart-like fiscal years; `scaled=False` output is identical to today's; every lesson has `warren_rule` and its params match the code's constants. Exit: `pytest -q`, ruff green.

**Step 2. The test** (`streak.streak_test`, `python -m domains.evaluation ranges streak-test [--out FILE]`). Tests: on synthetic rows, on and off are split by the origin's date and its company and item; the within-company weighted difference ignores a company with only on or only off rows; one company with on rows that are all outside does not earn the verdict when leaving it out reverses it; the interval is the shared-cluster bootstrap's; `earned` needs all three conditions; the fire share counts company-item-months; `--write` writes the JSON the run notes read, and a run reads it back. Exit: green.

**Step 3. Real run** on the restored snapshot. Exit: results written below, whichever way they fall, `streak_test.json` committed, and the result posted on #785.

## Alternatives considered

- **A tracking signal** (the sum of misses over their mean absolute size, Brown 1959; Trigg 1964), firing above a threshold. Better at catching a bias made of a few large misses, but its threshold is harder to teach and it gives no "n quarters in a row", which is the sentence the front-end wrote. Kept as a follow-up if the run count fails its test.
- **A size threshold** (only misses beyond the company's typical miss count). Rarer, but the sentence speaks of direction, and choosing a size now, before knowing whether direction alone matters, adds a second knob. Not taken.
- **The mean over every horizon** (part 1's draft). Counts one quarter's miss several times through overlapping origins (Diebold & Mariano 1995); rejected at part 1's review.
- **Skipping a flagged quarter** instead of ending the run. The quarters before a change of basis were measured against figures on another basis; joining them across it would say "always the same direction" over two different companies' books.

## Files to change

- `domains/evaluation/streak.py` (new), `domains/evaluation/streak_test.json` (new, Step 3), `domains/evaluation/run_ranges.py` (the notes, `RANGE_LESSONS`), `domains/evaluation/__main__.py` (`ranges streak-test`)
- `tests/evaluation/test_streak.py` (new)
- this doc; then `docs/versions.md`, `docs/team-sync.md`, a comment on #785

## Product impact

Serves brief Q5's "¿Qué tan seguro?" panel, the front-end team's #785 item 5. Additive and opt-in: with `scaled=True`, `RunRanges.notes` may gain one `forecast_streak` note per item, carrying the test's verdict per item (`test.earned`) and its figures; `RANGE_LESSONS` adds four lessons. Without `scaled=True` nothing changes. The note needs a Spanish sentence before it is shown (the front-end's draft is on #785); its second clause ("el rango puede quedarse corto") may be said only for an item whose `test.earned` is true, and each item's verdict stands alone (revenue may earn it and EBIT not). The fire share comes to the front-end team with the results before anything is shown (its constraint 4); nobody retunes N. No brief question changes; no output is renamed or removed.

## Results

dec.09.2026, on the dec.08 snapshot (schema 26, restored; misses filed to 2026-11-02, errors sha256 `4a6dc9f654a5`). `ranges streak-test` takes 24 s; run twice, the reports are identical. The result is stored in `domains/evaluation/streak_test.json`.

**The warning does not earn its sentence, for either item. During a streak the scaled range covered more often, not less.**

| Item | Coverage, streak on | Coverage, off | Rows on / off | Within-company difference (off − on) | 90% interval | Earned |
|---|---|---|---|---|---|---|
| Revenue | 89.5% | 74.2% | 956 / 1,120 | −16.3 points | −23.1 to −9.0 | no |
| EBIT | 89.3% | 85.2% | 782 / 1,294 | −1.9 points | −6.0 to +2.0 | no |

- Leaving any one company out changes nothing: every revenue difference stays between −11.5 and −19.2 points, every EBIT one between −4.1 and 0. Without Apple (reading only), revenue on 94.7% against off 75.9%.
- Apple, the case that prompted the rule, is the same on and off (revenue 58.7% on, 58.9% off): its range is too narrow all the time, not more so during a streak.
- **A likely reason, not measured here.** A streak follows a stretch of misses in one direction, and if those misses were large they have already widened the company's scale by the time four quarters have passed (Exxon: 100% inside during streaks, 61% otherwise). The misses that leave the range would then be mostly the first large ones, before a streak exists. Testing that is not part of this item.
- Among rows outside while on, the share outside on the streak's side: revenue 56%, EBIT 71%. When the range does miss during a streak, it usually misses in the streak's direction, but that happens rarely.

**It is not rare.** A streak is on in 46% of company-months for revenue and 39% for EBIT (from 2021-01 to 2026-10). Per company it ranges from 19% (Walmart) to 61% (Caterpillar) for revenue, and from 7% (Walmart) to 74% (Microsoft) for EBIT. Part 1's first draft fired 45%. Counting each quarter once did not make streaks rarer, because Warren's quarter-ahead misses really do persist: Apple's forecast was above the reported revenue in each of the ten quarters from FY2022Q1 to FY2024Q2, then below in every quarter from FY2025Q1 to FY2026Q3. Streaks of 4 are the most common length (65 company-months for revenue), and 10 or more come up 35 times.

**What it means for the screen.** By the rule fixed before results, "el rango puede quedarse corto" must not be said: `test.earned` is false for both items. The streak itself is true and coded. Whether a true but common fact (Warren's forecast ran one way for n quarters) belongs on the screen without the warning is the front-end team's call under its constraint 4. Posted on #785. The persistence itself is a forecasting finding: the baseline's quarter-ahead misses are autocorrelated, which is the bias a tracking signal or a bias correction would address (left as backlog).

## Design review

dec.09.2026, on the first draft.

- **Explainer** (5 blockers, all taken): other companies' flags in the test (read once per company at the cut date); revenue-only quarters (each item now reads its own rows, not `load_pairs`); the horizon-1 window (corrected: between the previous filing and this one); the bootstrap shares the resampled quarters; each item's verdict stands alone. Gaps taken: "newest quarter reported by D", `history` defined, the cut date, the outside-side share's null, origins as "runs", each item's own filing date, `coverage=False`, the output format.
- **Analyst** (NO-GO on 3, all taken): the walk now starts at the newest reported quarter, any status, and a quarter with no `ok` row stops it, so a dropped quarter cannot leave an old streak on; Exxon's cut gives `history_cut`; a flag with no date is public from its row's filing; the difference is within companies with a leave-one-out condition, so Apple alone cannot earn the verdict. Ideas taken: `parse_label` and `step_quarter`; a J&J fixture; 2021's `n` apart; the "usually equal" forecasts said.
- **Professor** (NO-GO on 1, taken): within-company persistence (the within-company difference and leave-one-company-out, Cameron, Gelbach & Miller 2011). Suggestions taken: the rule's Apple origin said and the result without Apple reported; Christoffersen 1998 and Campbell & Ghysels 1995 cited; the chance of two streaks on any date said. Ideas for the app (a row of arrows; the streak as a plain fact when the test fails) passed to the front-end on #785.
- **Front-end lead** (3 blockers, all taken): the verdict and its figures are data (`test`, from `streak_test.json`); lessons with `warren_rule` (with #796 item 1's three); `last_period` is always the newest reported quarter, else `n` 0. Ideas taken: the fire share comes before anything is shown; `ended_by` kept; horizon 1 named in the lesson.

## PR review

- **Gatekeeper (PR #798): GO** (834 tests of the touched areas, ruff clean; the real run reproduced exactly). Ideas taken: a database test that `h1_rows` reads horizon 1 only and that `scaled=True` leaves every band and cell as without it; `history` judged from quarters reported by the date; `fire_share` listed in the note's `test`; `run_notes` reads one company's rows. Idea 5 (a tracking signal or a bias correction for persistent misses) filed as backlog.
