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

1. **One miss per quarter: the quarter-1 forecast.** Take the stored misses (M9's `baseline_errors`, `R.load_pairs`) of that company at **horizon 1** whose actual was filed by D (`filed_at ≤ D`, as every range already does). A horizon-1 forecast is the one made closest to the quarter, so it is the forecast a student would compare with the report. Monthly origins give a quarter up to about three horizon-1 misses (the origins dated between the end of the quarter before and the quarter's own filing); **the quarter's miss is their median** (`statistics.median`; for two, their mean). The other horizons are never read, so one quarter is one miss.
2. **The sign.** Misses are M9's: revenue ln(actual / forecast), EBIT (actual − forecast) / revenue forecast. Negative: Warren forecast more than the company reported (`forecast_above`); positive: less (`forecast_below`). A miss of exactly 0 has no direction.
3. **Changes of basis end the count.** A quarter is a change of basis for the item when any of its horizon-1 pairs carries `restated_basis` for that item with the filings public by D (`run_ranges.basis_flags`, v0.9.7, the same flags the coverage cells count). It ends the count, as does a quarter with no horizon-1 miss known by D (a gap in fiscal order) and a miss of 0. A flagged quarter is never skipped over, since what came before it was measured on another basis.
4. **The run.** Walking back from the newest quarter with a known miss: count consecutive fiscal quarters (FY2024Q4 then FY2024Q3, …) whose misses have the same sign as the newest. That count is `n`. If the newest quarter itself is flagged, has a miss of 0, or there is none, `n` is 0.
5. **A streak is `n ≥ 4`.** Four quarters is a fiscal year; the front-end said 2 is not a streak for a student; and if the signs of successive quarter-1 misses were independent coin flips, four in a row ending today would happen 1 time in 8 (2 × 0.5⁴). This is a teaching line, said to be Warren's own rule, not a test of bias.

No size threshold: the sentence says "siempre en la misma dirección", which a small one-way miss satisfies. Whether such streaks hurt coverage is exactly what the test below measures.

## What the app gets

With `run_ranges(..., scaled=True)` only (as part 1): `RunRanges.notes` gains, after the existing notes, one coded note per item whose `n ≥ 4`, revenue first:

`forecast_streak` with params `item`, `direction` (`forecast_above` or `forecast_below`), `n_quarters` (n), `first_period` and `last_period` (the oldest and newest quarter of the run, labels as the run's, e.g. `FY2023Q2`), `min_quarters` 4, `horizon` 1, `ended_by` (why the count stopped going back: `sign`, `basis_change`, `gap`, `zero` or `history`, the start of the stored misses). English text: "the forecast made a quarter ahead was above (below) what the company reported in each of the last {n} reported quarters, {first_period} to {last_period}".

Nothing else changes: without `scaled=True` no note is added, and no band, number or coverage cell moves. Showing the note, and with which sentence, is the front-end team's call after the test below; the test's result decides whether "el rango puede quedarse corto" may be said.

## Does it earn its sentence? The test, fixed before results

On the scaled track record of part 1 (`scored_origin_rows(..., scaled=True)`, cut at the newest actual's date: every company, horizons 1–4, origins dated 2021-01-01 or later, the scaled row or its pooled fallback), each row is marked **on** when its company and item had a streak (`n ≥ 4`) **as of the origin's own date** (what the screen would have shown beside that range), and **off** otherwise. The flags are read with the filings public by the origin's date (each flag's own date from `run_ranges.basis_flag_dates`, taken when it is on or before the origin's date).

- **Measured, per item, all companies:** coverage (inside p10–p90) on and off; the 90% cluster bootstrap interval of the difference (off − on), resampling calendar quarters of the actual (M9's clusters, 2,000 draws, M9's seed); and, among rows outside while on, the share outside on the streak's side (a `forecast_above` streak with the actual below p10).
- **The warning earns its sentence for an item** when coverage on is lower than off **and** the interval of (off − on) lies wholly above zero. Otherwise the report says it does not, and the front-end team has said it would then not show the warning.
- **How often it fires:** the share of company-item-months with a streak, on the 1st of each month from 2021-01 to the newest month with origins, all companies and per company, and the distribution of `n` when on.
- Per company coverage on and off is listed for reading, not judged (too few rows per company).

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor; the front-end lead on *Product impact*. Exit: review recorded below.

**Step 1. The streak** (`domains/evaluation/streak.py`: `quarter_misses`, `streak`, `next_period`; `run_ranges(..., scaled=True)` adds the notes). Tests: three horizon-1 misses for one quarter give one miss, their median; other horizons are ignored; a miss filed after D is not read; four negative quarters give `forecast_above` with `n` 4 and the right first and last periods; three do not fire; a flagged quarter ends the run (`ended_by` `basis_change`) and is not skipped; a missing quarter (`gap`), a zero miss and a sign change end it; a flag filed after D does not; the newest quarter flagged gives `n` 0; fiscal labels roll from Q4 to the next year's Q1; `scaled=False` output is identical to today's. Exit: `pytest -q`, ruff green.

**Step 2. The test** (`streak.streak_test`, `python -m domains.evaluation ranges streak-test [--out FILE]`). Tests: on synthetic rows, on and off are split by the origin's date and its company and item; the difference interval is the cluster bootstrap's; the verdict needs both a lower share and an interval above zero; the fire share counts company-item-months. Exit: green.

**Step 3. Real run** on the restored snapshot. Exit: results written below, whichever way they fall, and posted on #785.

## Alternatives considered

- **A tracking signal** (the sum of misses over their mean absolute size, Brown 1959; Trigg 1964), firing above a threshold. Better at catching a bias made of a few large misses, but its threshold is harder to teach and it gives no "n quarters in a row", which is the sentence the front-end wrote. Kept as a follow-up if the run count fails its test.
- **A size threshold** (only misses beyond the company's typical miss count). Rarer, but the sentence speaks of direction, and choosing a size now, before knowing whether direction alone matters, adds a second knob. Not taken.
- **The mean over every horizon** (part 1's draft). Counts one quarter's miss several times through overlapping origins (Diebold & Mariano 1995); rejected at part 1's review.
- **Skipping a flagged quarter** instead of ending the run. The quarters before a change of basis were measured against figures on another basis; joining them across it would say "always the same direction" over two different companies' books.

## Files to change

- `domains/evaluation/streak.py` (new), `domains/evaluation/run_ranges.py` (the notes), `domains/evaluation/__main__.py` (`ranges streak-test`)
- `tests/evaluation/test_streak.py` (new)
- this doc; then `docs/versions.md`, `docs/team-sync.md`, a comment on #785

## Product impact

Serves brief Q5's "¿Qué tan seguro?" panel, the front-end team's #785 item 5. Additive and opt-in: with `scaled=True`, `RunRanges.notes` may gain one `forecast_streak` note per item; without it nothing changes. The note needs a Spanish sentence before it is shown (the front-end's draft is on #785); its second clause ("el rango puede quedarse corto") may be said only if Step 3's test says the warning earns it. No brief question changes; no output is renamed or removed.

## Design review

(pending)
