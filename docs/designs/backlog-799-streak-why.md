# Backlog #799 item 2: why the scaled range covers better during a streak

Issue: https://github.com/sonderbot-ar/warren/issues/799 · Branch `backlog-799-streak-why` · Follows v0.10.118 (`docs/designs/backlog-785-streak.md`, Results).

## Problem

v0.10.118 found that during a streak of one-way quarter-1 misses the scaled range covered **more** often, not less: revenue 89.5% on against 74.2% off (within companies, off − on −16.3 points, 90% interval −23.1 to −9.0), EBIT 89.3% against 85.2% (−1.9, −6.0 to +2.0). Its Results gave a reason that was not measured: a streak follows a stretch of misses in one direction, those misses have already widened the company's scale (#125) by the time four quarters have passed, so the misses that leave the range are mostly the first ones, before a streak exists.

That reason matters beyond the streak. If it holds, the scaled range is a range that learns late: it covers well once a company's forecasts have gone wrong for a while, and badly in the quarters when they start to go wrong. That is the honest thing to tell a student about it, and it decides whether #799 item 1 (a tracking signal or a bias correction) is worth building: a correction aims at exactly those first quarters.

This item measures the reason. It is information only: no rule, no forecast, no range, no stored row, no note and no shown number changes.

## The questions, fixed before results

All on the rows v0.10.118's test used (`streak.run_test`'s rows: the scaled range's track record cut at the newest actual's filing date, origins from 2021-01-01, horizons 1–4, every company), each with the same origin's **pooled** row (M9's band, `pool == "pooled"`, the band the scaled one resizes) and the company and item's streak on the origin's date (`streak.streak`, unchanged: `n` and on when `n ≥ 4`). Pairing as below.

**Q1. Is the scale wider during a streak?** For each row, `w = ln((p90 − p10) scaled / (p90 − p10) pooled)`: a log ratio of the two bands' money widths around the same forecast, so how much the scaled band widened (or narrowed) the pooled one (a pooled width of zero is an error). The within-company difference `on − off` of the mean `w`, weighted by each company's on rows (as v0.10.118's difference). Expected under the reason: above zero.

**Q2. Is the gain the scale's doing?** v0.10.118's coverage difference (off − on, within companies) for the pooled band on the same rows, set beside the scaled band's. The gap `G = D_pooled − D_scaled`, where `D = within-company (off − on) coverage`. If the scale explains why streaks cover better, the pooled band should not show the same gain, so `G > 0`. If the pooled band also covers better during streaks (G near 0), the reason is something else (for example, the misses during a streak are small, and any band holds them).

**Q3. Does the range miss most in a run's first quarters?** Each scored row's actual quarter gets its **run position** `k`: the number of same-sign quarter-1 misses ending at that quarter, walking back from it with the streak's own rule (`streak.streak` called with the date that quarter's quarter-1 rows were filed, so the quarter is the newest one reported and only flags public by then are read). `k` is a property of the quarter being scored, not of the origin, so a run's first miss is `k = 1` whatever the origin knew. Groups fixed here: **early** `k` 1–3, **late** `k ≥ 4`; `k = 0` (the quarter's own miss is zero, missing or a change of basis) is left out and counted. The within-company difference `late − early` of the scaled range's coverage, weighted by each company's early rows. Expected under the reason: above zero. The same for the pooled band, read beside it.

