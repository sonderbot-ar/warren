# 2. Architecture

Python 3.11+, SQLite, pandas, LangGraph, pydantic; FastAPI + Jinja2 + htmx for the app. About 48,600 lines of code and 52,600 lines of tests at the end (4,757 tests, ruff, mypy across every engine directory, CI on every PR). Repo: `sonderbot-ar/warren` (archived).

## Layout

```text
main.py                    # python main.py run --ticker T --as-of D  (the whole pipeline)
shared_kernel/             # config (node-to-model map), database (WAL, migrations, one_row),
                           # calendar (the one "has this New York day ended?" rule), snapshot, schemas
domains/
  fundamentals/            # EDGAR client, concept map, point-in-time facts, FSN adapter (segments, tax tables)
  market/                  # Yahoo Finance + FRED adapter, every download kept, split ratios
  analysis/                # financial_math (pure), math_engine (inputs), dcf, montecarlo, shocks,
                           # whatif, sensitivity, sources, coded refusals, run notes, lessons text
  news/                    # GDELT 15-minute files, company matching, headline rule, clustering
  llm/                     # event typing and shock proposal (strict schemas), proposal review
  cases/                   # case library (26 hand-picked + 168 grid cases), as data
  evaluation/              # backtests, ranges (M9), track record, past events, coverage tests
  orchestration/           # LangGraph graph, state, JSON-lines telemetry, report
webapp/                    # student app (FastAPI, Jinja2, htmx), question reader, Spanish/English text
data/                      # git-ignored: warren.db, raw downloads, reports, telemetry (lives in the snapshot)
```

Import layers are enforced by a test: a domain may only import from layers below it (shared kernel at the bottom, orchestration and the app at the top). No cycles.

## The pipeline (M7)

`load_fundamentals → load_market → build_baseline → fetch_news → cluster_events → extract_events → propose_shocks → review_shocks → simulate → write_report`

- Small typed state passed between nodes; LangGraph's SQLite checkpointer saves it after every node, so a failed or paused run resumes at the step that stopped.
- A step reuses earlier work only if every input is identical (and data is fresh), so a rerun cannot mix old and new.
- `review_shocks` is a real pause for dates within 7 days (live use). Older dates are auto-reviewed and marked, because a human reviewing a past date brings hindsight.
- The report's top half is rebuilt from stored rows and must match byte for byte; the timing table below a marker may differ.
- A run on a New York day that hasn't ended is refused (no mid-session price called a close).
- A shock is tied to the exact baseline run it was sized on.

## The baseline forecast and DCF (M2)

- Quarterly for 8 quarters, then annual to year 5, then a terminal value.
- Drivers: revenue growth, operating margin, tax rate, D&A, capex and net working capital as % of revenue, plus the discount rate. Growth: 3-year average of each 10-K's own current-vs-prior comparatives, fading linearly to terminal growth by year 5; quarters grow off the same quarter a year earlier.
- FCFF = EBIT × (1 − t) + D&A − capex − ΔNWC. TV = NOPAT₅ × (1+g)/WACC (value driver, RONIC = WACC). g = risk-free rate.
- Cost of capital: CAPM with 2-year weekly total-return beta vs `^SP500TR`, Blume-adjusted; DGS10 risk-free; historical geometric ERP from 1989 (standard error 3.3–3.8 points, so values are also shown at ERP ± 1 SE); cost of debt from interest over average debt (with many per-company corrections later: capitalised interest, finance-lease interest, swap-netted interest, extinguishment gains); market-value equity and book debt weights.
- Net debt: debt parts + finance leases + commercial paper, minus cash and securities; operating leases excluded; minority interest after EV. Shares: latest cover-page count, split-adjusted; diluted as fallback.
- Fallbacks where companyfacts lacks a line (EBIT = pretax + interest for JNJ and XOM; D&A from parts for MSFT; cash interest for CAT), each a documented `computed` method.
- Every input is an assumption row (value, source, rule, tag, filing accession). The valuation is a pure function of those rows. Each run stores code version, data hashes, concept-map hash and reading-rules version, so `reproduce` re-values every stored run to the cent and `reproduce --rebuild` rebuilds the rows from the pinned downloads.

## Shocks and simulation (M4, M6)

- A shock: driver, low/base/high (split normal), start quarter, horizon, decay (1.0 = permanent). Revenue shocks act on the *level* (a one-quarter growth cut is a lasting level loss).
- The LLM chooses only categories: event type, materiality, driver, direction, size (small/medium/large), duration class, start quarter. Its output schema has no field for a magnitude.
- Code sizes it: σ = 1.4826 × MAD of the driver's four-quarter change over the last 12 quarters (fallbacks and caps per driver in `scales.csv`); base = sign × m × σ with m = 0.5 / 1 / 2; low and high = base ∓ 0.75σ for every size, so a small shock's range crosses zero. Risk premium shocks in fixed basis points.
- Company guidance becomes shocks by fixed rules (M4).
- Monte Carlo: 10,000 samples, fixed seed, bounds checks on every sample (capex ≥ 0, margins within history, rates sane). A zero shock must return the plain forecast exactly (a property test).

## News (M5, M6)

