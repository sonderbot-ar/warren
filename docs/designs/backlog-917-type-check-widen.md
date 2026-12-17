# Backlog #917: the type check widens to cases, news and market

Status: merged (dec.17.2026) as v0.10.158, PR #919, merge `e7ef055`; gatekeeper GO with no blocking items (its non-blocking notes 1, 2 and 4 fixed in the PR; note 3, a typo'd `pandas.*` submodule, is the known cost in Step 1.2). Branch `backlog-917-mypy-widen`. Follow-up to #905 (v0.10.157, PR #916; design in `docs/designs/backlog-905-type-check.md`).

## Problem

CI's `mypy` step reads only `shared_kernel/` and `domains/llm/`. #917 asks to widen it one domain at a time, smallest first, with each finding fixed the way #905 did (types written down; a behaviour change named and tested). Its table on dec.17.2026: `domains/cases/` 0 errors, `domains/news/` 3, `domains/market/` 5. Suggested first patch: those three together.

Measured on this branch (mypy 2.5.0, the #905 configuration, every pinned dependency installed): 8 findings in 5 files, of which 2 are imports of third-party libraries with no types (pandas, yfinance).

## Plan

**Step 0. This doc.** The change is configuration plus type fixes with one behaviour change on a path real runs do not reach, so the design review is the gatekeeper's PR review (as for the #905 record patches). Exit: doc committed with the code.

**Step 1. The scope, the overrides and the 8 findings (one commit).**

1. `pyproject.toml`: `files` gains `domains/cases`, `domains/news`, `domains/market`.
2. `pyproject.toml`: one `[[tool.mypy.overrides]]` table, `module = ["pandas", "pandas.*", "yfinance", "yfinance.*"]`, `ignore_missing_imports = true`. This is the #905 condition written down ("pandas stays `Any`; no stub hunt"): mypy refuses an untyped import in a checked file (`import-untyped`), and the scope forbids `# type: ignore`. Without it the only routes are `pandas-stubs` (a stub hunt, and it would type every pandas value, against the #905 condition) or an `importlib` dodge that hides the import. This reverses one line of the #905 design (its Step 1 config had no `overrides`, and its round-3 review checked the allow-list refused them); the key is now allowed only in the shape the config test pins. Known cost: a typo'd `pandas.*` submodule import passes mypy (the import itself fails in tests).
3. Findings, all but one types the code already obeyed:
   - `market/store.py` `record_fetch`: `cursor.lastrowid` is `int | None`; after an INSERT sqlite3 always sets it. Returned through `shared_kernel.database.inserted_id` (#905's helper: the id, or `MissingRow` naming the row).
   - `market/erp.py` `equity_risk_premium` (2 findings): read `selected_fetch(...)["content_sha256"]`, which is `Row | None`. **Behaviour:** a new `store.loaded_fetch` returns the fetch or raises `MarketDataError` with code `market_data_not_loaded` (the text and code `require_coverage` and `split_factor` already raised; both now call it). Before, a missing download here was a bare `TypeError`. Real runs never reach it: `annual_total_returns` reads the same download first and refuses earlier.
   - `news/store.py` `ingest_file` (2 findings): `records` written as `list[ArticleRecord]`; the unpack runs `if content is not None` instead of `if not failed`. The two are the same condition (content is set exactly when the download did not fail).
   - `news/cluster.py` `items_as_of`: `items` is `list(earliest.values())` (it was reassigned from a dict view to a list).
   - `market/prices.py` (2): the overrides above.
4. `domains/analysis/reading_rules.md`: a row under version 19 for the new fingerprint (market's modules are in it); no read, selection or derivation changes.
5. Tests: `tests/shared_kernel/test_type_check.py` keeps all five directories in the scope (and so its no-ignore scan covers them), allows the `overrides` key, and pins every override to untyped third-party libraries only, with only `ignore_missing_imports` (never a module of this repository). `tests/market/test_prices.py` checks `loaded_fetch` and `split_factor` name what to load when nothing is loaded.

Exit: `mypy` clean on 39 files; ruff, ruff format and pytest green.

## Alternatives considered

- **`pandas-stubs`.** Types pandas values, which would turn every `DataFrame` access in market into a finding; the #905 review chose `Any` for pandas. Rejected.
- **One domain per patch.** #917 itself suggested these three together: 8 findings, one reviewer pass.
- **An `assert` for `lastrowid`.** Asserts vanish under `python -O`; #905's `inserted_id` already names the row.

## Files

`pyproject.toml`, `domains/market/{store,prices,erp}.py`, `domains/news/{store,cluster}.py`, `tests/shared_kernel/test_type_check.py`, `tests/market/test_prices.py`, `domains/analysis/reading_rules.md`, this doc.

## Product impact

None. No call, field, code, text or number the app reads changes; `webapp/` stays outside the scope. The one behaviour change turns an unreachable bare error into the existing `market_data_not_loaded` refusal, which the app already has words for.

## What is next

`domains/orchestration/` (42 findings) and `webapp/` (4, the front-end team's code: post in `docs/team-sync.md` first), then fundamentals, evaluation and analysis, each its own patch under #917.
