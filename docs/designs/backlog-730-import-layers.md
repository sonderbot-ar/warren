# Backlog #730: a test for the import rules, a declared package order, and today's wrong-way imports

Issue: https://github.com/sonderbot-ar/warren/issues/730 (from the paper review of scout #729, import-linter, NO-GO) · Branch `backlog-730-import-layers` · Version v0.10.99 when merged.

Status: Done (dec.06.2026). Merged as v0.10.99 (PR #748, merge `05b7e4b`); gatekeeper GO; CI green. Follow-ups: #749 (market → analysis), #750 (news → analysis), #751 (the case list and grid commands: news → evaluation, llm → evaluation, evaluation → orchestration).

## Problem

Decision 11 sets guardrails for new code: a source's adapter is its own (guardrail 1: the price layer must not import the news adapter, `docs/designs/backlog-112-market-day-end.md`, Step 1 and Alternatives), and the engine is a library that the command line and the web app only call (guardrail 4). Nothing checks either. Today both hold only because nobody broke them.

The scout's candidate, import-linter, was turned down on paper: a new dependency for a check stdlib `ast` can do, and the repo already walks its own source that way (`tests/shared_kernel/test_calendar.py`, `_source_files()`). The reviewers also found two-way imports between engine packages, many hidden inside functions, and asked that each pair be settled before anyone writes a fuller layer rule.

Measured on `main` at `5262159` (dec.06.2026), counting imports at module level and inside functions, between the packages `domains.<name>`, `shared_kernel`, `webapp` and `main.py`:

| Pair | Lower → upper | Upper → lower (the crossing back) | What crosses back |
|---|---|---|---|
| analysis ↔ fundamentals | 28 | 2 | `revenue_parts.py:70-71`: `financial_math` (pure math) and `reported.LENGTH_NOTE_DAYS` (one constant) |
| analysis ↔ market | 32 | 3 | `erp.py:16`, `yields.py:17`: `financial_math`; `store.py:18`: `coded` (refusal codes) |
| evaluation ↔ llm | 3 | 2 | `llm/propose.py:22`: `harness.ITEMS`, `_alternative`, `first_reported`; `llm/__main__.py:28`: `cases` |
| evaluation ↔ orchestration | 2 | 4 | `evaluation/__main__.py:298-299` (inside a function: the grid runs the pipeline); orchestration reads `cases` and `hindsight` |

Every other pair points one way. `shared_kernel` imports no other package, `domains.market` and `domains.news` never import each other, and no engine package imports `webapp`.

The table counts pairs only. A cycle can also run through three packages: `domains/news/__main__.py:21,30` imports `evaluation` (the case list, the grid), `evaluation` imports `llm`, and `llm` imports `news`; and `domains/news/cluster.py:26` imports `analysis.runs.code_version`. Step 2 therefore pins the edges that point the wrong way against a declared order, which catches a cycle of any length (any cycle has at least one such edge). In all, 235 crossings (one per imported package per import statement) cross between packages today (the issue's 44 counted only those inside functions).

## Plan

**Step 0. This doc.** Exit: the doc on the branch, reviewed.

**Step 1. The layer test** (`tests/shared_kernel/test_import_layers.py`, new).

- One `ast` walk over `_source_files()` (imported from `tests.shared_kernel.test_calendar`, which works since `tests/` and `tests/shared_kernel/` are packages; the helper is moved to the shared module only if a third user appears) collects every import with its file and line: `import a.b`, `from a import b` (as `a.b` and `a`, so `from domains import news` counts as news), relative imports resolved against the file's package (`main.py` has none to resolve; a relative import there fails), and `importlib.import_module` / `__import__` whose first argument is a literal absolute name. A dynamic import with any other argument, including a relative name, fails the test (none today), since the walk could not see where it goes. Imports under `if TYPE_CHECKING:` count too: they still tie the packages together for a reader.
- Each import maps to a package: `domains.<name>`, `shared_kernel`, `webapp`, or `main` (`main.py`); anything whose top name is not `domains`, `shared_kernel`, `webapp` or `main` (stdlib, third party) is ignored, so no stdlib list is needed.
- Rules, each failing with every offending `file:line`:
  - **R1.** `shared_kernel` imports neither `domains` nor `webapp` nor `main`.
  - **R2.** `domains.market` and `domains.news` never import each other (guardrail 1).
  - **R3.** Nothing in `domains`, `shared_kernel` or `main.py` imports `webapp` (guardrail 4: the app calls the engine, never the reverse).
- Mutation tests on small source strings: each rule catches a direct import, a `from domains import news`, an import inside a function, a relative import, and an `importlib.import_module("domains.news.gdelt")`; a non-literal `import_module(name)` fails; a stdlib `import calendar` is ignored.
- A sanity test: the walk finds at least 200 crossings (235 today) and sees `domains/market/store.py` importing `shared_kernel`, so a walk that reads nothing cannot pass.
- Exit: the rules pass on today's code; each mutation fails; suite, `ruff check .`, `ruff format --check .` green.

Ruff's `TID251` (banned imports) was the other zero-dependency route. Not taken: its ban list is per configuration, so a per-folder rule needs a nested config in each package, and it cannot express rule 2's "either way" or the list in Step 2.

**Step 2. A declared order, and today's wrong-way edges pinned** (same test file).

- `LAYERS` declares the order, lowest first: `shared_kernel`; `domains.fundamentals`; `domains.market` and `domains.news` (one level, which may not import each other, as R2); `domains.analysis`; `domains.llm`; `domains.evaluation`; `domains.orchestration`; then `webapp` and `main` on top. A package may import only packages on a lower level. This is engineering, the order the build plan's milestones already follow (sources, then analysis, then the AI steps, then evaluation and the pipeline); no design decision changes.
- `domains.analysis.financial_math` is a **leaf**: a test checks that it imports no Warren module (every import's top name is not `domains`, `shared_kernel`, `webapp` or `main`), and an import of it is not an edge to `domains.analysis`. It is the shared calculator every package may use (CLAUDE.md: it computes every number). An import counts as the leaf when it names the module (`import domains.analysis.financial_math`, `from domains.analysis import financial_math`, `from domains.analysis.financial_math import x`).
- `BACK_EDGES` is a dict keyed by `(from package, to package)`, each value a one-line reason with the follow-up issue that removes it. The test computes every edge to the same or a higher level and requires the set of their keys to equal `BACK_EDGES`'s keys: a new wrong-way edge fails, naming its `file:line`s; a listed edge that no longer exists fails too, so the list only shrinks. After Step 3 it holds five, with the way each should be removed (each a follow-up issue filed at merge):
  - `market → analysis` (`store.py:18`, the refusal codes in `analysis.coded`): the codes module moves below the sources.
  - `news → analysis` (`cluster.py:26`, `runs.code_version`): the code-version helper moves to `shared_kernel`.
  - `news → evaluation` (`news/__main__.py:21,30`: the case list in `evaluation/cases.py`, the grid): the case list moves below news, or the command moves up to orchestration's command line.
  - `llm → evaluation` (`llm/propose.py:22`: `harness.ITEMS`, `_alternative`, `first_reported`; `llm/__main__.py:28`: the case list): the same case-list move and a small module for the item helpers.
  - `evaluation → orchestration` (`evaluation/__main__.py:298-299`, inside the `run-grid` command, which runs the pipeline): the command moves to orchestration's command line.
- Mutation tests on small in-memory graphs (not by editing the code): an added `news → market` or `fundamentals → llm` edge fails; dropping a listed edge from the graph fails as stale; an import of the leaf adds no edge.
- Exit: the test passes on today's code (with Step 3, five listed edges); each mutation fails.

**Step 3. Close fundamentals → analysis** (`domains/fundamentals/period_lengths.py`, new; `domains/fundamentals/revenue_parts.py`; `domains/analysis/reported.py`). Done before Step 2's list is written, so the list never holds this edge.

- With `financial_math` a leaf, the one import left the wrong way is `LENGTH_NOTE_DAYS` (the 3-day period-length rule, v0.10.86). It moves to `domains/fundamentals/period_lengths.py`, a fact about filed periods that both the reported figures and the revenue parts use. `reported.py` imports it from there, so `reported.LENGTH_NOTE_DAYS` is the same object and the two tests that import it from `reported` pass unchanged. The value stays 3.
- Tests: `reported.LENGTH_NOTE_DAYS is period_lengths.LENGTH_NOTE_DAYS`; the existing period-length tests in `tests/analysis/test_reported.py` and `tests/fundamentals/test_revenue_parts.py` pass unchanged. `fundamentals → analysis` is not in `BACK_EDGES`.
- Exit: suite green; no output changes (a constant moved).

## Alternatives considered

- **import-linter** (scout #729): turned down by the analyst and the gatekeeper; a new dependency for what `ast` does in one test file.
- **Ruff `TID251`**: see Step 1.
- **Pin two-way pairs only** (the issue's framing). Misses the three-package cycle through news, evaluation and llm; a declared order catches every cycle.
- **Fix every wrong-way edge now.** Each of the five moves code between packages (refusal codes, the case list, a command) and deserves its own review; the list in Step 2 holds the line until then.
- **Order `market` and `news` above `fundamentals` or level with it.** `market/__main__.py:13` reads the universe from `fundamentals`; the universe is company data every source needs, so fundamentals sits lowest.
- **Count only module-level imports.** Many crossings are inside functions (44, per the issue), placed there to dodge a circular import at load time; they still tie the packages together.

## Files to change

- New: `tests/shared_kernel/test_import_layers.py`, `domains/fundamentals/period_lengths.py`.
- `domains/fundamentals/revenue_parts.py` (its import of the constant now from `period_lengths`), `domains/analysis/reported.py` (the definition replaced by an import).
- On merge: `docs/versions.md`, `docs/team-sync.md`. The build plan has no row for backlog items.

## Product impact

None. The app calls `domains.analysis` and `shared_kernel`, and rule R3 only forbids the engine from importing the app. No output, field, code or text changes; no brief question is served, changed or broken.

## Data

None needed: source code only.

## Design review (dec.06.2026)

- **Explainer**: no blockers, 16 notes. Taken: the table's columns named; the 44 figure explained (inside functions only) and the real total given (235); the sanity floor set from it (200); how `_source_files` is imported; relative names, `main.py` and the stdlib rule stated; R1–R3 alone let a new wrong-way one-way edge pass, and pairs miss longer cycles (news → evaluation → llm → news exists): Step 2 now declares an order and pins every wrong-way edge, which catches both; `BACK_EDGES`'s shape and the stale check stated; the Step 2 exit is the in-memory mutation tests; directions written as "from → to" with each module located; Step 0 has an exit; Step 3's file changes said exactly. Item 14 checked: `financial_math.py` imports only `math`, `collections.abc`, `dataclasses` and `typing`, and Step 2's test enforces it.
- Analyst and professor not run: code structure only, no number or method.

## PR review (dec.06.2026)

- **Gatekeeper: GO** (309 passed on the touched tests, full suite 3,634 passed, 10 skipped; ruff clean). It listed the live wrong-way edges and found exactly the five in `BACK_EDGES`. Notes taken in the PR: an aliased `from importlib import import_module as load` is now followed (mutation cases added); the count is 235 crossings, not 231; `package_of` says that `domains` alone has no package (R1 and R3 skip it, the level test refuses it). Not taken: `exec`, `runpy` and loading by file path are not followed (none in the code; a walk cannot read every string it runs); a new top-level folder must be added to `_source_files()` (`tests/shared_kernel/test_calendar.py:27-29`) to be seen, as for the day-end scan. Follow-ups filed at merge: #749, #750, #751 (one issue covers the three edges that share the case list and the grid commands).