- GDELT 2.0 15-minute files for 7 New York days up to each case date; about 670 files per week. BigQuery was approved but never needed.
- GDELT tags an organisation whenever it appears anywhere on a page ("Microsoft" about 130,000 times in the case windows). Matching on that gave 18% precision. Requiring the headline (from the URL) to name the company, plus a short list of boilerplate phrases to drop (holding notices, market wraps), raised it to 72% pooled (Microsoft 90%, Coca-Cola 52%). Brand aliases (Xbox, Windows) were removed after they let in 4,000 gadget headlines.
- Clustering folds copies of a story into one event with a source count. The AI reads the top 15 events per date. A later check (dec.14) found 7% wrong merges (all stock-holding notices, now filtered) and 16% wrong splits (one story taking two or three of the 15 slots), still open.
- The AI then judges each headline "about the company?" at 0.90 precision vs the word rule's 0.72.
- Every event run rebuilds identically from stored articles; the headline-rule version is pinned per run and per scored batch.

## Evaluation (M3, M8, M9, M10)

- A case = company + date. Forecast the next four quarters as of the date; score against actuals **as first reported** (never a later restatement); a naive benchmark (same quarter last year) and later a seasonal random walk with drift.
- M8: per case, baseline vs shocked (AI masked, AI named, guidance) on the same stored baseline; skill score, per-case sign test, case bootstrap, direction accuracy with its base rate, p10–p90 coverage, interval score. The rule was fixed before results.
- M9: the baseline run on the 1st of every month since 2019-04 for every company (728 origins); each miss stored with its filing date; a forecast's range is built only from misses public on its date (empirical prediction interval, Williams & Goodman 1971; a simple conformal method). Pools: all companies, own company, and later pooled-but-rescaled to each company.
- M10: 168 grid cases on 22 dates every two weeks, 7 after the AI's training cutoff; scored by date clusters (one vote per date), pre-registered rule.
- `reproduce --batch` re-scores a whole batch from stored runs, shocks and seeds to the cent.

## The student app (F2)

- `python -m webapp`; FastAPI serves server-rendered Jinja2 pages that update in place with htmx; own CSS from one token file; Babel formats numbers by region (Mexico 1,234.5 vs most of South America 1.234,5).
- The engine is imported as a library; the app never does maths or picks history. Every string lives in Spanish and English text files; a test fails on any hard-coded text or raw colour.
- Flow: Inicio (type a question) → the question reader (Claude Haiku, labels only) → the reading card (confirm or fix) → Calculando → the answer with its range, every figure opening a side panel (Fuente, Fórmula, Concepto, ¿Y si…?, Para leer) → "Las celdas detrás de la respuesta", one chart per input the answer reaches (3/5/10 years). Engine refusals arrive as codes with params; *No se pudo* turns each into a title, a cause, one button and a lesson.
- Page state (open panel, tab) lives in the URL, so Back, refresh and shared links work. Browser tests click through with Playwright and screenshot laptop and phone, light and dark.

## Invariants (enforced as tests)

1. Every stored run reproduces to the cent from its assumption rows; every batch re-scores to the cent.
2. No query returns data public after `as_of`; prices only after the New York day ended; one home for the day-end rule, guarded by an import scan.
3. Property tests on `financial_math.py` (higher discount rate never raises value; zero shock = baseline; g ≥ WACC refused).
4. LLMs never write a number: schemas with no magnitude fields.
5. Migrations tested from older database versions; a stored concept map per hash, so old runs rebuild with the map they were made with.
6. mypy scope only grows.

## Data sources and their traps

- **SEC companyfacts** omits company-extension and dimensional facts: no CAT current debt on the balance sheet, no MSFT cash-flow D&A, no CAT interest expense, no PG quarterly pretax. Tags change meaning (Exxon's "revenue" moved to a broader line in 2018). Filings repeat periods under broader or narrower measures. Figures get filed with flipped signs, in the wrong unit (KO's 2019 diluted shares in millions), under the wrong year, or one segment tagged as the whole. Companies renumber fiscal years (Walmart), have 52/53-week years, file same-day amendments, and change CIK (Exxon's holding company from 2026-08-03). Each of these became a rule, a note or a test.
- **SEC Financial Statement and Notes data sets** keep dimensions and presentation order: segment revenue, the tax rate reconciliation as printed (136 of 150 years add up, against 59 from companyfacts).
- **Yahoo Finance**: unofficial; closes come split-adjusted, so stored split ratios put a price back on its own day's basis. Research use only; replacing it for a product costs money.
- **FRED DGS10**: published the next business day.
- **GDELT**: noisy by design, no article text, files sometimes corrupt or later unlisted.

## Operations

- `data/` is git-ignored. A full rebuild takes about 2.5 hours (mostly GDELT). The snapshot (`shared_kernel.snapshot save/restore`) checks SHA-256 and applies newer migrations. The project's shared folder silently dropped files over about 512 MiB, so snapshots are saved in parts under 450 MiB.
- Keys: `SEC_USER_AGENT` (free), `WARREN_ANTHROPIC_API_KEY` (cloud runs reserve `ANTHROPIC_API_KEY` for Claude Code itself). Never committed.
- AI spend for the whole engine was small: about $5.81 for M6, $5.70 for M10's 167 runs (under a $10 cap), cents for the reader's exams. Agent-team usage was the real cost.
