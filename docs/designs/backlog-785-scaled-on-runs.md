# Backlog #785 item 5, part 1: the scaled range on any run, beside the pooled one

Issue: https://github.com/sonderbot-ar/warren/issues/785 · Branch `backlog-785-scaled-on-runs` · Follows v0.10.113 (#125, `docs/designs/backlog-125-scaled-ranges.md`) and v0.10.114 (#785 items 1 and 4, `docs/designs/backlog-785-apple-basis.md`).

## Problem

v0.10.113 measured a range built from every company's past misses, each resized to the company being forecast (the pool lends the shape, the company keeps its size), and it beat M9's pooled range by a rule fixed in advance. It exists only inside the `ranges scaled-test` report: no call gives it for a run, so the app cannot show it, and nothing says when it falls back, when its size is set by the floor, when it is too wide to mean much, or when the forecast has missed one way for a while.

The front-end team answered #785 (comment of dec.09.2026) with six things the screen needs, all coded so that the app computes no number and picks no threshold:

1. which kind of range a row shows (`scaled`, or `pooled` when the company has no scale yet), with the company's own pair count and the minimum;
2. the company's scale per item and horizon, with its unit;
3. a coded flag for a very wide range (#785 item 2, Exxon), its rule fixed before results;
4. a flag when the floor sets the scale (#785 item 3, Walmart's EBIT), with the floor and its unit;
5. a streak: direction, quarters in a row, the first quarter, counting only quarters reported by the run's date, with a minimum fixed before results;
6. the scaled range's own track record, so the screen never shows M9's 83.1% beside a scaled range.

This part gives items 1, 2, 3, 4 and 6 from `run_ranges`, **opt-in** (`scaled=True`), beside the pooled and own bands it already returns. Without the flag every number and every existing field is unchanged; `Band` gains two fields (`kind`, `scale`) and `Cell` one (`n_fallback`), null on M9's pools, and the app picks bands by pool name (`webapp/answer.py`, `POOL = "pooled"`, on the F2 branch). Making the scaled range the one students see is the front-end team's switch, with the owner's sign-off on the screen.

**Item 5, the streak, moves to part 2** (design review: the rule as first drafted fired on 45% of company-item-months and counted J&J's Kenvue quarters as forecast misses; see the review below). **Also left for part 2 (stays open on #785):** a stored `scaled` pool in `range_results`, built and checked by `ranges reproduce`, so the evaluation reports carry it like M9's pools. The app does not need it (it reads `run_ranges`, which builds ranges in memory, as it does for M9's pools today).

## The method

Every range number comes from code that already exists and is tested: `scaled_ranges.scaled_ranges` (v0.10.113) for the band, `run_ranges.bands` for the pooled band it falls back to, `financial_math` for every conversion. Nothing new is fitted.

### A. The scaled band (front-end items 1, 2, 4)

- **Where.** With `scaled=True`, every forecast quarter gets a third `Band` with `pool="scaled"`, after `pooled` and `own` (quarters past 4 get it with `beyond_horizon`, like the other two). Horizons 1–4 are drawn in one call of `scaled_ranges.scaled_ranges` (one generator, horizons in order, as M9's `ranges`) on the same samples as the other two (the forecast repeated n times for a baseline call, the simulation's samples for a shocked one), with the seed `range_seed("<run_id or sim_id>:<basis>", "scaled")`, the same key form as the call's other two bands. (It does not draw like the scaled-test row of an origin on the same date: those are keyed by the origin's id.)
- **Kind.** `kind = "scaled"` when the run's company has a scale for both items at that horizon on the run's date (at least 12 own pairs on 8 distinct quarters, #125) and the rescaled pool has at least 20 pairs. Otherwise **the fallback, fixed here before any result: M9's pooled band of the same call**, copied number for number (its `n_errors` and `n_quarters` too), still under `pool="scaled"` but with `kind = "pooled"` and a coded note `scale_not_yet` in `Band.notes` with `horizon`, `reason` (`own_pairs`, `own_quarters` or `pool`, the first that fails in that order; no `item`, since both items' scales come from the same own pairs, so a company has both or neither), `n_own_pairs`, `n_own_quarters`, `min_own_pairs` 12, `min_own_quarters` 8, `n_pool`, `min_pool` 20. For `kind = "scaled"`, `n_errors` counts the rescaled pool's pairs and `n_quarters` its distinct company quarters. The 194 early quarters of #785 are this case. Why the pooled band and not the own band or no band: it is what the app shows today, it needs only 20 pairs, and the brief's rule is to show a range with its caveat rather than hide it. If the pooled band is missing too, the scaled band is missing (`kind = null`) with the pooled band's `no_history` code.
- **The scale** (`Band.scale`, `kind = "scaled"` only): per item `{value, raw, floor, unit, at_floor, n_pairs, n_quarters, typical_up, typical_down, typical_unit}`. `value` (after the floor), `raw` (the median absolute miss) and `floor` are in the misses' own unit, `unit`: `log_ratio` for revenue (M9's ln(actual / forecast)), `margin_fraction` for EBIT (0.005 is half a margin point). What the panel shows is `typical_up` and `typical_down` in `typical_unit`: for revenue, as a share of the forecast, `exp(value) − 1` above and `1 − exp(−value)` below (`financial_math.log_ratio_as_shares`, new; they differ, Exxon's 0.262 is +29.9% and −23.0%), unit `share_of_forecast`; for EBIT both equal `value`, unit `margin_fraction`.
- **The floor** (#785 item 3): when `raw < floor` for an item, a coded note `scale_at_floor` in `Band.notes` with `item`, `horizon`, and the floor and the raw scale both as `typical_up`/`typical_down` would give them: `floor_up`, `floor_down`, `raw_up`, `raw_down`, `typical_unit` (Walmart's EBIT floor reads 0.005, half a margin point; a test pins it). The floor stays as #125 fixed it (0.01 log points of revenue, 0.5 margin points of EBIT): lowering it is a new rule that changes the range and would need its own test before results, and the front-end team asked only that it be said. Whether Walmart's EBIT should get a lower floor stays open on #785.

### B. A very wide range (front-end item 3, #785 item 2)

A coded note `range_very_wide` on a band, **rule fixed here before any result:** the revenue p10–p90 width is at least half of the centre revenue (the forecast for a baseline call, the samples' median for a shocked one): `(p90 − p10) / centre ≥ 0.5`, computed by `financial_math.relative_width` (new). A centre at or below zero is never flagged (no share can be read). Params: `p10`, `p90`, `centre`, `width_share`, `threshold` 0.5, `item` "revenue", `horizon`. (The track record's `width` reads p50 instead; for a baseline band p50 and the forecast differ only by the draw.)

- **Why 0.5.** An 80% range wider than half the quarter's revenue spans roughly a quarter above to a quarter below the forecast, so the forecast's point value carries little information; the front-end's sentence ("tómalo como una medida de la incertidumbre, no como una estimación fina") fits that case. The threshold is a teaching line, not a statistical test, and is said to be Warren's own rule.
- **Revenue only.** The front-end's sentence is about revenue in money. An EBIT range is wide whenever revenue is, and a margin-point threshold would be a second rule with no case for it yet. Asked again if the screen needs it.
- It is set on every band that has one (pooled, own and scaled), since the rule is about the numbers shown, not the method; with `scaled=False` no band gets it, so today's output is unchanged.
- **It also fires on ranges that are too wide for what they cover** (analyst, on the dec.08 snapshot: Caterpillar 0.51–0.85 on every date checked and Coca-Cola 0.43–0.90 in 2021–2023, both over-covered in #125). The note says the range is wide, not that the company is unforecastable; the screen must show the company's own record beside it (item 6), which says when the range was wider than needed. The front-end's sentence should be checked against that (said on #785).

### C. A streak (front-end item 5): moved to part 2

Not built here. The rule as first drafted (sign of each fiscal quarter's mean miss over every horizon, at least 4 in a row) was checked by the analyst on the dec.08 snapshot, monthly from 2021-01 to 2026-11: a streak was in force on 506 of 1,120 company-item-months (45%), because misses from overlapping origins are strongly autocorrelated (Diebold & Mariano 1995), and on 2024-08-15 it told J&J "the forecast was above" for four quarters that are the Kenvue change of basis. A rule that is on half the time, and that reads a change of basis as a miss, needs to be designed again with the front-end team (which forecast it speaks of, leaving flagged pairs out, a size threshold, how often it may fire), before any result. Recorded on #785 for part 2.

### D. The scaled range's track record (front-end item 6)

With `scaled=True`, `coverage` gains cells with `pool="scaled"` (all companies, this company; revenue, EBIT), counted exactly as M9's cells (`coverage_cells`: origins from 2021-01-01 and before the run's date, actuals filed by it, the cluster bootstrap, `few_scored`). Each origin's row under the scaled pool is its scaled row (`scaled_ranges.subject_rows`, drawn on `R.baseline_samples`, as #125's test), or, where that has no range, **its pooled row relabelled `scaled`** (rule A), so the record is of the range the screen would show. Each scaled cell gives `n_fallback`, how many of its rows are pooled rows (analyst, professor, front-end: no company has a scale at h3 and h4 before 2021-05). A shocked call gets the same cells under `coverage_is_baseline`. The origins' scaled rows are kept in memory beside their pooled rows (`_origin_rows`, #477, a second entry per origin beside its pooled rows), so a second call costs nothing more.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor; the front-end lead on *Product impact*. Exit: review recorded below.

**Step 1. The scaled band, its kind, scale, floor and the very-wide note** (`run_ranges.bands(..., scaled=True)`, `Band.kind`, `Band.scale`, `financial_math.log_ratio_as_shares`, `financial_math.relative_width`). Tests: with `scaled=False` the numbers equal today's (the existing tests stand unchanged); the scaled band equals `scaled_ranges.scaled_ranges` called with the same samples and seed; 11 own pairs gives `reason=own_pairs`, 7 quarters `own_quarters`, a pool under 20 `pool`, each with the pooled band's numbers; no pooled band either gives `no_history` and `kind` null; kinds can differ by horizon in one call; quarters past 4 get a third `beyond_horizon` band; `scale_at_floor` fires under the floor and not at it, and Walmart-like EBIT reads 0.005; property tests that `log_ratio_as_shares` gives back the ratio both ways and `typical_down < typical_up`; very wide at exactly 0.5 fires and just under does not, never on a centre ≤ 0, revenue only, the shocked centre is the samples' median; shocked samples give a scaled band on the shocked seed. Exit: `pytest -q`, ruff green.

**Step 2. The scaled track record** (`coverage_cells` over the scaled pool, `_origin_rows` keeping scaled rows). Tests: the scaled cells count the same rows as the pooled ones where nothing falls back; a fallen-back origin is scored on its pooled row and counted in `n_fallback`; a second call reads the kept rows; the CLI (`ranges run --scaled`) and `to_dict` round-trip through JSON. Exit: green.

**Step 3. Real run.** On the restored snapshot: `run_ranges(..., scaled=True)` on the latest stored run of each company and on the stored runs dated 2021 to 2026; record per company the kind, the scale and its floor, how many bands are very wide, and the scaled track record against #125's figures on comparable quarters; the time per call cold and warm. Exit: results written below, whichever way they fall.

## Alternatives considered

- **Make the scaled band the default.** Rejected for now: the app's coverage figures and its range would change under a screen the owner has not seen, and the front-end team asked for the switch to be theirs, with the next screen sign-off.
- **Store the scaled pool first (part 2) and read it here.** `run_ranges` builds M9's pools in memory today, so the stored pool is not on the app's path; it is for reproduce and the evaluation reports, which do not block the screen.
- **Fall back to the own band, or show no range.** The own band needs only 12 pairs but is M9's weakest (not calibrated per company); no range hides the forecast's uncertainty, which the brief rejects.
- **A very-wide rule relative to the company's history (a width above its usual).** Says "wider than usual", not "too wide to read"; Exxon's range is always wide, and that is the case the front-end asked about.

## Files to change

- `domains/evaluation/run_ranges.py` (the opt-in, `Band.kind`, `Band.scale`, the notes, the scaled cells), `domains/analysis/financial_math.py` (`log_points_as_share`, `relative_width`), `domains/evaluation/__main__.py` (`ranges run --scaled`)
- `tests/evaluation/test_run_ranges_scaled.py` (new), property tests for the two functions in `tests/analysis/`
- this doc; then `docs/versions.md`, `docs/team-sync.md`, the #785 comment on merge

## Product impact

Additive and opt-in. Without `scaled=True`, no call, field, code or text the app reads changes, and no number on any screen moves. With it, `run_ranges` adds: a `scaled` band per quarter with `kind` and `scale`; notes `scale_not_yet`, `scale_at_floor` and `range_very_wide` (on every band); and `scaled` coverage cells with `n_fallback`. These serve brief Q5's "¿Qué tan seguro?" panel. Q6 (the track record screen) still scores M9's pooled range; moving it to the scaled pool goes with part 2, so the two screens never disagree through the front-end team's answer on #785. Each new code needs a Spanish sentence before it is shown (the front-end team's drafts are on #785). Switching the shown range is the front-end team's, with the owner's sign-off.

## Design review

dec.09.2026, on the first draft.

- **Explainer** (4 blockers, all taken): `exp(s) − 1` is a share of the forecast, not of revenue (unit renamed `share_of_forecast`); fallen-back rows in the scaled cells are relabelled and counted (`n_fallback`); quarters past 4 get a third band; the "unchanged" claim now says two null fields appear. Gaps taken: one call over horizons, the band's `pool` and `kind` on fallback and when missing, `n_errors` for each kind, the floor's units, a centre ≤ 0, where scaled origin rows are kept, shocked calls' cells.
- **Analyst** (NO-GO on 3, all taken): the streak counted J&J's Kenvue quarters as misses and the "one in eight" claim was false on the data (45% of company-item-months), so the streak moves to part 2 to be redesigned; the seed claim was wrong (runs are keyed by run id, origins by origin id) and is dropped. Ideas taken: `typical_up`/`typical_down`, `n_fallback`, kinds by horizon tested. Idea 4 (very wide fires on Caterpillar and Coca-Cola, which are over-covered) is recorded in B and on #785, not a rule change: changing the rule after seeing it fire would fit it to results.
- **Professor** (GO after one blocker, taken): EBIT units were ambiguous (now `margin_fraction`, a test pins 0.005). Suggestions taken: "a quarter" not "a third"; the independence claim dropped; both directions of the typical miss; fallback counts. Ideas (shrinking the scale toward the pool instead of a hard switch; a tracking signal and a sharpness lesson for the app) filed as backlog.
- **Front-end lead** (4 blockers, all taken): a `reason` on `scale_not_yet` (an `item` too was asked; not added, since a company has both scales or neither: said on #785), and where it sits; `unit` vs `typical_unit`; `floor` in one unit per name; brief Q5, not Q3. Ideas: Q6 on the scaled pool with part 2 (said above); `n_fallback` (taken); lessons with `warren_rule` for the three codes (filed as backlog); `n_errors` stated (taken).

## Results

dec.09.2026, on the dec.08 snapshot (schema 26; restored, no migration). `run_ranges(..., scaled=True)` on 48 stored runs: the latest run of each company in each calendar year from 2021 to 2026 (6 per company, horizons 1–4, 192 scaled bands). The whole batch took 90 s (about 1.9 s a call, the scaled track record included); a repeat call on a 2026 run, with the origins' rows kept, 2.5 s. Nothing is stored.

**Kind.** Every one of the 192 scaled bands is `scaled`: on these dates every company has a scale at every horizon. The fallback is for earlier dates (no company has a scale at h3 and h4 before 2021-05, analyst) and for a company added later; in the track record it covers 194 of 2,065 rows (the early origins), the same 194 quarters #785 named.

**The company's typical miss** at quarter 1 (revenue as a share of the forecast, up / down; EBIT in margin points), latest 2026 run: Walmart 1.0% / 1.0%, 0.5 (the floor); P&G 2.3% / 2.2%, 1.3; Microsoft 3.0% / 2.9%, 4.6; J&J 3.4% / 3.3%, 3.3; Coca-Cola 5.4% / 5.1%, 6.1; Apple 8.8% / 8.1%, 3.5; Caterpillar 17.6% / 15.0%, 3.3; Exxon 29.6% / 22.8%, 7.6. Exxon's widest was 2022–2023 (44.7% / 30.9%).

**The floor** sets Walmart's EBIT scale on all 24 of its bands and its revenue scale on 4 (2021 and 2025 at the 1% floor); no other company reaches it. So `scale_at_floor` is a Walmart note in practice.

**Very wide** (revenue p10–p90 at least half the forecast):
- Scaled bands: Exxon 24 of 24 (0.96 to 3.78 times the forecast), Caterpillar 24 of 24 (0.57 to 1.60), Coca-Cola 7 of 24 (0.57 to 1.13, 2021–2022), Apple 1 (exactly 0.50); none for Microsoft, J&J, P&G or Walmart.
- Pooled bands: 2 of 24 for every company (0.51 to 0.52, quarter 4 of the 2021 run), which no screen shows with the flag today.
- As the analyst warned, the note fires on Caterpillar, whose scaled range is about right (91% inside below), and on Coca-Cola's early years, which were over-wide. The note says the range is wide, which is true; whether it is too wide is the track record's job, shown beside it.

**Track record** on the latest 2026 run (origins from 2021 to before 2026-10-30, 2,065 rows, 194 of them pooled fallback): all companies, revenue 81.2% inside (pooled 82.8%), EBIT 86.6% (pooled 83.9%), both `held`. Per company, revenue / EBIT, scaled against pooled:

| Company | Scaled revenue | Pooled revenue | Scaled EBIT | Pooled EBIT |
|---|---|---|---|---|
| Apple | 58.8% too narrow | 82.0% | 82.0% | 90.8% |
| Caterpillar | 91.3% | 70.9% | 90.2% | 99.6% too wide |
| J&J | 75.7% | 89.0% | 76.4% | 81.7% |
| Coca-Cola | 92.8% | 90.5% | 84.0% | 75.3% |
| Microsoft | 81.7% | 100% too wide | 96.6% too wide | 94.3% |
| P&G | 82.5% | 100% too wide | 85.6% | 93.5% |
| Walmart | 81.2% | 100% too wide | 94.1% | 100% too wide |
| Exxon | 84.6% | 28.3% too narrow | 84.3% | 35.4% too narrow |

Companies inside 65–95%: scaled 7 of 8 on revenue (Apple out) and 7 of 8 on EBIT (Microsoft out); pooled 3 of 8 and 5 of 8. This agrees with #125 (which used the stored build and only the common quarters) in direction and size: Apple's revenue is the one the scaled range gets wrong, for the reason v0.10.114 found (its forecast ran one way for years).

**What it means for the screen.** If the app switches to the scaled range, Exxon and Caterpillar always carry the very-wide note, Walmart always carries the floor note, Apple's own record says its revenue range has been too narrow, and the all-companies record moves from 82.8% to 81.2% on revenue and from 83.9% to 86.6% on EBIT. Said on #785 for the front-end team.

## PR review

- **Gatekeeper (PR #795), first pass: NO-GO** on one blocker: the doc promised an `item` param on `scale_not_yet` that the code does not return, and no test pinned the params. Fixed by dropping `item` from the doc (a company has both scales or neither, so it carries nothing) and a test that pins the whole params dict. Ideas taken: the function's name in Files to change, the cache sentence, an unused argument removed. Second pass: **GO** (650 tests of the touched areas, ruff clean), on condition CI is green.
