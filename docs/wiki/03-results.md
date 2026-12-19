# 3. What was built and what it showed

Every number here comes from the repo's `docs/versions.md`, `docs/phase1-review.md` and the design docs' results sections, and each batch it cites reproduced to the cent from stored data.

## The headline

**Does reading the news make Warren's fundamentals forecasts better? Not shown, twice.**

- M8, 26 hand-picked event dates: AI shocks (company name masked) cut revenue error 2.1% and EBIT error 1.5% on average. Cases better / worse / unchanged: revenue 8 / 6 / 12 (sign test p 0.79), EBIT 10 / 8 / 8 (p 0.82). Every 90% interval includes zero.
- M10, 163 calendar-picked cases on 22 dates (7 after the AI's training cutoff), scored one vote per date under a rule fixed before the run: masked revenue +0.4% skill (8 / 6 / 8 dates, p 0.79), EBIT +0.6% (10 / 7 / 5, p 0.63). Not shown. Every point estimate leans the right way, all under 1%.
- The trap M10 avoided: counted case by case, masked EBIT would have "passed" (22 better / 9 worse, p 0.029). Counted by date, as pre-registered because cases on one date share one news week, it doesn't.
- After the cutoff the lean is about ten times larger (masked d −0.31 revenue, −0.25 EBIT points) but on 7 dates, carried by a handful of cases (Caterpillar 2026-08-15, three Apple dates, two J&J dates). Worth re-testing as post-cutoff dates accumulate; not a finding.

## By milestone

**M1 point-in-time fundamentals (v0.1).** SEC companyfacts ingested for the 8 companies with filing dates; data-quality reports; every gap explained. Lesson: companyfacts is incomplete in systematic ways (see `02-architecture.md`).

**M2 DCF (v0.2).** A baseline DCF for every company on any date from 2019-03, 160 of 160 runs rebuilt to the cent. The old terminal-value warning fired on almost every run; the new one (WACC − g < 3 points) fired on 11 of 40, the steady low-beta names (Coca-Cola, P&G) whose Gordon terminal value was 85–92% of EV. That drove the switch to the value-driver terminal value.

**M3 evaluation harness (v0.3).** On 24 cases, median revenue miss 5.6% vs 7.5% for "same quarter last year"; EBIT 3.17 vs 4.16 margin points. Better on medians, but it beat the naive rule only about half the time case by case. Worst: Exxon 2020, off by more than 100% as oil collapsed. A reviewer caught J&J being scored against a figure restated a year later (30% error that was really 10%).

**M4 shocks and Monte Carlo (v0.4).** Shocks with time shape and range; guidance turned into shocks by code. On three cases: Microsoft revenue miss 2.4% → 1.5%, P&G 5.2% → 3.2%, Coca-Cola 20% → 20.4%; EBIT slightly worse in all three. Coca-Cola's baseline was 20–30% off because it extrapolated three years of shrinking sales during refranchising into a growth year. Microsoft's actual revenue fell below even its own lowered guidance, so reading guidance ranges as p10–p90 makes them too narrow.

**M5 news (v0.5).** All 26 case windows: about 17,000 files, 392,000 company mentions. Headline rule: precision 18% → 72% pooled (Microsoft 90%, Coca-Cola 52%), 0–5% of real stories lost (Apple 20%). Owner accepted 72% and handed the judgment to the AI.

**M6 LLM steps (v0.6).** 654 event labels, all valid once the API forced answers from the list (made-up labels had been half the answers); same label in 9 of 10 repeat runs; headline-about-company precision 0.90. 52 proposal sets (26 cases × masked/named): 36 proposed shocks, 16 said "nothing material". Cost about $5.81. A real bug found in review: each date read the top stories of *every* stored week for that company (Walmart's 2022 profit warning buried under 2019 stories); fixed and re-run.

**M7 one-command pipeline (v0.7).** Any company and date, filings to report. Rerun of Microsoft 2022 cost 0 AI calls (all reused); a new Walmart date cost about 4 cents and 670 news files in 5.5 minutes. Uncomfortable aside: Walmart's baseline value was about $27 a share vs a market price of about $98, a sign of how conservative the valuation rules are (never investigated as a pattern).

**M8 backtest and Phase 1 review (v0.8).** See the headline. Also:
- *What helped:* news about this quarter's business. Apple's China lockdown warning (2022-11, revenue error 7.5 points lower), Caterpillar's outlook cut (2019-10, 13 points), the 2020 oil price war (Exxon, 2–4 points), Coca-Cola buying BodyArmor, P&G's raised outlook.
- *What hurt:* mergers. Microsoft/Activision 6.8 points worse; Exxon/Pioneer 12 points worse. Shock size came from how much revenue growth usually moves (σ × size class), not from the size of the target, and nothing tied the start to the closing date (the Pioneer shock started one or two quarters before the May 2024 close). Also non-material news (J&J's vaccine pause, a small part of sales) and wrong timing (Apple's Feb 2020 warning applied a quarter late).
- *Direction:* right on up/flat/down 61% → 65% (masked) for revenue, but "always up" scores 74%. For EBIT the forecast does beat its base rate.
- *Bands:* only 12–25% of actuals inside p10–p90, against 80%, because the band covered only the shock-size uncertainty, not the baseline's own error.
- *Guidance shocks:* EBIT slightly worse on all 3 guidance cases.
- *Named vs masked:* named did slightly better everywhere, which is what memory of the outcome would look like, but every case predates the AI's cutoff so it can't be separated from distraction.
- *The baseline is the bigger problem:* against the naive forecast it wins on medians (revenue 6.1% vs 7.2%) but loses on the mean (skill −17%) because of a few huge misses, nearly all Exxon: the June 2020 quarter missed by 121–129%, 2023 ran 53% high after the 2022 price spike. A growth-extrapolating baseline can't see commodity prices.

**M9 honest ranges (v0.9).** Ranges from Warren's own past misses, point in time. On 2,033 held-out quarters per item: revenue coverage 83.1% (met on average), EBIT 84.8% (failed: too wide, by under a point). On the 26 cases the baseline range now covers 79% / 87% (from 0%) and the AI variants 75–85% (from 13–23%), with better mean interval scores. Bad news: pooled across companies it is wrong for half of them. Exxon 23% coverage (far too narrow), Microsoft, P&G and Walmart 100% (far too wide; Walmart's range ran −16% to +27% around a forecast that usually misses by 3.5%, worse than no range). Coverage by year is not flat: 2021 revenue 57% (the rebound came after a window full of 2020 misses).

**M10 more dates (v0.10.0).** See the headline. Also the *memory test*: before the cutoff, naming the company helped revenue slightly; after it, naming hurt both items. That is the pattern half-remembered outcomes would leave, and supports keeping masked as the headline variant. The baseline's range held 83% / 85% of grid quarters.

## Later engine work worth knowing (v0.9.x and v0.10.x patches)

- **Track record per company (v0.9.14, v0.9.43).** Against "same quarter last year", Warren clearly wins on Microsoft and Walmart revenue and Microsoft and J&J EBIT, and clearly loses on Exxon revenue (closer on 3 of 28 quarters). Against a tougher rival (seasonal random walk with drift), the Microsoft and Walmart revenue wins are no longer shown, and the drift model beats Warren on P&G revenue and Microsoft EBIT.
- **Scaled ranges (v0.10.113).** Rescale each pooled miss by the ratio of the target company's typical miss to its own company's. Companies inside 65–95% coverage: revenue 3 → 5, EBIT 3 → 7; Walmart's range narrows from ~39% to ~6% of revenue and still holds 79%; Exxon 29% → 94% (but 1.8× revenue wide); Apple drops to 59% (too narrow). Better by the pre-set rule; never made the shown range.
- **Bias correction (v0.10.125).** Shifting a forecast by last year's average miss: not met. Helps a little one quarter ahead (revenue +8.5%, interval crosses zero), hurts badly at four quarters (−41% to −47%). About half of last year's miss carries over.
- **Do misses come in runs? (v0.10.164).** Kupiec and Christoffersen tests: the pre-set gate is just met; 4 of 16 pooled cells show misses in runs, all starting in fiscal 2021.
- **News grouping check (v0.10.141), the check M5 promised and never did:** 7% wrong merges (all stock-holding notices, since filtered), 16% wrong splits (above the 10% trigger; one story can take two or three of the AI's 15 slots). Fix options went to the owner on dec.15 and were never answered: a local embedding model, the AI groups stories, or leave it.
- **Hindsight re-score (v0.10.61).** Re-running every monthly forecast under the improved filing-reading rules barely moved anything: revenue mean absolute error 10.67% → 10.60%; EBIT 5.42 → 5.44 points. Two months of data-reading fixes made the reported figures more correct but did not make forecasts better.
- **Tax tables (v0.10.168, v0.10.170).** Reading the 10-K tax reconciliation as printed (from the SEC's notes data sets) makes 136 of 150 company-years add up, against 59 from companyfacts, and exposes one-offs like Apple's FY2024 EU State Aid charge. A rule to strip one-offs from the tax rate was next.

## The question reader (F2 Step 3)

An exam was fixed in code before any model sat it: 204 labelled student questions, a bar including at most 2% *confidently wrong* (wrong while not flagging doubt), because a student clicks "yes" on a confident reading.

| Model | Fully right | Confidently wrong | Cost of the exam |
|---|---|---|---|
| Qwen3-8B, local, free | 79% | 17% | free, 14 s/question |
| Claude Haiku | 92% | 3.0% (held-out part) | 1.8 cents, 0.8 s/question |
| Claude Sonnet | no better | 5.2% | ~19× Haiku |
| Haiku, clearer rules, 201 fresh questions | 94% | 3.5% (interval 1.7–7.0%) | 1.9 cents |

Asking the local model to flag its own doubt didn't help: it flagged 5% and was still wrong on 17% of the rest. A second prompt written after reading Haiku's mistakes was withdrawn by the gatekeeper because its wording echoed held-out questions. On the fresh exam, five of seven errors broke rules the prompt already stated. The owner accepted Haiku at 3.5% behind the confirm card.

## The student app (F2)

Brief, design principles, stack, visual direction, the first screen's mockup, the input-chart mockup and the built first screen were all signed off. The built screen (v0.10.169) answers brief question 5 for any company and date: the forecast with its range, the cells behind it, the question reader in front, a run on demand, and a designed refusal for every engine refusal code. 869 web-app tests. Nothing was hosted; no student ever used it.

## What never got done

Phase 2's other items: merger sizing from deal facts and closing dates (#102, #115), a commodity-aware baseline for Exxon, calibrating shock sizes on held-out cases (#73), the Fed-surprise transmission for what-if questions (#143), analogue cases for currency, inflation and elections (#147), IFRS companies, Spanish text beyond the first screen's, hosting. 112 issues were open at shutdown.
