# Backlog #757: one shared home for Test Corp's company fixture

Issue: https://github.com/sonderbot-ar/warren/issues/757 (from the PR #756 gatekeeper, backlog #751) · Branch `backlog-757-test-fixtures` · Version v0.10.103 when merged.

Status: In progress (dec.06.2026).

## Problem

Test Corp, the made-up company most engine tests run on, is built by `make_db` in `tests/analysis/conftest.py`. Its two pytest fixtures, `company` (a database holding Test Corp) and `make_company` (Test Corp with edited filings), are defined twice, word for word: in `tests/analysis/conftest.py:180-199` and again in `tests/evaluation/conftest.py:8-28`. Three other places borrow them by importing a fixture from another package's conftest:

- `tests/cases/conftest.py:3` imports `company` from `tests.evaluation.conftest` (added by #751, which the gatekeeper flagged);
- `tests/llm/test_review.py:8` and `tests/llm/test_propose.py:15` import `company` from `tests.analysis.conftest`.

So a test package depends on another one for a fixture, and a change to one copy silently leaves the other behind. Pytest's own way to share a fixture across packages is a conftest above them.

## Plan

**Step 0. This doc.**

**Step 1. The two fixtures move to `tests/conftest.py`**, the conftest every test package already sees.

- `company` and `make_company` are defined once there, with the same bodies; `make_db` is imported inside each fixture (`from tests.analysis.conftest import make_db`), so the root conftest does not import Test Corp's builder (EDGAR fakes, market loaders) when a test that never asks for Test Corp runs.
- They are removed from `tests/analysis/conftest.py` and `tests/evaluation/conftest.py`. The evaluation conftest keeps only its `CHOICES` re-export (eight evaluation test files import `CHOICES` from it; that is a constant, not a fixture, and out of scope).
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

## Product impact

None. Tests only: no engine code, output, field, code, text or number changes. No brief question is served, changed or broken.

## Data

None needed. Test Corp is built from fixtures in memory.
