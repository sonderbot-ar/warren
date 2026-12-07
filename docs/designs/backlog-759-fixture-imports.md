# Backlog #759: no test file borrows a fixture from another test file

Issue: https://github.com/sonderbot-ar/warren/issues/759 (found while building #757, plus a note from the PR #760 gatekeeper) · Branch `backlog-759-fixture-imports` · Version v0.10.104 when merged.

Status: Done (dec.06.2026). Merged as v0.10.104 (PR #762, merge `a0a14de`); gatekeeper GO (3,676 passed, 10 skipped; ruff clean); CI green.

## Problem

#757 made sure no test file imports a fixture from a *conftest*. Seven test files still import one from another *test module*:

- `conn` from `tests/news/test_store.py`, in `tests/llm/test_cli.py:9`, `tests/llm/test_extract.py:13`, `tests/llm/test_headlines.py:7`, `tests/llm/test_step8.py:14`, `tests/news/test_cluster.py:9` and `tests/news/test_headlines.py:12`. In `tests/llm` the import shadows the package's own `conn` (`tests/llm/conftest.py`), which is why those four files carry `# noqa: F811` on every function that takes `conn` (26 lines: 20 tests and 6 helpers), and two news files carry 11 more (9 tests, 2 helpers).
- `base` from `tests/analysis/test_loss_year_tax.py`, in `tests/analysis/test_outside_year_tax.py:9` (with an `assert base` line only to keep the import).

So one test file depends on another for a fixture, and in `tests/llm` two fixtures with one name exist side by side, which one a test gets depending on an import. The guard from #757 (`tests/test_fixture_homes.py`) only reads conftests, and it misses a decorator imported under another name (`from pytest import fixture as fx`, then `@fx`), which the PR #760 gatekeeper noted.

## Plan

**Step 0. This doc.**

**Step 1. The fixtures move to conftests.**

- New `tests/news/conftest.py` holds `COMPANIES` (the eight Phase 1 companies with their aliases, moved from `test_store.py`), a helper `add_companies(conn)` that inserts them and commits, and the `conn` fixture (a migrated database with the eight companies), with the body it has today. `test_store.py` keeps its other constants and its `aliases` fixture (used only there) and imports `COMPANIES` from the conftest; `tests/news/test_report.py` and `tests/orchestration/conftest.py`, which import `COMPANIES` from `test_store.py` today, import it from the conftest (`test_report.py` keeps importing the helpers `gkg_file` and `gkg_line` from `test_store.py`). Every other news test that takes `conn` already got the seeded database (it lived only in `test_store.py`'s copy, which they imported); `test_report.py` builds its own database and does not take `conn`.
- `tests/llm/conftest.py`'s `conn` adds the same eight companies with `add_companies`. It imports `add_companies` from `tests/news/conftest.py`: a helper, which the guard leaves importable (the rule is about fixtures). The four llm files that import news's `conn` need the companies; no llm test inserts companies of its own or counts them, so the other llm tests see one more table filled and nothing else. One fixture named `conn` then exists in `tests/llm`, and the 26 `# noqa: F811` go.
- `test_cluster.py` and `test_headlines.py` in `tests/news` drop the import (pytest finds the conftest's) and their `# noqa: F811`s, and keep importing their constants from `test_store.py` as before (`MSFT`, `NOW` in `test_cluster.py`; `AAPL`, `MSFT`, `WMT` in `test_headlines.py`).
- `base` moves to `tests/analysis/conftest.py` as `tax_years`: FY2017–FY2019 pretax income and tax of Test Corp as the engine reads them, `{year: (pretax, tax)}`, keyed by a new constant `TAX_YEARS = (2017, 2018, 2019)`. It takes the root `company` fixture and reads `math_engine.build_inputs(company, "TST", AS_OF, choices=CHOICES, today=AS_OF)`, items `history:pretax` and `history:tax` for `FY<year>`, as `base` did; the tax file's `year_value` helper, used only by `base`, goes. Renamed because a fixture in a package conftest is visible to every analysis test, and `base` is already a parameter name in `test_financial_math.py` and a variable in `test_dcf.py`. `test_loss_year_tax.py` sets `YEARS = TAX_YEARS`; both tax files take `tax_years` and `test_outside_year_tax.py` drops the import and the `assert base` line.
- Exit: the sorted list of collected test ids is identical before and after (ids do not carry fixture names), all pass, `ruff check .` and `ruff format --check .` green with no `# noqa: F811` left in `tests/llm`, `tests/news` and the tax files.

**Step 2. The guard reads every test file.**

- `tests/test_fixture_homes.py` lists fixtures in every Python file under `tests/`, not only conftests, and fails if any file imports one by name from the file that defines it (conftest or test module). The failure message says to move a shared fixture to the conftest above every file that uses it.
- The decorator check already counts any attribute named `fixture` (`@pt.fixture` under any alias of the module) and the bare name `fixture`. New: per file, it also counts a bare name bound by `from pytest import fixture as X`. An attribute is not checked to come from pytest; no other library's `.fixture` is used under `tests/`.
- New self-tests: an aliased decorator counts, in both called and bare forms; a fixture import from a test module fails; the two imports this item removes (`conn` from `test_store`, `base` from `test_loss_year_tax`) fail on their old sources.
- Exit: the guard passes on the branch and fails on `main`'s seven files with exactly the seven imports.

## Alternatives considered

- **Move news's `conn` to `tests/conftest.py`.** Every package without its own `conn` would then get a database with eight companies by accident; five packages define their own `conn` today, and a sixth that forgets would silently get this one.
- **Give the seeded database its own name (`news_conn`) in the llm files.** Clearer in one way, but it renames the parameter in 26 llm tests to keep the other llm tests on an empty companies table that none of them reads.
- **A per-file override in each llm file (`def conn(conn): add_companies(conn)`).** Four copies of the same three lines, the drift #757 removed.
- **Move the tax tests' `build` and `year_value` helpers to the conftest too.** They are used by the two tax files only; the fixture needs one line of each, so the conftest calls the engine directly.

## Files to change

- New: `tests/news/conftest.py`.
- `tests/news/test_store.py`, `tests/news/test_cluster.py`, `tests/news/test_headlines.py`, `tests/news/test_report.py`, `tests/orchestration/conftest.py`.
- `tests/llm/conftest.py`, `tests/llm/test_cli.py`, `tests/llm/test_extract.py`, `tests/llm/test_headlines.py`, `tests/llm/test_step8.py`.
- `tests/analysis/conftest.py`, `tests/analysis/test_loss_year_tax.py`, `tests/analysis/test_outside_year_tax.py`.
- `tests/test_fixture_homes.py`.
- On merge: `docs/versions.md`, `docs/team-sync.md`. The build plan has no row for backlog items.

## Design review (dec.06.2026)

- **Explainer**: eight points, taken or answered. (1) `tests/llm/conftest.py` imports `add_companies` from the news conftest: a helper, not a fixture, so it stays inside the rule; said in Step 1. (2) Other imports of constants and helpers between test modules (`MSFT`, `NOW`, `answer`, `story`, `add`, `build`, `years_set`) stay: the rule is about fixtures only, as in #757. (3) `tax_years`'s engine call and keys are now named. (4) Checked: in `tests/news` only `test_store`, `test_cluster` and `test_headlines` take `conn`, and all three already used the seeded copy; `test_report.py` builds its own. (5) The constants each news file imports are now listed per file. (6) The exit's contradiction fixed: ids are identical. (7) Step 2 now says what is new (the bare alias) and that the attribute form already existed. (8) This section. The noqa counts are corrected (26 lines are 20 tests and 6 helpers).
- Analyst and professor not run: tests only, no number or method.

## Build notes (dec.06.2026)

- Step 1: 3,673 passed, 10 skipped, the sorted list of 3,683 collected ids identical to `main`'s; no `# noqa: F811` left in `tests/llm`, `tests/news` or the tax files.
- Step 2: 3,676 passed, 10 skipped (three new guard tests). With `main`'s copies of `tests/llm`, `tests/news` and the three analysis files restored over the branch, the widened guard fails with exactly the seven imports the issue lists, and no other.

## PR review (dec.06.2026)

- **Gatekeeper: GO.** 3,676 passed, 10 skipped on the branch, 3,673 and 10 on `main`; the sorted collected ids are `main`'s 3,683 plus the three new guard tests, with one guard test renamed (`..._from_a_conftest` to `..._from_another_file`); the moved fixtures have the same bodies and the same engine call; the only other `conn` user in `tests/llm`, `test_calls.py`, reads `llm_calls` and `sqlite_master` only, so the seeded companies cannot change what it asserts. No objections.

## Product impact

None. Tests only: no engine code, output, field, code, text or number changes. No brief question is served, changed or broken.

## Data

None needed. The news tests and Test Corp are built in memory.
