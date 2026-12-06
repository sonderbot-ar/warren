# Backlog #750: the code version from the kernel, so news no longer imports analysis

Issue: https://github.com/sonderbot-ar/warren/issues/750 (from #730, PR #748, `docs/designs/backlog-730-import-layers.md`) · Branch `backlog-750-code-version` · Version v0.10.100 when merged.

Status: Done (dec.06.2026). Merged as v0.10.100 (PR #753, merge `ecb6103`); gatekeeper GO (3,644 passed, 10 skipped; ruff clean); CI green. No follow-up issue.

## Problem

v0.10.99 declared a package order and pinned five wrong-way imports in `BACK_EDGES` (`tests/shared_kernel/test_import_layers.py:237`). One of them is `domains/news/cluster.py:26`, which imports `code_version` from `domains.analysis.runs` to stamp each clustering run with the git commit it ran from. News sits below analysis in the order, and the helper has nothing to do with analysis: it asks git for `HEAD` and whether tracked files changed. Every layer that stores something (analysis runs, evaluation batches, range builds, forecast origins, pipeline runs, clustering runs) uses it.

## Plan

**Step 0. This doc.**

**Step 1. `shared_kernel/code_version.py`** (new), `domains/analysis/runs.py`, `domains/news/cluster.py`.

- The function moves unchanged into the kernel: `git rev-parse HEAD`, plus `+dirty` when `git status --porcelain --untracked-files=no` prints anything, `"unknown"` when git is missing or the folder is not a repository. It gains one optional argument, `root: Path = REPO_ROOT` (the repository root, computed from the file's own place as before), so tests can point it at a scratch repository; every caller passes nothing, so every stored and future value is the same string as before.
- The kernel module imports only the standard library (and no Warren package, which the layer test checks for the whole kernel).
- `domains/analysis/runs.py` imports it (`from shared_kernel.code_version import code_version`), so `runs.code_version` is the same object and the six other callers (evaluation, orchestration, what-if) keep working untouched. `REPO_ROOT` stays in `runs.py` only if something else uses it (nothing does; it goes).
- `domains/news/cluster.py` imports it from the kernel.
- Tests (`tests/shared_kernel/test_code_version.py`): in a scratch `git init` repository, a clean commit gives the 40-character `HEAD`; a changed tracked file gives `HEAD+dirty`; an untracked file alone does not make it dirty; a folder outside any repository gives `"unknown"`; `runs.code_version is shared_kernel.code_version.code_version`; with no argument it equals `git rev-parse HEAD` of this repository (plus `+dirty` if the tree is dirty), the value stored before the move.
- Exit: suite, `ruff check .`, `ruff format --check .` green.

**Step 2. The pinned edge goes** (`tests/shared_kernel/test_import_layers.py`).

- Drop `("domains.news", "domains.analysis")` from `BACK_EDGES`; the list's own drift test fails until it is dropped, since a listed edge that no longer exists fails.
- `test_a_listed_edge_that_is_gone_fails` used that entry as its example; it now deletes `("domains.news", "domains.evaluation")`, still listed.
- New `test_news_no_longer_imports_analysis`, as v0.10.99 did for fundamentals: news has no edge to analysis, and still uses the calculator through no edge (it does not today, so the test checks only the first half).
- Exit: suite green; four back edges left.

## Alternatives considered

- **Move `code_version` to `shared_kernel/config.py`.** Config loads `.env` when imported; a git helper has no reason to do that. A module of its own is clearer.
- **Point every caller at the kernel.** Eleven import lines across evaluation, orchestration and analysis for no behaviour change. The issue asks only that news stop crossing up; `runs` keeps re-exporting the name. A later tidy-up can move the rest.
- **Pass the version into news from the caller.** Clustering is run from news's own command line, so there is no caller above it to pass it.

## Files to change

- `shared_kernel/code_version.py` (new), `domains/analysis/runs.py`, `domains/news/cluster.py`.
- Tests: `tests/shared_kernel/test_code_version.py` (new), `tests/shared_kernel/test_import_layers.py`.
- On merge: `docs/versions.md`, `docs/team-sync.md`. The build plan has no row for backlog items.

## Design review (dec.06.2026)

- **Explainer**: two blockers, both taken. (1) Copied as is, the root would be `parents[2]`, one level too high from `shared_kernel/`, and every value would read `unknown`: the kernel module uses `parents[1]`, and a test checks the default root is this repository and the value equals its `HEAD`. (2) "Nothing else uses `REPO_ROOT`" checked by grep: no other module or test reads `runs.REPO_ROOT`; it goes, with `subprocess` and `Path` from `runs.py`. Also taken: the gone-edge test's expected string changes with its example; the news test asserts no news → analysis edge and that news does reach the kernel; scratch repositories set a user name and email, and the outside-a-repository test sets `GIT_CEILING_DIRECTORIES` so git cannot find a repository above the scratch folder.
- Analyst and professor not run: a helper moved between packages, no number or method.

## PR review (dec.06.2026)

- **Gatekeeper: GO.** Every caller passes no argument, so each writes the same string; the root resolves to the repository and `code_version()` equals `git rev-parse HEAD`; nothing used the removed names. One wording note, taken in the #749 PR: the kernel does use outside packages (dotenv, pydantic), so the module says "no Warren package" instead of "no other package".

## Product impact

None. The app never reads the code version's source; no output, field, code or text changes. No brief question is served, changed or broken.

## Data

None needed. Stored code versions are strings written at run time; the function that writes new ones is the same function, so nothing stored is reread or changed.
