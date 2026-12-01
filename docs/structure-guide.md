---
title: "PROJECT WARREN — Structure Guide"
version: "2.0"
updated: "oct.28.2026"
supersedes: "Structure Guide, sep.2026 (archived at docs/archive/structure-guide-sep2026.pdf)"
companion: "build-plan.md (Phase 1 timeline and implementation plan)"
---

# PROJECT WARREN — Structure Guide

**Version 2.0 · oct.2026** (supersedes the sep.2026 guide)\
Collaborators: Andrés Rodarte — sonderbot-ar

> **How to read this document (humans and LLMs).** This guide states *what* Warren is and *which* design decisions are in force. The companion document `build-plan.md` states *how* and *in what order* Phase 1 gets built. When the two disagree, this guide wins on decisions and the build plan wins on sequencing. Every decision has a status: **Accepted**, **Under review**, **Superseded** or **Out of scope (Phase 1)**. No code is written or changed without an explicit command from the project owner.

## 1. Project Scope and Vision

Project "Warren" is a custom-built, modular financial analysis engine that helps a user track and understand a company's finances **at the fundamental level**, and how news and market sentiment might affect them over time.

Warren merges **deterministic financial calculations** (Discounted Cash Flow models and the financial statements behind them) with **qualitative events** (news, geopolitical or academic developments). The user can apply or alter scenario parameters, representing real-world events or sentiment shocks, and see how a company's projected revenue, margins, cash flows and intrinsic value respond, **when** they respond, and for **how long**.

Warren is built from scratch with LangGraph for orchestration and plain, tested Python for all quantitative work. It avoids "black-box" third-party financial AI frameworks.

### 1.1 What Warren is not

- **Warren does not predict stock prices or market reactions.** That is explicitly out of scope; it belongs to traders and market makers. Price data is used only as an input to the cost of capital (e.g., beta) and for peer comparison.
- Warren does not let an LLM produce financial numbers by itself. LLMs read text and *propose* structured assumptions; deterministic code computes every number (see Decision 4).

### 1.2 Long-term vision (out of scope for Phase 1)

These goals shape the design so the Phase 1 build does not block them, but none of them is built in Phase 1:

- **When does sentiment matter?** Trace *when* sentiment from a given source (outlet, region, topic) has historically preceded a material change in fundamentals, as opposed to noise.
- **A learning environment for finance students.** An interactive tool that shows *when* and *why* a change in beta, capital structure or book value propagates to other lines of a company's financial statements and valuation, and that helps track and forecast performance as those inputs change.
- **A teaching platform for finance schools in Latin America** that replaces spreadsheets in the classroom (Decision 11): IFRS companies, a web app (Decision 13), Spanish and Portuguese.
- **Broader driver coverage.** Modelling every link between capital structure, risk and the three statements, beyond the Phase 1 driver set.

## 2. Guiding Principles

1. **Fundamentals, not prices.** Outputs are projected fundamentals and intrinsic value, never price targets.
2. **Time is a first-class dimension.** Every data point carries the period it describes *and* the date it became public. Every shock has a start, a horizon and a decay.
3. **Ranges, not point estimates.** Uncertain inputs are distributions; valuations are run as Monte Carlo simulations and reported as percentiles.
4. **Deterministic math, LLM judgment.** LLMs are used only where judgment over unstructured text is needed. Fetching, cleaning, pivoting and calculating are ordinary code.
5. **Everything is measured.** An evaluation harness checks Warren against what actually happened, using only data that was available at the time (no look-ahead).
6. **Traceability.** Every run records its inputs, assumptions (with their source), LLM calls and outputs, so any number can be traced back to where it came from.
7. **Single responsibility.** Each module and each graph node does one job. This applies at the module/node level, not as "one file per function".

## 3. Core Architecture — Decision Log

