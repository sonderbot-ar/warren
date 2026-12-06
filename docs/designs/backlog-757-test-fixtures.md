# Backlog #757: one shared home for Test Corp's company fixture

Issue: https://github.com/sonderbot-ar/warren/issues/757 (from the PR #756 gatekeeper, backlog #751) · Branch `backlog-757-test-fixtures` · Version v0.10.103 when merged.

Status: Done (dec.06.2026). Merged as v0.10.103 (PR #760, merge `baccc00`); gatekeeper GO (3,673 passed, 10 skipped; ruff clean); CI green. Follow-up #759.

## Problem

Test Corp, the made-up company most engine tests run on, is built by `make_db` in `tests/analysis/conftest.py`. Its two pytest fixtures, `company` (a database holding Test Corp) and `make_company` (Test Corp with edited filings), are defined twice, word for word: in `tests/analysis/conftest.py:180-199` and again in `tests/evaluation/conftest.py:8-27`. Three other places borrow them by importing a fixture from another package's conftest:

- `tests/cases/conftest.py:3` imports `company` from `tests.evaluation.conftest` (added by #751, which the gatekeeper flagged);
- `tests/llm/test_review.py:8` and `tests/llm/test_propose.py:15` import `company` from `tests.analysis.conftest`.

So a test package depends on another one for a fixture, and a change to one copy silently leaves the other behind. Pytest's own way to share a fixture across packages is a conftest above them.

## Plan

**Step 0. This doc.**

**Step 1. The two fixtures move to `tests/conftest.py`**, the conftest every test package already sees.

- `company` and `make_company` are defined once there, with the same bodies; `make_db` is imported inside each fixture (`from tests.analysis.conftest import make_db`), so the root conftest does not import Test Corp's builder (EDGAR fakes, market loaders) when a test that never asks for Test Corp runs.
- They are removed from `tests/analysis/conftest.py` and `tests/evaluation/conftest.py`. The evaluation conftest keeps only its `CHOICES` re-export (ten evaluation test files import `CHOICES` from it; that is a constant, not a fixture, and out of scope).
- `tests/cases/conftest.py` is deleted (its only line was the re-export).
- The fixture imports in `tests/llm/test_review.py` and `tests/llm/test_propose.py` go (with their `# noqa: F401`), and `test_propose.py`'s `run(company, …)` helper drops its `# noqa: F811`, since nothing named `company` is imported there any more.
- Exit: the same tests collect and pass (count before and after compared), `ruff check .`, `ruff format --check .` green.

**Step 2. A guard test** (`tests/test_fixture_homes.py`).

- Reads every `conftest.py` under `tests/` with `ast` and lists the functions decorated with `pytest.fixture` (bare, called, or `pytest.fixture(...)` with arguments).
- Reads every Python file under `tests/` and fails if one imports, by `from tests.<…>.conftest import <name>`, a name that is a fixture in that conftest. Each failure names the file, line, fixture and conftest, and says to define a shared fixture in `tests/conftest.py`.
- Non-fixture names (constants such as `CHOICES`, `AS_OF`, helpers such as `make_db`, `companyfacts`, `FakeEdgar`) stay importable: the rule is about fixtures only.
- Self-tests on synthetic sources: a fixture import fails, a constant import passes, `@pytest.fixture(autouse=True)` counts as a fixture.
- Exit: the guard passes on the tree after Step 1 and would have failed before it (checked by running it on `main`'s copies of the four files).

## Alternatives considered

- **Leave the fixtures in `tests/analysis/conftest.py` and import them elsewhere.** That is today's pattern for `tests/llm`, and the cross-package import the issue asks to remove.
- **Move Test Corp's whole builder (`companyfacts`, `make_db`, the market rows) out of `tests/analysis/conftest.py` into a plain helper module.** Cleaner in the long run, but 30-odd test files import its constants (`CHOICES`, `AS_OF`, `companyfacts`) from there; a move that size is a separate item, and nothing it fixes is broken.
- **A `pytest_plugins` line in each package's conftest.** Pytest deprecates `pytest_plugins` outside the root conftest, so it would end in the root anyway.

## Files to change

- `tests/conftest.py`, `tests/analysis/conftest.py`, `tests/evaluation/conftest.py`, `tests/cases/conftest.py` (deleted), `tests/llm/test_review.py`, `tests/llm/test_propose.py`.
- New: `tests/test_fixture_homes.py`.
- On merge: `docs/versions.md`, `docs/team-sync.md`. The build plan has no row for backlog items.

## Design review (dec.06.2026)

- **Explainer**: eleven points, taken or answered. (1, 2) Every `# noqa: F811` on a `company` parameter in the two llm test files goes, not only `run`'s, and `test_propose.py`'s import line keeps `AS_OF, CHOICES`. (3) The evaluation conftest drops `make_db` too; it keeps only `CHOICES`. (4) "Main's copies" means the five changed files (the analysis and evaluation conftests, the deleted cases conftest and the two llm tests): restored from `origin/main` over the branch, the guard fails with exactly the three imports, then the branch is restored. (5) The count is passed and skipped: 3,667 passed and 10 skipped before, 3,673 and 10 after (the six new guard tests). (6) The guard reads `@pytest.fixture`, `@fixture` and either called form, under any module alias (only the final name is read), and resolves relative imports; `from tests.x import conftest` is not used anywhere and not read. (7) A re-export like the old `tests/cases/conftest.py` is caught, because the guard reads every Python file under `tests/`, conftests included, and the name it imports is decorated in its source. (8) The tree imports as packages (`tests/` and each folder have `__init__.py`, default `prepend` mode), so `tests.analysis.conftest` is one module; the analysis tests already import it by that name. (9) Checked: no other file under `tests/` defines `company` or `make_company` (a second guard test pins that both live only in `tests/conftest.py`). (10) Line range corrected. (11) Ten files import `CHOICES` from the evaluation conftest (`test_cli`, `test_ranges_report`, `test_rescore`, `test_hindsight`, `test_basis_reports`, `test_harness`, `test_llm_variants`, `test_run_ranges`, `test_guidance`, `test_ranges`); unchanged.
- Analyst and professor not run: tests only, no number or method.
- **Found while building**: seven test files import a fixture from another *test module*, not a conftest (`conn` from `tests/news/test_store.py` in six, `base` from `tests/analysis/test_loss_year_tax.py` in one); in `tests/llm` that import shadows the package's own `conn` fixture. Out of this item's scope (the issue names conftests); filed as a follow-up.

## PR review (dec.06.2026)

- **Gatekeeper: GO.** 3,673 passed, 10 skipped; ruff clean; the sorted list of collected test names is identical on `main` and the branch (3,683 each, with the guard file added to both), so no test was lost; the moved fixtures have the same bodies; on `main`'s tree the guard fails with exactly the three imports. Notes: the doc's "eight" files is ten (fixed); a decorator imported under another name (`from pytest import fixture as fx`) is not read, used nowhere today, added to #759 with the test-module imports.

## Product impact

None. Tests only: no engine code, output, field, code, text or number changes. No brief question is served, changed or broken.

## Data

None needed. Test Corp is built from fixtures in memory.