Each difference gets a 90% interval from the same cluster bootstrap as v0.10.118 (`streak.difference_interval`'s method: calendar quarter of the actual's period end, `backtest.BOOTSTRAP_DRAWS` 10,000 draws, `BOOTSTRAP_SEED`, the quarters resampled once per draw for every group and both bands together, so G's interval is paired by draw). The number of clusters is reported beside each interval: with about 20 calendar quarters, a percentile cluster bootstrap tends to be too narrow (Cameron, Gelbach & Miller 2008), so the intervals are read as a guide, not a test at an exact level.

Every difference is signed so that the reason predicts a positive value: Q1 on − off, Q2 G, Q3 late − early. `D` itself keeps v0.10.118's off − on.

**Two verdicts, each fixed here.**

- **"The scale explains the streak gain"** for an item when Q1's difference and the lower end of its interval are above zero, **and** Q2's G and the lower end of its interval are above zero.
- **"The range learns late"** for an item when Q3's scaled difference and the lower end of its interval are above zero. Only this verdict would let a lesson say the scaled range is weakest when a company's forecasts start to go wrong.

If a verdict is not met the Results say so and say what the measures show instead; no rule is tuned afterwards.

**Pairing.** A scaled row is paired with the pooled row of the same `subject_id`, horizon and item. A scaled row with no pooled partner is an error, not a silent skip. A fallback row (the scaled range had no own history and showed the pooled band) has `w = 0` and the same coverage on both bands; Q1 and Q2 are also reported without fallback rows (they are 2021 rows only, while each company's own scale builds up).

**Also reported, not judged:** coverage by the streak on the origin's date (`n = 0`, `n` 1–3, `n ≥ 4`), with the `n = 0` rows split by `ended_by`; Q1–Q3 per company, without Apple, and on horizon 1 only (one origin's forecast is scored by about 3 origins × 4 horizons, so the rows overlap heavily; horizon 1 alone is the least overlapped reading); rows per group, fallback rows per group, and the number of clusters.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor. Exit: review recorded below.

**Step 1. The measures** (`domains/evaluation/streak_why.py`: pairing, `run_position`, the within-company differences and one paired cluster bootstrap for all of them, `run_why`, `render`; `python -m domains.evaluation ranges streak-why [--out FILE]`). Reuses `streak.h1_rows`, `streak.streak`, `streak.within_difference` and `run_ranges.basis_flag_dates`. Tests on synthetic rows: a scaled row is paired with its own subject's pooled row and never another's, and a missing partner raises; a fallback row has `w` 0; the within-company differences ignore a company with only one group and weight by the stated group; with the same rows on both bands `G` is exactly 0 and so is its interval; a pooled band that misses everything while the scaled band holds gives `G` the expected value; the run position of a quarter is counted from that quarter, not from the origin, and a flag dated after the quarter's filing is not read; a `history_cut` state is never counted as a run; the groups split as fixed; each verdict needs its conditions; the report renders every number; nothing is written to the database. Exit: `pytest -q`, ruff green.

**Step 2. Real run** on the restored snapshot, after `python -m domains.evaluation ranges streak-test` reproduces v0.10.118's stored result. Exit: results written below, whichever way they fall, posted on #799.

## Alternatives considered

- **A regression of coverage on `n` and the scale** (a logit with company effects). Tells the same story in one model but is harder to read and to teach than three differences, and with eight companies its standard errors rest on the same few clusters. Not taken.
- **Splitting by the size of the first misses** (the issue's wording: "the first large one-way misses against later ones"). Needs a size threshold chosen now, which is a second knob; Q3's run positions ask the same question without one.
- **Q3 by the streak on the origin's date** (the first draft). A run's first miss is scored from origins that still saw `n = 0` or an opposite run, so it lands in the wrong group (analyst); kept as a reading only.
- **A moving-block bootstrap** over consecutive quarters (analyst), for the slow-moving scale. Kept the clustering every range report uses, with the cluster count and a horizon-1 reading as checks.
- **The interval score** (Gneiting & Raftery 2007), which charges for width as well as misses (professor). Useful, but a different question (is the extra width worth it); filed as an idea.
- **Recomputing the scale without the streak's own misses** (a counterfactual scale). Would show directly what the range would have been, but builds a second scale rule only for a diagnosis. Q2 gets most of the way with the band that already exists.

## Files to change

- `domains/evaluation/streak_why.py` (new), `domains/evaluation/__main__.py` (`ranges streak-why`)
- `tests/evaluation/test_streak_why.py` (new)
- this doc; then `docs/versions.md`, `docs/team-sync.md`, a comment on #799

## Product impact

None on screen and no output added to `run_ranges`: a report only. It informs the front-end's call on the streak (#785): if the reason holds, the honest sentence about the scaled range is that it catches up after a company's forecasts go wrong, which is a lesson the front-end may want for *¿Por qué?*. No brief question changes; no output is renamed or removed.

## Results

dec.09.2026, on the dec.08 snapshot (schema 26, restored; misses filed to 2026-11-02, errors sha256 `4a6dc9f654a5`). `ranges streak-test` first reproduced v0.10.118's stored result exactly (revenue 89.5% / 74.2%, −16.3 points, −23.1 to −9.0; EBIT 89.3% / 85.2%, −1.9). `ranges streak-why` takes 15 s; 2,076 rows per item, 25 calendar-quarter clusters.

**v0.10.118's reason is wrong. The scaled band is wider during a streak, but that is not why it covers better: the pooled band, which never looks at the company's own record, covers better during a streak by the same amount.** Neither verdict is met for either item.

| Item | Q1: scaled width against pooled, on − off | D scaled (off − on) | D pooled (off − on) | Q2: G | Q3: scaled, late − early | Scale explains | Learns late |
|---|---|---|---|---|---|---|---|
| Revenue | ×1.18 (×1.10 to ×1.26) | −16.3 pts (−23.1 to −9.0) | −16.6 pts (−22.0 to −10.8) | −0.3 pts (−7.7 to +6.9) | +5.5 pts (−3.9 to +14.8) | no | no |
| EBIT | ×1.01 (×0.96 to ×1.08) | −1.9 pts (−6.0 to +2.0) | +0.7 pts (−4.2 to +5.6) | +2.7 pts (−2.8 to +8.0) | +1.1 pts (−11.1 to +10.4) | no | no |

- **Q1 holds for revenue:** during a streak the scaled band is about 18% wider, relative to the pooled band, than otherwise. So the scale does widen after one-way misses, as the reason said.
- **Q2 fails:** the pooled band's within-company gain during a streak (−16.6 points) is the same as the scaled band's (−16.3). Whatever makes streak quarters easier to cover, any band sees it. The same without fallback rows (G −3.7), without Apple (+0.4) and on horizon 1 (+2.1). Per company it differs: for P&G and Walmart the pooled band held every revenue quarter, so their gain is the scale's (G +25.9 and +22.7 points); for Caterpillar the pooled band gained 44 points during streaks and the scaled band only 2.
- **Q3 is not met on all rows** (+5.5 points, interval crosses zero). On horizon 1 alone, a reading not judged, it is large: the scaled range covered 17.2 points more in a run's fourth or later quarter than in its first three (+9.2 to +25.3), and the pooled band 8.5. This is Christoffersen's (1998) independence question: on the forecast made one quarter ahead, the range's misses do bunch at the start of a run. Over all horizons the bunching is too weak to claim.
- **EBIT on horizon 1** (a reading): G +7.2 points (−0.5 to +14.7), the only hint for EBIT that the scale does some of the work; not judged.
- **Why streak quarters are easier, then, is still not measured.** Two candidates, for a later item if anyone needs it: the misses during a streak may be smaller than the ones that start or end it, or streaks may fall in the years when every company's misses, and so the pooled band, were widest. Neither is tested here.
- **Caveats.** About 25 clusters: the intervals are a guide (Cameron, Gelbach & Miller 2008). Rows overlap (about 3 origins × 4 horizons score each quarter). 24 revenue and 36 EBIT rows are on a change-of-basis quarter (`k` 0) and left out of Q3.

**What it means.** For the screen: there is still no ground to say the scaled range is weakest when a company's forecasts start to go wrong, except as a horizon-1 reading; no lesson should claim it. For #799 item 1 (a tracking signal or a bias correction): the argument that the scaled range already catches up on its own is weaker than v0.10.118 suggested, because its gain during streaks is not its own. The full report is `data/reports/eval/streak_why_2026-11-02.md` (not committed; rebuilt by the command).

## Design review

dec.09.2026, on the first draft.

- **Explainer:** its blockers 1–3 (no `streak.py`, no scaled range, no row source) came from reading a stale checkout (v0.10.110); rejected with that reason, the code is on `main` from v0.10.117–118. Blocker 4 taken: the draws are `backtest.BOOTSTRAP_DRAWS` (10,000), not 2,000. Gaps taken: a zero pooled width and a missing partner are errors; G's interval is paired by draw; "above zero" means the point and the interval's lower end; the calendar quarter is of the period end; a snapshot reproduce check before Step 2; overlap affects every measure, so the horizon-1 reading covers all three.
- **Analyst (NO-GO on 1, taken):** the first draft's verdict allowed a "learns late" sentence that only the unjudged Q3 spoke to, and Q3 grouped rows by the origin's streak, which puts a run's first miss in `n = 0`. Now two verdicts, and Q3 is judged on the scored quarter's own run position. Suggestions taken: `n = 0` split by `ended_by`; pairing on `subject_id`, error on a missing partner; fallback rows counted and left out in a second reading; a horizon-1 reading; the width as a log ratio of money widths; one sign convention. Exxon's cut: not live today (`successor_linked`), a test that `history_cut` never counts as a run.
- **Professor (GO):** suggestions taken: the number of clusters reported with the few-clusters caveat (Cameron, Gelbach & Miller 2008); Q3 named as Christoffersen's (1998) independence question in the Results. Ideas: the interval score (alternatives), a wild cluster bootstrap for every range report (backlog), a *¿Por qué?* card if the range learns late (front-end).

## PR review

- **Gatekeeper (PR #801): GO** (evaluation tests and ruff green; the real run reproduced every figure in the Results; the database's SHA-256 unchanged by the run). Idea 2 taken (EBIT's horizon-1 gap above). Idea 1, a property test of `financial_math` that fails at random on a subnormal miss (5e-324 underflows to 0), filed as backlog: fixing it touches an invariant test, so it goes with its reason. Idea 3 (per-company verdicts on 200 draws) noted: the report labels them.
