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

This part gives all six from `run_ranges`, **opt-in** (`scaled=True`), beside the pooled and own bands it already returns. Nothing the app reads today changes: without the flag the call returns exactly what it returns now, and the app picks bands by pool name (`webapp/answer.py`, `POOL = "pooled"`, on the F2 branch). Making the scaled range the one students see is the front-end team's switch, with the owner's sign-off on the screen.

**Left for part 2 (stays open on #785):** a stored `scaled` pool in `range_results`, built and checked by `ranges reproduce`, so the evaluation reports carry it like M9's pools. The app does not need it (it reads `run_ranges`, which builds ranges in memory, as it does for M9's pools today).

## The method

Every range number comes from code that already exists and is tested: `scaled_ranges.scaled_ranges` (v0.10.113) for the band, `run_ranges.bands` for the pooled band it falls back to, `financial_math` for every conversion. Nothing new is fitted.

### A. The scaled band (front-end items 1, 2, 4)

- **Where.** With `scaled=True`, each forecast quarter 1–4 gets a third `Band` with `pool="scaled"`, after `pooled` and `own`. It is drawn on the same samples as the other two (the forecast repeated n times for a baseline call, the simulation's samples for a shocked one), with the seed `range_seed("<subject>:<basis>", "scaled")`, the form `scaled_ranges.subject_rows` uses, so a run made on an origin's date and the scaled-test rows of that origin draw alike.
- **Kind.** `kind = "scaled"` when the run's company has a scale for both items at that horizon on the run's date (at least 12 own pairs on 8 distinct quarters, #125) and the rescaled pool has at least 20 pairs. Otherwise **the fallback, fixed here before any result: M9's pooled band of the same call**, copied number for number, with `kind = "pooled"` and a coded note `scale_not_yet` (`horizon`, `n_pairs`, `n_quarters`, `min_pairs` 12, `min_quarters` 8). The 194 early quarters of #785 are this case. Why the pooled band and not the own band or no band: it is what the app shows today, it needs only 20 pairs, and the brief's rule is to show a range with its caveat rather than hide it. If the pooled band is missing too, the scaled band is missing with the pooled band's `no_history` code.
- **The scale** (`Band.scale`, `kind = "scaled"` only): per item `{value, raw, floor, unit, at_floor, n_pairs, n_quarters, typical_miss}`. `value` is the scale used (after the floor), `raw` the median absolute miss itself, both in the misses' own units (revenue: log points; EBIT: margin points as a fraction). `typical_miss` is what the panel shows: for revenue the miss as a share of revenue, `exp(value) − 1` (`financial_math.log_points_as_share`, new, the inverse of the log ratio M9 stores), unit `share_of_revenue`; for EBIT the value itself, unit `margin_points`.
- **The floor** (#785 item 3): when `raw < floor` for an item, a coded note `scale_at_floor` (`item`, `horizon`, `floor` and `raw` in the `typical_miss` units, `unit`). The floor stays as #125 fixed it (0.01 log points of revenue, 0.5 margin points of EBIT): lowering it is a new rule that changes the range and would need its own test before results, and the front-end team asked only that it be said. Whether Walmart's EBIT should get a lower floor stays open on #785.

### B. A very wide range (front-end item 3, #785 item 2)

A coded note `range_very_wide` on a band, **rule fixed here before any result:** the revenue p10–p90 width is at least half of the centre revenue (the forecast for a baseline call, the samples' median for a shocked one): `(p90 − p10) / centre ≥ 0.5`, computed by `financial_math.relative_width` (new). Params: `p10`, `p90`, `centre`, `width_share`, `threshold` 0.5, `item` "revenue", `horizon`.

- **Why 0.5.** An 80% range wider than half the quarter's revenue cannot tell a normal quarter from one a third larger or smaller, so the forecast's point value carries little information; the front-end's sentence ("tómalo como una medida de la incertidumbre, no como una estimación fina") fits that case. The threshold is a teaching line, not a statistical test, and is said to be Warren's own rule.
- **Revenue only.** The front-end's sentence is about revenue in money. An EBIT range is wide whenever revenue is, and a margin-point threshold would be a second rule with no case for it yet. Asked again if the screen needs it.
- It is set on every band that has one (pooled, own and scaled), since the rule is about the numbers shown, not the method; with `scaled=False` no band gets it, so today's output is unchanged.

### C. A streak (front-end item 5)

A coded note `forecast_streak` on the call (one per item that has one), **rule fixed here before any result:**

- **Quarters counted.** The run's company's pairs known on the run's date (actuals filed on or before it), every horizon. Each distinct fiscal quarter gets the sign of the mean of its misses for the item (revenue log ratio, EBIT margin points; negative means the forecast was above what was reported). M9 stores misses as `actual` against `forecast`, so the sign is read from them with no new number.
- **The streak** is the run of quarters, ending at the latest such quarter, whose signs are equal and non-zero, each the fiscal quarter right after the one before (a missing quarter ends it; a mean of exactly 0 ends it).
- **Minimum: 4 quarters**, a fiscal year. Fixed from #785's own data, not from this part's results: v0.10.114's one-sided years needed at least 3 quarters, and Apple's streaks ran 4 or more quarters (FY2021 all above, FY2023 to FY2024Q3 all below). Under no bias, four quarters of one sign come about one time in eight; the note says the run, it does not test it.
- **Params:** `item`, `direction` (`forecast_above` or `forecast_below`), `n_quarters`, `first_period`, `last_period`, `min_quarters` 4, `n_misses` (pairs behind it). The English text says the forecast was above (or below) what the company reported in each of the last n reported quarters.

### D. The scaled range's track record (front-end item 6)

With `scaled=True`, `coverage` gains cells with `pool="scaled"` (all companies, this company; revenue, EBIT), counted exactly as M9's cells (`coverage_cells`: origins from 2021-01-01 and before the run's date, actuals filed by it, the cluster bootstrap, `few_scored`). Each origin's scored row is its scaled row, or **its pooled row where the scaled band fell back** (rule A), so the record is of the range the screen would show. The origins' scaled rows are kept in memory per process like their pooled rows (`_origin_rows`, #477), so a second call costs nothing more.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor; the front-end lead on *Product impact*. Exit: review recorded below.

**Step 1. The scaled band, its kind, scale and floor** (`run_ranges.bands(..., scaled=True)`, `Band.kind`, `Band.scale`, `financial_math.log_points_as_share`). Tests: with `scaled=False` the result equals today's to the bit (the existing tests stand unchanged); the scaled band equals `scaled_ranges.scaled_ranges` called with the same samples and seed; 11 own pairs, or 7 quarters, gives `kind="pooled"` with the pooled band's numbers and `scale_not_yet` with the counts; a pool under 20 rescaled pairs falls back too; no pooled band either gives `no_history`; `scale_at_floor` fires when the raw scale is under the floor and not at it; `typical_miss` for revenue is `exp(s) − 1`; a property test that `log_points_as_share` inverts `log_ratio`; shocked samples give a scaled band on the shocked seed. Exit: `pytest -q`, ruff green.

**Step 2. Very wide and the streak** (`financial_math.relative_width`, `range_very_wide`, `forecast_streak`). Tests: a width of exactly half the centre fires, just under does not; revenue only; the shocked centre is the samples' median; a streak of 4 fires and 3 does not; a gap quarter or a zero mean ends it; quarters filed after the run's date are not counted; the streak ends at the latest known quarter (an older run of 6 followed by one of the other sign gives none); both items independently; a fiscal-year turn (FY2023Q4 → FY2024Q1) continues it. Exit: green.

**Step 3. The scaled track record** (`coverage_cells` over the scaled pool, `_origin_rows` keeping scaled rows). Tests: the scaled cells count the same rows as the pooled ones where nothing falls back; a fallen-back origin is scored on its pooled row; a second call reads the kept rows; the CLI (`ranges run --scaled`) and `to_dict` round-trip through JSON. Exit: green.

**Step 4. Real run.** On the restored snapshot: `run_ranges(..., scaled=True)` on the latest stored run of each company and on the stored runs dated 2021 to 2026; record per company the kind, the scale and its floor, how many bands are very wide, any streak, and the scaled track record against #125's figures on comparable quarters; the time per call cold and warm. Exit: results written below, whichever way they fall.

## Alternatives considered

- **Make the scaled band the default.** Rejected for now: the app's coverage figures and its range would change under a screen the owner has not seen, and the front-end team asked for the switch to be theirs, with the next screen sign-off.
- **Store the scaled pool first (part 2) and read it here.** `run_ranges` builds M9's pools in memory today, so the stored pool is not on the app's path; it is for reproduce and the evaluation reports, which do not block the screen.
- **Fall back to the own band, or show no range.** The own band needs only 12 pairs but is M9's weakest (not calibrated per company); no range hides the forecast's uncertainty, which the brief rejects.
- **A very-wide rule relative to the company's history (a width above its usual).** Says "wider than usual", not "too wide to read"; Exxon's range is always wide, and that is the case the front-end asked about.
- **A streak test (a runs test or a sign test p-value).** Students need the run in plain words; a p-value would imply a test the note does not make. The minimum length is the only threshold.

## Files to change

- `domains/evaluation/run_ranges.py` (the opt-in, `Band.kind`, `Band.scale`, the notes, the scaled cells), `domains/analysis/financial_math.py` (`log_points_as_share`, `relative_width`), `domains/evaluation/__main__.py` (`ranges run --scaled`)
- `tests/evaluation/test_run_ranges_scaled.py` (new), `tests/analysis/` property tests for the two functions
- this doc; then `docs/versions.md`, `docs/team-sync.md`, the #785 comment on merge

## Product impact

Additive and opt-in. Without `scaled=True`, no call, field, code or text the app reads changes, and no number on any screen moves. With it, `run_ranges` adds: a `scaled` band per quarter with `kind` and `scale`; notes `scale_not_yet`, `scale_at_floor`, `range_very_wide` (on every band) and `forecast_streak` (on the call); and `scaled` coverage cells. These serve brief Q3 and Q6 (how sure the forecast is; how Warren's ranges have done) through the front-end team's answer on #785. Each new code needs a Spanish sentence before it is shown (the front-end team's drafts are on #785). Switching the shown range is the front-end team's, with the owner's sign-off.