| # | Decision | Status | Date |
|---|---|---|---|
| 1 | Model allocation and API keys | **Accepted** (revised: keys loaded once, one node-to-model map; owner decision) | oct.30.2026 |
| 2 | State management: SQLite, typed fact table, small data in graph state | **Accepted** (replaces EAV; version-selection rule revised and provenance added in M1.1; a version with a flipped sign is skipped, backlog #280; a part a filing tagged as the whole is skipped, backlog #322, owner decision) | nov.13.2026 |
| 3 | Data processing: SQLite only, no vector database | **Accepted** (replaces ChromaDB) | oct.14.2026 |
| 4 | Deterministic math engine with explicit, sourced assumptions | **Accepted** (strengthened; equity risk premium and terminal growth computed from market data, M2; terminal value with new investment earning WACC, owner decision before M4; it too needs g < WACC, owner decision; a student may switch the terminal formula on a what-if only, owner decision) | nov.05.2026 |
| 5 | Telemetry: local JSON log file | **Accepted** (details settled in M7 as the Build Plan lists them: per node start and end, status, error, timing, and per model the LLM calls and input and output tokens; cost in dollars left out; timestamp bug fixed) | nov.01.2026 |
| 6 | Shock model: event taxonomy, time-shaped and probabilistic shocks | **Accepted** (measured in M8: on 26 cases the AI's shocks cut error a little, not shown to differ from chance; mergers are mis-sized; `docs/phase1-review.md`) | nov.02.2026 |
| 7 | Evaluation harness on point-in-time data | **Accepted** (M8 backtest: skill score, per-case sign test, direction and p10–p90 coverage, reproducible to the cent; shock-only bands covered 12–25%. M9: ranges from the baseline's own past errors cover 83% (revenue) and 85% (EBIT) of 2,033 held-out quarters, met on average for revenue, too wide on average for EBIT, not per company. M10: 163 rule-dated grid cases (22 dates, 7 after the models' cutoff) scored by date clusters; a gain from the news shocks is not shown (masked +0.4% revenue, +0.6% EBIT); the baseline's range covers 83% / 85% of grid quarters; no change to the decision) | nov.17.2026 |
| 8 | Data sources: SEC EDGAR, Yahoo Finance, FRED, GDELT | **Accepted** (EDGAR coverage limits noted, M1; FRED added for the risk-free rate, M2; EDGAR's notes data sets read for segment revenue, backlog #472, dec.01.2026, a note) | oct.26.2026 |
| 9 | LLM usage limited to judgment-over-text steps | **Accepted** (amended nov.03.2026, owner decision: a question reader for the student app, labels only, built from the start, F1; amended nov.04.2026, owner decision: the reader runs on a free local open model, F2; amended nov.08.2026, owner decision: no free model cleared the bar, so the reader runs on Claude Haiku through the paid API behind the confirm card, at its measured error rate, F2) | nov.08.2026 |
| 10 | Development workflow: Claude agent teams plan, review, merge and report; owner sets goals | **Accepted** (replaces owner-approved plans and owner merges; amended by 13, nov.03.2026: the owner signs off what students see) | oct.30.2026 |
| 11 | Product direction: teaching platform for LatAm finance schools; Phase 1 unchanged, scale guardrails for new code | **Accepted** (detailed by 13, nov.03.2026: the web interface runs locally first, hosted later) | oct.30.2026 |
| 12 | Research scouts: find open-source repos and models, judged on paper by the Goldfish reviewers | **Accepted** (amended: GGUF weights allowed, owner decision) | oct.30.2026 |
| 13 | Front-end team: owns the student web app (local first, hosted later) and the product decisions that shape the engine | **Accepted** (owner decision; amended nov.03.2026: the teams talk through `docs/team-sync.md`, front-end run every 12 hours; owner sign-off on what students see; the sorting rule accepted with F1; amended nov.04.2026, owner decision: the stack is FastAPI, Jinja2 templates and htmx, F2; amended nov.08.2026, owner decision: the question reader is a paid API exception to free tools only, see Decision 9, F2) | nov.08.2026 |
| — | Entity-Attribute-Value (EAV) metrics table | Superseded by 2 | sep.24.2026 |
| — | Passing only database IDs between graph nodes | Superseded by 2 | sep.24.2026 |
| — | ChromaDB vector store for documents | Superseded by 3 | sep.24.2026 |
| — | Point-in-time selection "newest filing first, then tag" | Superseded by 2 (M1.1) | oct.26.2026 |
| — | Gordon terminal value on Y5 free cash flow (M2) | Superseded by 4 (M4) | oct.30.2026 |
| — | API keys and models declared per module in each domain's `tools.py` | Superseded by 1 | oct.30.2026 |

### Decision 1 — Model Allocation and API Keys · *Accepted (oct.30.2026)*

- **Decision (owner, oct.30.2026):**
  - API keys are loaded once, from `.env` for local runs and from the environment for cloud runs.
  - One configuration maps each node to its model, in `shared_kernel/config.py`.
  - Token use is tracked per node, so cost is attributable to each step.
- **Goal it serves:** different nodes can use different models (a fast, cheap model for extraction, a stronger model for reasoning), without duplicated key handling across files.
- **Superseded (sep.2026):** API keys and model initialisations declared locally in each domain's `tools.py`.

### Decision 2 — State Management · *Accepted (replaces EAV and ID-only state)*

- **Decision:** A single SQLite database is the system of record. Reported financial data lives in a **typed, narrow `financial_facts` table keyed by US-GAAP XBRL concept**, with the reporting period and the date the fact was filed. All other entities (runs, assumptions, events, shocks, valuation results, evaluation cases) live in ordinary relational tables with real columns.
- **Controlled vocabulary:** a `concepts` table lists the XBRL concepts Warren uses (e.g., `us-gaap:Revenues`) and their canonical Warren names. Agents and code may only write concepts that exist in this table; they never invent metric names.
- **Point-in-time:** every fact stores `filed_at`. Queries take an `as_of` date and return only what was public on that date. Restated numbers never leak into a historical analysis.
- **Which version wins (revised oct.26.2026, M1.1; amended nov.09.2026, backlog #280, and nov.13.2026, backlog #322, both approved by the owner):** for each period, the highest-priority tag that reports it, then that tag's newest filing public on `as_of`, skipping a version tagged with the wrong sign: one whose sign is opposite to another version's of nearly the same size (within 1%), on the side fewer of the period's versions take, or on an even split against the item's usual sign for the company (Walmart's income tax for the year ending Jan 2009, −7,133 million in one 10-K against 7,145). Within one filing, a figure under that filing's best-ranked tag is skipped when the same filing gives the same item and period under another of the item's tags at more than twice its size, both positive: a part tagged as the whole, and the next tag that filing used is read instead (P&G's 2014 10-K tagged one segment's revenue as `Revenues`, 28,400 million for the year to June 2012, beside the company's 82,006 under `SalesRevenueNet`). "As first reported" is the earliest filing, flipped or not, with a part tagged as the whole skipped the same way. Ranking the tag first separates a restatement from definition drift (a later filing repeating the period under a broader or narrower measure). Superseded: newest filing first, then tag (M1, oct.14.2026).
- **Provenance (oct.26.2026, M1.1):** every ingest records the content hash of the data it loaded, when that data was fetched, and the concept-map hash, because a different concept map can give different answers for the same date.
- **Graph state:** LangGraph state carries **small, typed data directly** (one company's financials are a few KB). Database IDs are used only for large objects (full filings, article bodies). `current_node` is removed from `SimulationState`; LangGraph already tracks it.
- **Audit trail:** LangGraph's SQLite checkpointer stores the full state after every step, which provides the permanent, step-by-step record the original design wanted.
- **Concurrency:** SQLite runs in **WAL (write-ahead logging) mode**, which lets readers keep reading while one writer writes, instead of locking the whole file.
- **Reasoning:** Financial statements already have a standard vocabulary (XBRL), so a generic EAV table only removed types, constraints and readable queries, and risked duplicate metric names. The typed fact table keeps EAV's flexibility (new concepts are new rows, not new columns) without those costs.
- **Superseded:** EAV model (sep.2026); passing only reference IDs between nodes (sep.2026).

### Decision 3 — Data Processing · *Accepted (replaces ChromaDB)*

- **Decision:** Quantitative and qualitative data stay separated, but both live in SQLite. Quantitative facts are pivoted into Pandas DataFrames for time-series alignment and vectorised math. News and documents are stored as rows with metadata (ticker, source, published timestamp) and searched with SQLite full-text search (FTS5).
- **Reasoning:** For news, the useful filters are company, date and source, which are SQL filters. A second database (ChromaDB) would have to be kept in sync for an unproven need.
- **Future option:** if semantic search becomes necessary, add the `sqlite-vec` extension to the same database file.

### Decision 4 — Deterministic Math Engine · *Accepted (strengthened)*

- **Decision:** Financial formulas are fully decoupled from data wrangling and from LLMs.
  - `financial_math.py` — a pure, deterministic calculation library (no I/O, no database, no LLM). Unit-tested in isolation.
  - `math_engine.py` — the data pipeline that fetches point-in-time facts, pivots them into DataFrames and builds the inputs for `financial_math.py`.
- **Additions (oct.2026):**
  - **Multi-year inputs.** A DCF needs several historical years of revenue, operating expenses, taxes, D&A, capex, working capital, cash, debt and diluted shares, not a single year of revenue and COGS. `BaselineFinancials` becomes a view built from facts.
  - **Assumptions are explicit and sourced.** Every assumption (WACC, terminal growth, margins, growth rates) is an input record with a `source` field: `computed`, `user` or `llm_proposed`. Nothing is silently defaulted. ("Must be computed or asked, never assumed" becomes a rule enforced in code, not a comment.)
  - **Sanity checks that fail loudly.** Examples: terminal growth must be below WACC; shares outstanding must be positive; a warning when terminal value dominates total value (since M2.1: when WACC − terminal growth is below 3 points). Warnings about a valuation read only the run's rows and outputs, so they also apply to shocked drivers (M2.1).
  - **Cost-of-capital inputs are computed (oct.26.2026, M2).** The equity risk premium is the realized geometric premium of the S&P 500 Total Return over a 10-year Treasury bond's total return (built from DGS10, the same rate CAPM uses), over full years from 1989 to the last year ended before the as-of date. Terminal growth equals the risk-free rate at the as-of date. The owner sets the methods, not the numbers; each run stores the computed values with their years, standard error and data hashes. Limits (noise, procyclicality, window dependence) are listed in the build plan's risks.
  - **Runs are reproducible from their rows (oct.26.2026, M2).** Every input of a DCF run, including the base values taken from filings and the reported history behind each driver, is an assumption row with its rule, tag and filing; the valuation is a pure function of those rows, and each run records the code version and the hashes of the data it was built from. Every market download is kept (M2.1, oct.28.2026), so a run's rows can also be rebuilt from the data it used: `reproduce --rebuild` pins the run's downloads by hash and compares every row. Driver, net-debt and share-count rules are in the build plan (M2, owner decisions and implementation notes).
  - **Terminal growth stays = R_f through M3 (oct.28.2026, M2.1).** M3's 1-4 quarter forecasts don't depend on it, so M3 can't test it; the terminal rule (cap on growth, floor on the WACC − growth spread, reinvestment tied to growth) is decided before M4.
  - **Terminal value: new investment earns its cost of capital (oct.30.2026, M4; owner decision).** TV = NOPAT_Y5 × (1 + g) / WACC, the value-driver formula with RONIC = WACC (Koller, Goedhart & Wessels, *Valuation*, 7th ed., ch. 14): reinvestment is tied to growth and growth after Y5 adds no value, so a small WACC − g spread no longer drives the value. g stays = R_f. Recorded per run as `terminal_method`; runs stored before it keep the Gordon rule on FCFF and still reproduce. Supersedes Gordon on FCFF (M2).
  - **The value-driver terminal value needs g < WACC (oct.31.2026, backlog #79; owner decision).** The closed form comes from a growing perpetuity that converges only when growth is below the discount rate, so g ≥ WACC has no value under either terminal rule, as the "terminal growth must be below WACC" check above already says. Baseline sensitivities store the gap with its reason, and simulations stop when samples reach it. A stored value-driver result at g ≥ WACC no longer reproduces, by design.
  - **A student may switch the terminal formula on a what-if (nov.05.2026, backlog #171; owner decision).** On a what-if child, and only there, the student may value the run under the other terminal formula (Gordon on FCFF, or the value driver with RONIC = WACC) to see the two side by side. Every baseline, backtest and stored run keeps the owner's `terminal_method`; the child records the switch as a `user` row with its parent, and the answer is labelled a hypothetical.
  - **Checks are universal (oct.26.2026, M2).** Data-quality and sanity checks apply the same rules to every company; there is no per-company review list. Optional concept-map items are not part of the quality report; they are traced through the assumption rows of the runs that use them.
  - **Monte Carlo.** The DCF runs over sampled driver distributions with a fixed random seed for reproducibility, producing percentiles (p10/p50/p90) instead of a single value.

### Decision 5 — Telemetry: Local Log File · *Accepted*

- **Decision:** The decoupled observer records system health and token usage by appending JSON lines to a local log file, rather than calling an external API.
- **Reasoning:** Writing to a local file avoids network-related bugs during the initial build. Once the orchestrator and database are stable, the emitter can be swapped for an API-based system.
- **Known issue (fixed oct.14.2026, M0):** `TelemetryEvent.timestamp` used `default_factory=datetime`, which raised an error. It now defaults to a timezone-aware UTC "now".
- **Details (settled nov.01.2026, M7, as Build Plan M7 lists them):** one line when a pipeline node starts and one when it ends, in `data/telemetry/<pipeline id>.jsonl`: node, status (`started`, `ok`, `error`, `interrupted`), time, duration, the error's type and message (no traceback), and for LLM nodes, per model, the calls and the input and output tokens, summed from the stored calls (`llm_calls`, which also keeps each call's latency), never estimated. A line holds no prompts, inputs or environment, so it can't hold a key. Tracing to an outside service (LangSmith) is refused. Cost in dollars is left out: prices change, and tokens per model price a run on any day. The file is kept in the data snapshot.
- **Superseded proposal:** recording cost per call (oct.14.2026).

### Decision 6 — Shock Model · *Accepted*

- **Principle:** sentiment is not impact. The *type* of event and its *materiality* drive impact, not how positive or negative the wording is.
- **Decision:** A news-driven shock is built in three steps:
  1. **Event extraction (LLM):** articles are deduplicated into a single event and classified into a fixed taxonomy (e.g., guidance change, earnings surprise, M&A, litigation, regulation, product launch or recall, management change, supply chain, macro).
  2. **Shock proposal (LLM, reviewable):** the event is mapped to changes in named model drivers, each with a range, a start date, a horizon and a decay. The LLM proposes; the user can override; code computes.
  3. **Simulation (deterministic):** shocks are applied to the driver paths and the DCF runs as Monte Carlo.
- **Shape of a shock:** *driver* (what it moves), *magnitude* as a distribution (low / base / high), *start* (when it begins), *horizon* (how long it lasts) and *decay factor* (how fast it fades; a decay of 1.0 means permanent).
- **Phase 1 driver set:** revenue growth, operating margin, capex intensity and a cost-of-capital (risk premium) adjustment. The model is designed so further drivers (beta, capital structure, book value) can be added later for the long-term vision.
- **Out of scope (Phase 1):** learning *when* sentiment from a particular source is impactful.

### Decision 7 — Evaluation Harness · *Accepted*

- **Decision:** Warren is evaluated against real outcomes from the start, not after the agents are built.
- **Method:** for a library of historical events, Warren runs *as of* the event date using only data public at that time, forecasts the affected fundamentals over the next quarters, and the forecast is compared with the figures the company later reported (as first reported).
- **Key question it answers:** does including the news-driven shock make the forecast better than the same forecast without it?
- **Metrics:** forecast error with and without shocks, direction accuracy, and calibration of the ranges (do roughly 80% of outcomes fall inside the p10–p90 band?).
- **Rule:** stock price movements are never an evaluation target (see 1.1).

### Decision 8 — Data Sources · *Accepted*

| Data | Source | Notes |
|---|---|---|
| Fundamentals | **SEC EDGAR** XBRL APIs (company facts / company concept) | Official and free; includes filing dates for point-in-time queries. Requires a descriptive User-Agent and respects SEC rate limits. Company facts include only standard-taxonomy, non-dimensional facts: lines a company reports under its own extension tag, or only by segment, are missing (found in M1; each gap is documented). Revenue by segment, product and region comes from the same filings through the SEC's Financial Statement and Notes data sets, which keep XBRL dimensions, behind its own adapter (`domains/fundamentals/fsn_client.py`, backlog #472, dec.01.2026): an access path to EDGAR, not a new source. The SEC publishes them as filed and does not guarantee their accuracy. |
| Prices | **Yahoo Finance** (via the `yfinance` library) | Used for beta / cost of capital (including the S&P 500 Total Return index behind the equity risk premium, M2) and peer comparison only. Unofficial interface, so it sits behind a small adapter and results are cached in SQLite. Closes come adjusted for later splits; stored split ratios put a price back on its own day's share basis (M2). A refresh adds a download and keeps the earlier ones (M2.1). |
| Risk-free rate | **FRED** (series DGS10, 10-year Treasury, from the Fed's H.15 release) | Added in M2 (owner decision oct.26.2026). Keyless CSV download, cached in SQLite. Published the next business day, so a query uses the latest observation dated before its as-of date. |
| News and events | **GDELT** (GDELT 2.0 Events and Global Knowledge Graph) | Free, global, timestamped, with themes, tone and organisations. Noisy by design: cleaning, company matching and deduplication are part of the work and part of the learning goal. GDELT provides article URLs and metadata, not full article text. |

### Decision 9 — LLM Usage · *Accepted*

- **Decision:** In the Phase 1 engine, LLMs are used for exactly two tasks: event extraction and classification, and shock proposal. A third, optional task is writing the final plain-language explanation of a run. Fetching data, cleaning, pivoting, calculating and evaluating are deterministic graph nodes without an LLM. The student app adds one more, the question reader (below).
- **Added nov.03.2026 (owner decision, F1; `docs/product/brief.md` §2):** a *question reader* for the student app. It reads a typed question and returns only structured fields: the kind (dato, estimación, cambio de supuesto, evento), the company, the date and the model inputs it names. A value is filled in only when copied word for word from the question, and code checks it is there. Code checks every field against the model's inputs and the list of transmissions, and the student confirms or fixes the reading before anything is computed. It never produces a financial number. Order (owner, nov.03.2026: "no menus first"): the reader is built with the first screens and measured on a labelled set of student questions before students use it; menus appear only as a fallback when the reader is unsure or unavailable.
- **Added nov.04.2026 (owner decision, F2; `docs/designs/f2-web-app.md`):** the reader runs on a free open model of about 8B parameters at 4 bits on the owner's Mac (through Ollama or llama.cpp, both MIT), under a licence that allows a paid product and Decision 12's other rules, behind one interface so the model can be swapped. The front-end team picks the exact model by its score on a labelled set of at least 100 student questions, against a bar set before the run. If no local model clears the bar, the paid API option goes back to the owner with its measured cost.
- **Amended nov.08.2026 (owner decision, F2; `docs/designs/f2-web-app.md`, Step 3 results, part 3):** no free local model cleared the bar (Qwen3-8B was confidently wrong on 17%), and neither did the paid models (Claude Haiku 3.0% and Claude Sonnet 5.2% held out; Haiku on a fresh exam of 201 questions 3.5%, interval 1.7–7.0%, against the 2% line). The owner chose to use Claude Haiku as the reader anyway, through the paid Anthropic API (about a cent per 100 questions, read from `WARREN_ANTHROPIC_API_KEY` in the environment, never committed). Student questions are therefore sent to Anthropic. The owner accepts the measured confidently-wrong rate (3.5%, up to 7%) in place of the 2% line, because the student confirms or fixes every reading on the card before anything is computed; the card must also ask for a single level whenever a value is a range, and never take the first number. The bar in `webapp/reader/score.py` and its tests stay as they are: they record that the exam was missed. The swappable interface stays, so a later model that clears the bar can replace Haiku.
- **Reasoning:** fewer LLM steps make Warren cheaper, faster and testable. New LLM steps may be added as the project grows; each one will be recorded here.

### Decision 10 — Development Workflow: Agent Teams · *Accepted (oct.30.2026)*

- **Decision:** Warren is built by Claude agent teams. An *Elephant* thread per track writes a design doc, the code and the tests, and merges. *Goldfish* reviewers (explainer, analyst, professor, gatekeeper) start with fresh context and review the design and the PR. Reporters write a desk entry and a one-page lesson per merged version. The owner sets goals, answers decision cards and reads reports; the owner no longer approves plans or merges PRs, except the front-end team's sign-off points on what students see (Decision 13, nov.03.2026). The full loop is in `CLAUDE.md`.
- **What still goes to the owner:** changes to the Phase 1 goal, universe or scope; changing, dropping or adding a design decision; anything that costs money; anything irreversible (rewriting or force-pushing `main`, deleting branches with unmerged work, making the repository public).
- **Safety net:** CI (ruff and pytest) on every PR, required before merge; invariants as tests (reproduce to the cent, point-in-time, property tests on `financial_math.py`); every merged version recorded with its merge commit in `docs/versions.md`; bad merges undone by a revert PR.
- **Reasoning:** the owner had become the bottleneck for both building and learning. Independent fresh-context review, automated tests and cheap rollback replace line-by-line human review. Free tools only by default; Elephant-Goldfish is adopted as a method, not as a plugin.
- **Replaces:** the M0–M2.1 workflow (owner-approved plan, "go M<n>" trigger, owner reviews and merges every PR).

### Decision 11 — Product Direction: A Teaching Platform for LatAm Finance Schools · *Accepted (oct.30.2026)*

- **Decision:** Warren's long-term goal is deployable software that finance schools in Latin America use to teach and research corporate finance in place of spreadsheets. Phase 1 is unchanged: eight US companies, measured forecasts. It is what makes the platform credible to a school. The guardrails below keep Phase 1 from blocking the platform.
- **Why it can replace Excel:** a spreadsheet hides where a number came from and whether it was known on that date. In Warren every number traces to its filing, tag and period, is point-in-time, and rebuilds to the cent (Principles 2, 5 and 6). A student can click any figure and see why it is what it is.
- **Guardrails (apply to new code from now on):**
  1. *Sources behind adapters.* Analysis code never calls a data source directly. A new source (IFRS filings, a local regulator, a licensed price feed) is a new adapter plus a concept map. Concepts stay taxonomy-qualified (`us-gaap:…`, later `ifrs-full:…`).
  2. *Companies are data.* No new code hardcodes tickers. The Phase 1 list moves out of `universe.py` before Phase 2 (done oct.30.2026: it is `domains/fundamentals/universe.csv`, backlog #18).
  3. *Currency and calendars explicit.* New tables that hold money carry a currency; no new code assumes US dollars or a December year-end.
  4. *Engine as a library.* Logic lives in the domain modules. The command line, and later the web app (Decision 13), only call it.
  5. *Reader-facing text apart from logic,* so reports can later be translated into Spanish and Portuguese. Phase 1 stays in English.
  6. *Licensed data before deployment.* Every source must allow use in a product before Warren is deployed to a school. Yahoo Finance is for research only; replacing it costs money and goes to the owner.
- **Not in Phase 1:** IFRS data, a web interface (Decision 13), multiple users, translation, hosting. A likely Phase 2 starts with one LatAm company from its IFRS 20-F and a read-only view of one valuation in Spanish.
- **Reasoning:** keeping Phase 1 intact proves the engine is right, which a school will ask first. The guardrails cost little now; retrofitting a second accounting standard, a second currency or multiple users later costs much more.

### Decision 12 — Research Scouts · *Accepted (oct.30.2026)*

- **Decision:** a research team of *scouts* searches GitHub and Hugging Face for open-source repos and open models that could replace or speed up part of Warren. A kickoff runs four scouts in parallel (data, valuation, news models, agent tooling); after that one scout runs every 3 days. A run files at most 5 candidates as GitHub issues labelled `scout`. Procedure: the `warren-scout` skill; agent: `scout` (lighter model).
- **Evaluation:** on paper, by the existing Goldfish `analyst` and `gatekeeper`, with no hands-on trial (owner's choice). Both must say GO; the issue then gets the `backlog` label and goes through the normal loop of Decision 10. Otherwise it is closed with the reason.
- **Hard rules for a candidate:** a licence that allows use in a paid product (Decision 11; no GPL, AGPL or non-commercial), free to use, a pinned release, runs on the owner's 16 GB Apple Silicon MacBook (for models, about 8B parameters at 4 bits at most, no CUDA-only code), and for models `safetensors` or GGUF weights (GGUF added by the owner, oct.30.2026, on a current, patched runtime) with no remote code. Upkeep, size and what it replaces are recorded with sources.
- **Still goes to the owner:** any cost, forking a project into a new repository, and any candidate that would change an Accepted decision.
- **Reasoning:** existing open-source work can save build time, and open models may cut the M6 LLM cost (about $1–3 per analysis on a paid API). Scouts on a light model with a cap per run keep it free and keep the backlog readable. Paper review is cheaper than a trial; the Elephant's design review still tests a candidate before it is used.
- **Considered:** a weekly single scout (too slow for the owner); a hands-on *trialist* that tests each candidate on Warren's evaluation cases before approval (more proof, more cost; the owner chose paper review).

### Decision 13 — Front-end Team and the Student Web App · *Accepted (nov.03.2026)*

- **Decision (owner, nov.03.2026):** a *front-end team* builds Warren's student-facing app and owns the product decisions that shape the engine. Every UX and UI choice is discussed with this team. The app is a **web app, run locally first**: it runs on the owner's Mac and opens in the browser, with nothing hosted and no cost. When a school is ready, the same app is hosted; hosting costs money and goes to the owner as its own decision. This details Decision 11's web interface. Procedure: the `warren-front-end` skill; agents: `product-lead` (the team's Elephant) and `student-reviewer` (a Goldfish who reads as a finance student).
- **What it owns:**
  1. *Product decisions that shape the engine* (start now): which questions Warren must answer, the rule that sorts a question into **literal** (it names a model input and gives it a value, e.g. "WACC if the Fed adds 25 bps": deterministic code recomputes, and any pass-through assumption is stated and can be changed) or **hypothetical** (it names an event, e.g. "if the Democrats win the midterms": answered from a curated query of the case library, analogous past events and the metrics to watch, never a number an LLM made up), what each kind returns, language and audience (Spanish first, finance students in Latin America), and a brief of 10–15 real student questions (backlog #130).
  2. *The web app* (later): the stack, the screens, the chat flow, charts and wording. This waits until the engine's outputs settle (after M10), so mockups are not redone each milestone.
- **Working with the engine team:** the front-end team states what it needs from the engine as GitHub issues labelled `backlog` and `front-end` (a named input, an output, a stored field), with the brief questions it serves. An engine Elephant builds them through the normal loop. The front-end team never edits engine code (`domains/`, `shared_kernel/`, `main.py`); the app calls the engine as a library (Decision 11, guardrail 4). Engine design docs check themselves against the question brief once it exists. The two teams talk through `docs/team-sync.md` (owner's ask, nov.03.2026): a log entry per merged version with its effect on the other team, a *Product impact* or *Engine needs* section in every design doc, read by the other team's lead, and both roadmaps in one place. A scheduled front-end run every 12 hours works beside the engine's.
- **Rules it keeps:** every number on screen comes from the engine (Decision 4); no LLM produces a financial number. The sorting rule (dato, estimación, cambio de supuesto, evento; `docs/product/brief.md` §2) and an LLM question reader that only labels the question were accepted by the owner on nov.03.2026 (F1) and are recorded in Decision 9; the reader is built from the start, with menus only as a fallback; every query behind an answer is point-in-time; reader-facing text stays apart from logic (Decision 11, guardrail 5). Free tools only: the stack must be free, with a licence that allows a paid product (the rule of Decision 12), run on the owner's 16 GB Apple Silicon MacBook, and be hostable later without a rewrite. *Amended nov.08.2026 (owner decision, F2; Decision 9):* the question reader is the one exception. It calls Claude Haiku through the paid Anthropic API (about a cent per 100 questions), so the app is no longer cost-free and each student question is sent to Anthropic; the rest of the stack stays free and local.
- **Owner sign-off on what students see (owner, nov.03.2026):** the owner wants the look and feel pristine and intuitive and asked for close coordination, so this team, unlike the engine team (Decision 10), gets the owner's approval at set points: the brief, the design principles, the visual direction, and each screen's mockup and built screen. A `design-critic` reviewer must pass the work first. The owner's comments are kept in `docs/product/owner-notes.md`, and a studio page shows the current work. Procedure: the `warren-front-end` skill.
- **Stack (owner decision, nov.04.2026; `docs/designs/f2-web-app.md`):** a Python server (FastAPI, MIT) that imports the engine, with server-rendered pages (Jinja2, BSD-3) that update in place (htmx, 0BSD), the team's own CSS and a little plain JavaScript, and numbers and text formatted by region on the server (Babel, BSD-3). It lives in a top-level `webapp/`. Chosen over a React front end (two languages and toolchains) and Python UI frameworks (their widgets' look, behaviour and keyboard handling are not ours to change). One React component may be added to a single screen later if it needs heavy client interaction.
- **Still goes to the owner:** hosting the app or adding logins and multiple users (both cost money or change scope), each new Accepted decision it proposes (the literal and hypothetical rule among them), anything that costs money, and any change to Phase 1's goal or scope.
- **Reasoning:** the questions a student asks decide which inputs and outputs the engine must expose and what the case library must store; that is cheap to settle now and expensive to retrofit. Screens depend on outputs that still change, so they wait. A separate team keeps product judgment from being made one milestone at a time by engine developers.
- **Considered:** waiting until the engine is done before any product decision (cheaper now, but the engine would be built without knowing which questions it must answer); a desktop app (every student needs an install and a copy of Warren's data, about 400 MB today, and school machines are mixed and locked down); a web app hosted from the start (a paid server and logins from the first screen); letting the front-end team change engine code directly (faster, but splits ownership of the invariants).

## 4. Project Structure

Target layout for Phase 1, created step by step through the build plan. Every package below exists as of M7 (nov.01.2026): `shared_kernel/` and `domains/fundamentals/` (M0–M1.1), `domains/market/` and `domains/analysis/` (M2, M4), `domains/evaluation/` (M3), `domains/news/` (M5), `domains/llm/` (M6) and `domains/orchestration/` (M7):

```text
warren/
├── CLAUDE.md                 # short pointer for coding assistants: read docs/ first
├── README.md
├── main.py                   # the one command: python main.py run --ticker T --as-of D (M7)
├── pyproject.toml / requirements.txt
├── .env.example              # API keys, SEC User-Agent
├── docs/
│   ├── structure-guide.md    # this document (source of truth for decisions)
│   └── build-plan.md         # Phase 1 timeline and implementation plan
├── shared_kernel/
│   ├── config.py             # settings, node-to-model map (Decision 1)
│   ├── database.py           # connection, WAL mode, migrations
│   ├── schemas.py            # Pydantic models shared across domains (incl. TelemetryEvent)
│   └── snapshot.py           # save and restore the data (backlog #98)
├── domains/
│   ├── fundamentals/         # EDGAR client, concept map, fact ingestion
│   ├── market/               # Yahoo Finance adapter, price cache
│   ├── news/                 # GDELT client, company matching, event clustering
│   ├── analysis/             # financial_math, math_engine, Monte Carlo
│   ├── llm/                  # event extraction, shock proposal, prompts
│   ├── orchestration/        # LangGraph graph, nodes, state, JSON-lines telemetry, report (M7)
│   └── evaluation/           # case library, backtests, metrics
├── data/                     # git-ignored: warren.db (with LangGraph's checkpoints), telemetry/, reports/, raw downloads
└── tests/                    # mirrors domains/
```

## 5. Glossary

- **XBRL / US-GAAP concept:** the standard machine-readable tags US companies use in SEC filings (e.g., `us-gaap:Revenues`).
- **Point-in-time (as-of) data:** data as it was publicly known on a given date, before any later restatement.
- **Look-ahead bias:** accidentally using information in a historical analysis that was not available at the time.
- **WAL mode:** SQLite's write-ahead logging; writes go to a separate log first so readers are not blocked.
- **Driver:** a model input that determines the forecast (e.g., revenue growth, operating margin).
- **Shock:** a change to a driver caused by an event, with magnitude, start, horizon and decay.
- **Decay factor:** how much of a shock remains each subsequent period; 1.0 is permanent, 0.5 halves each period.
- **Monte Carlo simulation:** running the model many times with inputs sampled from their distributions to get a distribution of outcomes.
- **p10 / p50 / p90:** the 10th, 50th and 90th percentiles of a simulated outcome.
