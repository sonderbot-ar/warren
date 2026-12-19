# 1. The project and its decisions

## The goal, and how it moved

- **sep.2026, first guide.** A modular engine that merges deterministic DCF maths with qualitative events (news, geopolitics, research), so a user can apply shocks and see how revenue, margins, cash flow and intrinsic value respond, *when*, and for *how long*. LangGraph orchestration, plain tested Python for the maths, no black-box financial AI frameworks.
- **oct.14.2026, owner.** "I DO NOT want to try to predict price changes." Warren is about fundamentals and about *when and why* a change in beta, capital structure or book value moves the other lines.
- **oct.28.2026, Structure Guide v2.0.** Phase 1 goal fixed: for one US company and a date, (1) load fundamentals as known on that date, (2) build a baseline forecast and DCF with sourced assumptions, (3) find that week's news events, classify them and propose time-shaped probabilistic shocks, (4) run the DCF as Monte Carlo with and without shocks, (5) report p10/p50/p90 with a full trace, (6) prove on a library of historical events whether the shocks make the forecast of reported fundamentals more accurate.
- **Universe:** Apple, Microsoft, Walmart, Coca-Cola, Procter & Gamble, Johnson & Johnson, Caterpillar, ExxonMobil. Large US non-financials with clean XBRL (banks and insurers don't fit a free-cash-flow DCF).
- **oct.30.2026, owner.** Long-term goal: a teaching platform for finance schools in Latin America that replaces spreadsheets (Decision 11). Phase 1 unchanged; guardrails so it doesn't block that. Same day, the agent teams took over building (Decision 10).
- **nov.02.2026, after the Phase 1 review.** The news didn't clearly help, and the ranges were far too narrow. Owner chose Phase 2's first focus: honest ranges (M9) and more test dates including after the AI's training cutoff (M10). Merger sizing, a commodity-aware baseline and the teaching platform waited.
- **nov.03.2026.** A front-end team starts the student app's product brief (Decision 13). The owner signs off everything students see.
- **nov.17.2026.** M10 lands: still not shown. The engine's milestone list is exhausted; the engine team works the backlog from then on.
- **dec.19.2026.** The first student screen is approved and merged (v0.10.169). The project is shut down the same day.

## Timeline

| Version | Date | Milestone |
|---|---|---|
| v0.0 | oct.14 | M0 foundations and docs |
| v0.1 | oct.26 | M1/M1.1 point-in-time fundamentals from SEC EDGAR |
| v0.2 | oct.30 | M2/M2.1 baseline DCF, reproducible to the cent |
| v0.3 | oct.30 | M3 evaluation harness (baseline vs a naive benchmark) |
| v0.4 | oct.30 | M4 shock model and Monte Carlo (manual shocks) |
| v0.5 | oct.30 | M5 GDELT news ingestion and event clustering |
| v0.6 | nov.01 | M6 LLM steps: event typing and shock proposal |
| v0.7 | nov.01 | M7 one-command LangGraph pipeline with telemetry |
| v0.8 | nov.02 | M8 full backtest and Phase 1 review |
| v0.9 | nov.02 | M9 honest ranges from the baseline's own past errors |
| v0.9.3 | nov.03 | F1 product brief (front-end) |
| v0.10.0 | nov.17 | M10 more test dates, 7 after the AI's cutoff |
| v0.10.4 | nov.17 | F2 visual direction chosen (*Hoja*) |
| v0.10.169 | dec.19 | F2 first screen built and approved |

M0 to M2 were built the old way (owner approved plans and merged each PR). From M2.1 on, agents merged. The build plan had budgeted about 16 weeks of part-time work for M0–M8; the agents did it in about 3.

## The decisions

The full text is `docs/structure-guide.md` in the archived repo. Each one here with what it said and why.

1. **Models and keys.** Keys loaded once (`.env` locally, the environment in the cloud), one node-to-model map, tokens tracked per node. *Why:* different steps want different models without key handling copied into every module.
2. **State: SQLite with a typed fact table.** One database. Reported data in a narrow `financial_facts` table keyed by US-GAAP XBRL concept, with the period and the filing date; everything else in normal relational tables. A `concepts` table is the controlled vocabulary: code may only write listed concepts. Every query takes `as_of`. **Which version wins:** the highest-priority tag that reports a period, then that tag's newest filing public on `as_of`; a version with a flipped sign is skipped (Walmart FY2009 tax filed as −7,133 vs 7,145); a part tagged as the whole is skipped (P&G's 2014 10-K tagged one segment as `Revenues`). Ranking the tag first separates a restatement from definition drift. Every ingest records content hash, fetch time and concept-map hash. SQLite in WAL mode; LangGraph's SQLite checkpointer is the audit trail. *Superseded:* an EAV metrics table (XBRL already is a vocabulary; EAV only threw away types and constraints), passing only IDs between nodes (a company's financials are a few KB, just pass them), "newest filing first, then tag".
3. **No vector database.** News is rows with metadata and SQLite FTS5. *Why:* the useful filters (company, date, source) are SQL; a second store (ChromaDB) would need syncing for an unproven need. `sqlite-vec` if semantics are ever needed.
4. **Deterministic maths, explicit sourced assumptions.** `financial_math.py` is pure (no I/O, no DB, no LLM) and property-tested; `math_engine.py` builds its inputs from point-in-time facts. Every assumption is a row with a source (`computed`, `user`, `llm_proposed`), its rule, tag and filing; nothing silently defaulted. Sanity checks fail loudly (g < WACC, shares > 0, a warning when WACC − g < 3 points). Equity risk premium computed: realized geometric S&P 500 TR over 10-year Treasury TR, full years from 1989. Terminal growth = risk-free rate. **Terminal value (owner, oct.30):** value-driver formula with RONIC = WACC, TV = NOPAT₅ × (1+g) / WACC (Koller et al., *Valuation*, ch. 14), so growth after year 5 adds no value and a thin WACC − g spread no longer drives everything; superseded Gordon on FCFF, which put 85–92% of value in the terminal for low-beta companies. A student may switch to Gordon on a what-if only, to see the contrast. Monte Carlo with a fixed seed.
5. **Telemetry to a local JSON-lines file.** One line per node start and end, status, duration, error type and message, tokens per model summed from stored calls. No prompts, so it can't leak a key. No dollar cost (prices change; tokens don't). No LangSmith.
6. **Shock model.** *Sentiment is not impact:* the event's type and materiality drive impact, not the tone of the words. Three steps: LLM sorts articles into events of a fixed taxonomy (guidance, earnings, M&A, litigation, regulation, product, management, supply chain, macro); LLM proposes changes to named drivers in categories; code sizes and simulates. A shock = driver, magnitude distribution (low/base/high), start, horizon, decay. Phase 1 drivers: revenue growth, operating margin, capex intensity, a risk-premium adjustment. *Measured in M8:* small gain, not shown; mergers mis-sized.
7. **Evaluation on point-in-time data, from the start.** Run as of an event date with only data public then, forecast the next quarters, compare with figures *as first reported*. Metrics: error with and without shocks, direction, p10–p90 coverage (about 80% should fall inside). Stock prices are never a target. Results in `03-results.md`.
8. **Sources.** SEC EDGAR XBRL company facts (official, free, has filing dates; but no company-extension or dimensional tags, so segments come from the SEC's Financial Statement and Notes data sets behind their own adapter). Yahoo Finance via `yfinance` for beta and the S&P 500 TR (unofficial, research only, cached, every download kept). FRED DGS10 for the risk-free rate (published next business day, so use the latest observation dated before `as_of`). GDELT 2.0 for news (free, global, timestamped, noisy, URLs and metadata only, no article text).
9. **LLMs only for judgment over text.** Engine: event typing and shock proposal (plus an optional plain-language explanation). Student app: a *question reader* that returns only labels (kind, company, date, inputs named; a value only if copied word for word from the question, which code checks), shown to the student on an editable card before anything is computed. Free local models failed its exam, so (owner, nov.08) it runs on Claude Haiku through the paid API at its measured 3.5% confidently-wrong rate, with the confirm card as the safety net. *Why:* fewer LLM steps make Warren cheaper, faster and testable.
10. **Agent teams build it; the owner sets goals.** Elephants build and merge, Goldfish review with fresh context, reporters write the desk. The owner answers decision cards and reads reports; signs off only what students see. Escalate only for goal or scope, design decisions, money, anything irreversible. Safety net: CI, invariants as tests, every version recorded with its merge commit, revert PRs instead of history rewrites. *Why:* the owner had become the bottleneck for building and for learning.
11. **Product direction: a teaching platform for LatAm finance schools.** Why it can beat Excel: a spreadsheet hides where a number came from and whether it was known on that date; in Warren every number traces to its filing and rebuilds to the cent. Guardrails for new code: sources behind adapters; companies are data (`universe.csv`, no hardcoded tickers); currency and calendars explicit; engine as a library (CLI and app only call it); reader-facing text apart from logic (for Spanish and Portuguese); licensed data before any deployment (Yahoo is research-only). Likely Phase 2 start: one LatAm company from its IFRS 20-F, a read-only valuation in Spanish.
12. **Research scouts.** Agents search GitHub and Hugging Face for repos and models; at most 5 candidates per run as issues; judged on paper by the analyst and gatekeeper. Hard rules: a licence allowing a paid product (no GPL/AGPL/non-commercial), free, pinned release, runs on a 16 GB Apple Silicon MacBook (about 8B at 4 bits), safetensors or GGUF, no remote code.
13. **Front-end team and the student web app.** Owns the app and the product decisions that shape the engine (which questions, the literal vs hypothetical rule, language, audience). Never edits engine code; asks for what it needs as issues. Web app run locally first, hosted later (hosting costs money). Stack (owner, nov.04): FastAPI + Jinja2 + htmx, own CSS, Babel for regional number formats, in `webapp/`. Chosen over React (two languages and toolchains) and Python UI frameworks (their widgets aren't ours to change). Rejected: a desktop app (every student needs ~400 MB of data and an install on locked school machines), hosting from day one.

## Owner decisions worth remembering

- oct.26: risk-free rate from FRED; the owner sets *methods*, never the numbers.
- oct.30: value-driver terminal value; buy the Anthropic API key; BigQuery for GDELT approved (never wired in).
- oct.30: accept news-match precision of 0.72 and let the AI judge headlines.
- nov.02: Phase 2 = honest ranges + more dates.
- nov.03: AI cap of $10 for M10; question reader built from the start, "no menus first".
- nov.05–nov.08: test Haiku, then Sonnet, then a fresh exam; finally accept Haiku at 3.5% behind the confirm card.
- nov.09 / nov.13: two filing-reading rules (flipped sign, part-as-whole) approved as general rules, not per-company patches.
- nov.17: visual direction B, *Hoja* (the spreadsheet look), over the team's recommended C. nov.18: dark by default, "Fecha de corte" in full.
- nov.22: no emails, for security; everything on the desk and in the chat.
- dec.19: first built screen approved; Warren shut down.
