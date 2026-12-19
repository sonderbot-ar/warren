# 6. What to reuse, and the open questions

## Worth lifting into a next project

**Methods (any forecasting or valuation work)**
- Point-in-time data with `as_of` on every query, actuals scored as first reported, and a day-end rule in one place.
- Assumptions as rows (value, source, rule, document) and the calculation as a pure function of them, so every result reproduces to the cent. Pin every download by hash.
- Empirical prediction intervals from your own past misses, built only from misses public on the date, tested on held-out dates, then rescaled per entity.
- Pre-registered evaluation: rule, dates and pass mark fixed first; a naive and a drift benchmark; cluster by shared cause (date) not by row; sign tests and cluster bootstraps; calendar-picked dates plus quiet controls; post-cutoff dates to test model memory.
- The value-driver terminal value (RONIC = WACC) instead of Gordon on FCFF, and refusing g ≥ WACC.
- LLM output schemas that can't hold a number; categories sized by code from the entity's own history (σ = 1.4826 × MAD).
- An exam for any AI labeller with a separate "confidently wrong" bar, locked before the run, and fresh questions for every rewrite.

**Code worth reading in the archived repo** (`sonderbot-ar/warren`)
- `domains/analysis/financial_math.py` (pure DCF maths with property tests) and `domains/analysis/math_engine.py` (inputs from point-in-time facts).
- `domains/fundamentals/facts.py` and `concept_map.csv`: point-in-time XBRL selection with the version rules; the list of filing quirks in the design docs is a ready checklist for anyone reading SEC data.
- `domains/fundamentals/fsn_client.py`, `fsn_tax.py`: segment revenue and tax tables from the SEC's Financial Statement and Notes data sets.
- `domains/evaluation/ranges.py`, `scaled_ranges.py`, `track_record.py`, `backtest.py`: the evaluation stack.
- `domains/orchestration/graph.py`: a LangGraph pipeline with checkpointed resume and input-keyed reuse.
- `domains/news/`: GDELT file ingestion and the headline rule.
- `webapp/`: FastAPI + Jinja2 + htmx with tokens, i18n text files, regional number formats, URL-held panel state and Playwright screenshots.
- `shared_kernel/snapshot.py`: SHA-256-checked data snapshots that survive a flaky shared folder.

**Product**
- The four-kind sorting rule (dato, estimación, cambio de supuesto, evento) and "an event never gets an AI-estimated number" are a sound basis for any finance-teaching assistant.
- The 15 student questions and the design principles in `05-product.md`.

**Process** (the full kit is `appendix-agent-team-kit.md`)
- Elephant builds with a design doc per item; Goldfish reviewers with fresh context and evidence-cited objections; a gatekeeper GO before merge; invariants as tests; versions table plus a decision log; decision cards with a recommendation for goal, decisions, money and the irreversible.
- A plain-language desk entry and one-lesson-per-version for the owner, under strict voice rules.
- **Add what Warren lacked:** a cap on follow-up issues per review, a triage that drops ideas not serving the current goal, a stop-and-ask when the plan runs out, cards that expire to a default, and a weekly "is this moving the goal?" check.

## Open questions worth carrying

1. **Does news help a fundamentals forecast at all?** Not shown on 26 cases or 22 dates. The cleanest next test is many more dates after an AI's training cutoff, scored by date under the same pre-registered rule. Warren's 7 post-cutoff dates leaned ten times stronger; that is the one thread worth pulling.
2. **Mergers.** Size deal shocks from the target's revenue share and start them at the close date (Warren issues #102, #115). The biggest losses came from this.
3. **A baseline that knows commodity prices** for producers like Exxon, or at least a flag that its baseline is weak there.
4. **Calibrate shock sizes on held-out cases** (#73), only after there are enough cases that tuning doesn't eat the test.
5. **Per-company calibration of ranges.** Scaled ranges fixed most companies but made Apple too narrow; misses cluster in 2021. Recency-weighted windows (#122) and net-of-special-items coverage (#123) untested.
6. **News grouping:** one story splitting across several of the AI's slots (16% of nearby pairs). Options were a local embedding model, letting the AI group stories, or leaving it.
7. **Is the valuation too conservative?** Walmart came out around $27 a share against a ~$98 price in M7. Never examined as a pattern; worth a check before any student sees values.
8. **For the teaching platform:** IFRS companies from 20-F filings (an IFRS 20-F currently loads as zero rows without an error, #314), licensed price data (Yahoo is research-only), the Fed-surprise transmission (#143), analogue cases for currency, inflation and elections (#147), hosting and logins.
