# Backlog #751: the case list below news and llm, the grid command in orchestration

Issue: https://github.com/sonderbot-ar/warren/issues/751 (from #730, PR #748, `docs/designs/backlog-730-import-layers.md`) · Branch `backlog-751-case-list-layer` · Version v0.10.102 when merged.

Status: Done (dec.06.2026). Merged as v0.10.102 (PR #756, merge `bc6b37f`); gatekeeper GO after one fix (3,667 passed, 10 skipped; ruff clean); CI green. Follow-up: #757.

## Problem

v0.10.99 declared a package order and pinned the wrong-way imports in `BACK_EDGES` (`tests/shared_kernel/test_import_layers.py:237`). After #749 and #750, three are left, and they share one cause: the case library and the grid of test dates live in `domains/evaluation`, the top engine layer below orchestration, but packages below it need them.

1. `domains/news/__main__.py:21` reads the case list (`evaluation/cases.py`) to pick each case's news window, and `:30` reads the grid (`evaluation/grid.py`: `load_grid`, `is_post_cutoff`) for `ingest --grid`. `domains/llm/__main__.py:28` reads the case list too. News and llm sit below evaluation.
2. `domains/llm/propose.py:22` imports `ITEMS`, `_alternative` (a private name, across packages) and `first_reported` from `evaluation/harness.py`, to read the last quarters' actual revenue and EBIT, as first reported, on the run's own EBIT definition.
3. `domains/evaluation/__main__.py:298-299` (`run-grid`) imports the pipeline from orchestration, the one layer above evaluation.

The case list is data about companies and dates; nothing in it scores anything. What it reads from above is one date (`math_engine.SUPPORTED_FROM`, the engine's first as-of date) and two day counts (`harness.QUARTER_DAYS`, `FILING_LAG_DAYS`, used by the grid's coverage rule). The actuals reader is a fundamentals query on the engine's EBIT chain, so it belongs with the engine, not the scorer.

## Plan

**Step 0. This doc.**

**Step 1. A case package below the sources** (`domains/cases/`, new).

- `domains/evaluation/cases.py` moves, unchanged but for its import lines, to `domains/cases/library.py`, `domains/evaluation/grid.py` to `domains/cases/grid.py`, and the two files they read, `cases.csv` and `grid_cases.csv`, to `domains/cases/` with them (`git mv`, so history follows). The bytes of both CSVs do not change, so every stored `cases_sha256` still matches, and `load_grid` still regenerates the grid file from the rule and compares it.
- `SUPPORTED_FROM` (`date(2019, 3, 1)`) moves to `domains/fundamentals/universe.py`, beside `FISCAL_YEARS` (`range(2016, 2026)`), whose three full years behind it are its reason. `math_engine` imports it from there, so `math_engine.SUPPORTED_FROM` is the same object and its four uses and the test that reads it are untouched.
- `QUARTER_DAYS = 92` and `FILING_LAG_DAYS = 45` move to `domains/cases/library.py` (the case-date rules, beside `CONTROL_OFFSET_DAYS`); `harness` imports them from there, so `harness.QUARTER_DAYS` and `harness.guard_coverage` are unchanged.
- Every importer points at the new modules: news's and llm's command lines, `orchestration/graph.py`, and nine evaluation modules (`__main__`, `backtest_batch`, `backtest_report`, `grid_report`, `grid_run`, `harness`, `past_events`, `ranges`, `track_record`). No shim is left at the old paths: a shim would let a test patch a name the code no longer reads.
- The layer test gives `domains.cases` its own level, between `domains.fundamentals` and the sources (`market`, `news`): it imports only `shared_kernel` and `domains.fundamentals`. `("domains.news", "domains.evaluation")` leaves `BACK_EDGES`, since news's command line now reads `domains.cases`.
- Tests: `tests/evaluation/test_cases.py` and `test_grid.py` move to `tests/cases/` with their imports changed and no assertion changed; new tests that `math_engine.SUPPORTED_FROM is universe.SUPPORTED_FROM`, that `harness.QUARTER_DAYS` and `FILING_LAG_DAYS` are the library's, that the two CSVs' SHA-256 equal their values on `main` before the move (so no byte changed), and that `domains.cases` imports nothing above `domains.fundamentals`.
- Exit: suite, `ruff check .`, `ruff format --check .` green; two back edges left.

**Step 2. The actuals reader in the engine** (`domains/analysis/actuals.py`, new).

- `ITEMS`, `Actual`, `label` and `first_reported` move unchanged from `harness.py`; `_alternative` moves as the public `ebit_alternative`. Both raise a new `ActualsError(ValueError)` in place of `EvaluationError`, with the same messages.
- `harness.py` keeps its names, so evaluation and its tests are untouched: `ITEMS`, `Actual` and `label` are imported from `actuals` (same objects); `_alternative` and `first_reported` become two-line wrappers that call the engine's and turn an `ActualsError` into an `EvaluationError` with the same message (`raise EvaluationError(str(e)) from e`), so every `except EvaluationError` in evaluation still catches them.
- `domains/llm/propose.py` imports `ITEMS`, `ebit_alternative` and `first_reported` from `domains.analysis.actuals`. It catches `ValueError` around `first_reported` today, which `ActualsError` still is; `ebit_alternative` is not caught today and is still not.
- `("domains.llm", "domains.evaluation")` leaves `BACK_EDGES` (llm's command line reads `domains.cases` since Step 1).
- Tests (`tests/analysis/test_actuals.py`, new): `first_reported` returns `None` for a quarter not reported, sums the run's EBIT alternative, and raises `ActualsError` naming the other definition when only that one is reported; `ebit_alternative` reads `"fallback: a + b = …"` and raises `ActualsError` on an unknown method; the harness wrappers raise `EvaluationError` with the same text, and `harness.ITEMS is actuals.ITEMS`. The existing harness and propose tests run unchanged.
- Exit: suite green; one back edge left.

**Step 3. `run-grid` moves to the pipeline's command line** (`domains/orchestration/__main__.py`, `domains/evaluation/__main__.py`).

- `python -m domains.evaluation run-grid …` becomes `python main.py run-grid …`, with the same options (`--max-usd`, `--ticker`, `--from`, `--to`, `--since`, `--dry-run`), the same types and the same output. The body moves as is; it uses `grid_run` (evaluation, below orchestration) and `graph`, `FOLDERS`, `make_deps` from orchestration's own module, so no import crosses up.
- `python -m domains.evaluation run-grid` then exits 2 ("invalid choice"), as argparse does for any unknown command. The grid file command (`grid`, which checks the file, and `grid --write`) stays in evaluation: they read only `domains.cases`.
- The command-line tests follow the command: the `run-grid` cases in `tests/evaluation/test_cli_dates.py` move to `tests/orchestration/` with the same inputs and assertions; `tests/shared_kernel/test_cli_options.py`'s tables name `orchestration | run-grid` in place of `evaluation | run-grid`.
- `("domains.evaluation", "domains.orchestration")` leaves `BACK_EDGES`, which is then empty; the test that the list only shrinks keeps working on an empty list (a new wrong-way import fails), and the gone-edge mutation test uses a made-up entry.
- Docs that give the command: `docs/build-plan.md` and the case librarian's definition (`.claude/agents/case-librarian.md`, the CSV's new path). Older design docs keep the command and paths as they were then.
- Exit: suite green; `BACK_EDGES` empty; every package imports only lower levels.

## Alternatives considered

- **Re-export shims at the old paths** (`domains/evaluation/cases.py` importing everything from `domains.cases`). Fewer changed lines, but two homes for one name, and a test that patches `domains.evaluation.grid.X` would patch a copy the code no longer reads. #749 and #750 kept re-exports for names many callers share; here the callers are few enough to point at the new home.
- **Keep the case list in evaluation and pass windows into news's command line** (`ingest --window TICKER DATE`). It changes the commands the owner's data rules name (`news ingest --all-cases`, `events --all-cases` in `CLAUDE.md`), and every caller would need the case list anyway.
- **Copy `SUPPORTED_FROM` into the case library, with a test that the two agree.** Two homes for one date. The fundamentals layer already holds the years it is derived from.
- **Put the case package in `shared_kernel`.** The kernel imports no Warren package, and the case loader checks tickers against the universe (`domains.fundamentals`).
- **Move `EvaluationError` itself into the engine** and re-export it from `harness`. An engine module would then define an error named for the scorer; the wrappers keep each layer's error its own at the cost of two short functions.

## Files to change

- New: `domains/cases/__init__.py`, `domains/analysis/actuals.py`, `tests/cases/` (moved tests), `tests/analysis/test_actuals.py`, `tests/orchestration/test_run_grid_cli.py`.
- Moved: `domains/evaluation/{cases.py, grid.py, cases.csv, grid_cases.csv}` → `domains/cases/{library.py, grid.py, cases.csv, grid_cases.csv}`.
- Changed: `domains/fundamentals/universe.py`, `domains/analysis/math_engine.py`, `domains/evaluation/{harness, __main__, backtest_batch, backtest_report, grid_report, grid_run, past_events, ranges, track_record}.py`, `domains/news/__main__.py`, `domains/llm/{__main__, propose}.py`, `domains/orchestration/{__main__, graph}.py`, the tests that import the moved names, `tests/shared_kernel/test_import_layers.py`, `tests/shared_kernel/test_cli_options.py`, `.claude/agents/case-librarian.md`, `docs/build-plan.md`.
- On merge: `docs/versions.md`, `docs/team-sync.md`.

## Design review (dec.06.2026)

- **Explainer**: four blockers, two from a stale checkout. (B1, B2) It read `BACK_EDGES` before #749 and #750 merged (five entries); on `main` at `86b1455` there are three, the three this item removes, so "empty" holds; the gone-edge test now lists a made-up edge of its own through a `listed` argument to `drift`, since the real list is empty. (B3) Taken: the run-grid date tests move to `tests/orchestration/test_run_grid_cli.py` as their own test (the shared `COMMANDS` table loses its two run-grid rows), patching orchestration's `get_db_connection` and `cmd_run_grid`; the orchestration parser takes the same `day` and `utc_instant` types from `shared_kernel.cli`. (B4) Taken: `test_cli_options.py`'s dated-option key becomes `("orchestration", "run-grid", "--since")` and its FREE_TEXT row moves. Notes taken: the moved files change their import lines (N1); nine evaluation modules (N2); there is no `grid --check`, the check is `grid` alone (N3); `grid --write` prints the new path (N4); `trace` leaves harness's imports with `Actual` (N5); the moved body imports `grid` lazily and `utc_instant` (N7); `math_engine` already imports `universe`, so no new import side effect (N11); `tests/cases/` gets an `__init__.py` and a `conftest.py` that reuses evaluation's `company` fixture (N12, N14). Left as they are, with the reason: `math_engine.QUARTER_DAYS` (92, the staleness rule) and the case library's (92, the coverage rule) are two rules that share a number today, not one name (N9); `SUPPORTED_FROM` stays a literal with its reason beside the years, not computed from them (N10); `store_cases` moves with the library and still writes `eval_cases`, the table the library's rows have always gone to (N13).
- Analyst and professor not run: modules moved between packages, no number or method.

## PR review (dec.06.2026)

- **Gatekeeper: NO-GO, then fixed.** One blocker: the case librarian's definition (`.claude/agents/case-librarian.md:12`) still told it to run `from domains.evaluation.cases import load_cases` and `tests/evaluation/test_cases.py`; both now name the new home. Notes: a failed `ebit_alternative` inside the pipeline's propose step is logged in telemetry as `ActualsError` instead of `EvaluationError` (same message, a rare path); `tests/cases/conftest.py` borrows evaluation's `company` fixture, worth a shared conftest later (#757).

## Product impact

None. The web app imports none of the moved modules (checked: no `webapp/` import of `evaluation.cases`, `evaluation.grid` or `harness`); no output, field, refusal code or text the app reads changes (`grid --write` prints the file's new path); no brief question is served, changed or broken. One command a person types changes: the grid run is `python main.py run-grid`.

## Data

None needed and none changed. The CSVs move byte for byte, so every stored `cases_sha256` and the grid's regeneration check hold; no stored row records a file path.
