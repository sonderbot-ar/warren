# Backlog #730: a test for the import rules, and a list of today's two-way imports

Issue: https://github.com/sonderbot-ar/warren/issues/730 (from the paper review of scout #729, import-linter, NO-GO) · Branch `backlog-730-import-layers` · Version v0.10.99 when merged.

Status: In progress (dec.06.2026).

## Problem

Decision 11 sets guardrails for new code: a source's adapter is its own (guardrail 1: the price layer must not import the news adapter, `docs/designs/backlog-112-market-day-end.md`, Step 1 and Alternatives), and the engine is a library that the command line and the web app only call (guardrail 4). Nothing checks either. Today both hold only because nobody broke them.

The scout's candidate, import-linter, was turned down on paper: a new dependency for a check stdlib `ast` can do, and the repo already walks its own source that way (`tests/shared_kernel/test_calendar.py`, `_source_files()`). The reviewers also found two-way imports between engine packages, many hidden inside functions, and asked that each pair be settled before anyone writes a fuller layer rule.

Measured on `main` at `5262159` (dec.06.2026), counting imports at module level and inside functions, between the packages `domains.<name>`, `shared_kernel`, `webapp` and `main.py`:

| Pair | One way | Other way | What crosses back |
|---|---|---|---|
| analysis ↔ fundamentals | 28 | 2 | `revenue_parts.py:70-71`: `financial_math` (pure math) and `reported.LENGTH_NOTE_DAYS` (one constant) |
| analysis ↔ market | 32 | 3 | `erp.py:16`, `yields.py:17`: `financial_math`; `store.py:18`: `coded` (refusal codes) |
| evaluation ↔ llm | 3 | 2 | `llm/propose.py:22`: `harness.ITEMS`, `_alternative`, `first_reported`; `llm/__main__.py:28`: `cases` |
| evaluation ↔ orchestration | 2 | 4 | `evaluation/__main__.py:298-299` (inside a function: the grid runs the pipeline); orchestration reads `cases` and `hindsight` |

Every other pair points one way. `shared_kernel` imports no other package, `domains.market` and `domains.news` never import each other, and no engine package imports `webapp`.

## Plan

**Step 0. This doc.**

**Step 1. The layer test** (`tests/shared_kernel/test_import_layers.py`, new).

- One `ast` walk over `_source_files()` (imported from `test_calendar`, not copied) collects every import with its file and line: `import a.b`, `from a import b` (as `a.b` and `a`, so `from domains import news` counts as news), relative imports resolved against the file's package, and `importlib.import_module` / `__import__` with a literal string. A dynamic import whose name is not a literal fails the test (none today), since the walk could not see where it goes. Imports under `if TYPE_CHECKING:` count too: they still tie the packages together for a reader.
- Each import maps to a package: `domains.<name>`, `shared_kernel`, `webapp`, or `main` (`main.py`); anything else (stdlib, third party) is ignored.
- Rules, each failing with every offending `file:line`:
  - **R1.** `shared_kernel` imports neither `domains` nor `webapp` nor `main`.
  - **R2.** `domains.market` and `domains.news` never import each other (guardrail 1).
  - **R3.** Nothing in `domains`, `shared_kernel` or `main.py` imports `webapp` (guardrail 4: the app calls the engine, never the reverse).
- Mutation tests on small source strings: each rule catches a direct import, a `from domains import news`, an import inside a function, a relative import, and an `importlib.import_module("domains.news.gdelt")`; a non-literal `import_module(name)` fails; a stdlib `import calendar` is ignored.
- A sanity test: the walk finds more than 300 cross-package imports and sees `domains/market/store.py` importing `shared_kernel`, so a walk that reads nothing cannot pass.
- Exit: the rules pass on today's code; each mutation fails; suite, `ruff check .`, `ruff format --check .` green.

Ruff's `TID251` (banned imports) was the other zero-dependency route. Not taken: its ban list is per configuration, so a per-folder rule needs a nested config in each package, and it cannot express rule 2's "either way" or the list in Step 2.

**Step 2. Two-way imports pinned** (same test file).

- The walk builds the package graph. `domains.analysis.financial_math` is treated as a **leaf**: a test checks it imports only the standard library, and an import of it is not counted as an edge to `domains.analysis` (it is the shared calculator every package may use; CLAUDE.md names it as where every number is computed).
- `TWO_WAY` lists today's remaining two-way pairs, each with the direction it should point and the follow-up that fixes it. The test fails when a new two-way pair appears, and also when a listed pair no longer exists, so the list only shrinks and never goes stale.
- Directions recorded here (engineering, no design decision changes): sources (`fundamentals`, `market`, `news`) sit below `analysis`; `analysis` below `llm`; `llm` below `evaluation`; `evaluation` below `orchestration`. So:
  - **analysis → market only.** `store.py` reads `coded` for its refusal codes; the codes module would move down (to `shared_kernel`, or a market-owned module). Follow-up issue.
  - **evaluation → llm only.** `propose.py` reads the case list and the harness's item helpers; those would move to a small module both use. Follow-up issue.
  - **orchestration → evaluation only.** The grid command runs the pipeline from inside the evaluation command line; that command would move to orchestration's command line. Follow-up issue.
- Exit: the test passes with three listed pairs after Step 3; removing one pair's entry fails it; adding an import from `domains/news` to `domains/analysis` in a scratch copy shows a new pair (checked by a mutation test on a small graph, not by editing the code).

**Step 3. Close analysis ↔ fundamentals** (`domains/fundamentals/period_lengths.py`, new; `domains/fundamentals/revenue_parts.py`; `domains/analysis/reported.py`).

- With `financial_math` a leaf, the one import left the wrong way is `LENGTH_NOTE_DAYS` (the 3-day period-length rule, v0.10.86). It moves to `domains/fundamentals/period_lengths.py`, a fact about filed periods that both the reported figures and the revenue parts use. `reported.py` imports it from there, so `reported.LENGTH_NOTE_DAYS` is the same object and the two tests that import it from `reported` pass unchanged. The value stays 3.
- Tests: `reported.LENGTH_NOTE_DAYS is period_lengths.LENGTH_NOTE_DAYS`; the existing period-length tests in `tests/analysis/test_reported.py` and `tests/fundamentals/test_revenue_parts.py` pass unchanged. The pair drops out of `TWO_WAY`.
- Exit: suite green; no output changes (a constant moved).

## Alternatives considered

- **import-linter** (scout #729): turned down by the analyst and the gatekeeper; a new dependency for what `ast` does in one test file.
- **Ruff `TID251`**: see Step 1.
- **Fix all four cycles now.** Each of the other three moves code between packages (refusal codes, the case list, a command) and deserves its own review; the list in Step 2 holds the line until then.
- **Count only module-level imports.** Most crossings back are inside functions (44, per the issue), placed there to dodge a circular import at load time; they still tie the packages together.

## Files to change

- New: `tests/shared_kernel/test_import_layers.py`, `domains/fundamentals/period_lengths.py`.
- `domains/fundamentals/revenue_parts.py`, `domains/analysis/reported.py` (Step 3, one import each).
- On merge: `docs/versions.md`, `docs/team-sync.md`. The build plan has no row for backlog items.

## Product impact

None. The app calls `domains.analysis` and `shared_kernel`, and rule R3 only forbids the engine from importing the app. No output, field, code or text changes; no brief question is served, changed or broken.

## Data

None needed: source code only.
