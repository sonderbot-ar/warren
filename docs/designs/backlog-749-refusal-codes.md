# Backlog #749: market's refusal codes from below the sources

Issue: https://github.com/sonderbot-ar/warren/issues/749 (from #730, PR #748, `docs/designs/backlog-730-import-layers.md`) · Branch `backlog-749-refusal-codes` · Version v0.10.101 when merged (v0.10.100 is #750).

Status: In progress (dec.06.2026).

## Problem

`domains/market/store.py:18` imports `ENGINE_REFUSAL_CODES`, `Coded` and `require_code` from `domains.analysis.coded`: a data source reaching up to the analysis layer, pinned in `BACK_EDGES` (`tests/shared_kernel/test_import_layers.py`). Market needs three things: the `Coded` shape (code, params, English text), the `require_code` guard, and a set of codes to check its own refusals against. The whole catalogue cannot move to the kernel: `analysis/coded.py` also imports `statutory_tax.JURISDICTIONS` and, inside `coded_warnings`, `fundamentals.universe.CoverageWarning`, and its note codes are analysis's business.

## Plan

**Step 0. This doc.**

**Step 1. The shape and the guard in the kernel** (`shared_kernel/coded.py` new, `domains/analysis/coded.py`).

- `Coded` (frozen dataclass: `code`, `params`, `text`) and `require_code(code, allowed, kind)` move unchanged to `shared_kernel/coded.py`, standard library only. `domains/analysis/coded.py` imports both from there, so `analysis.coded.Coded` and `analysis.coded.require_code` are the same objects and the 30 modules that import them from analysis keep working untouched; stored and returned `Coded` values compare equal as before.
- Tests (`tests/shared_kernel/test_coded.py`): the re-exports are the kernel's objects; `require_code` passes `None` and a listed code and raises `RuntimeError` naming the kind for any other; `Coded` is frozen.

**Step 2. Market owns its codes** (`domains/market/store.py`, `tests/analysis/test_refusal_codes.py`).

- `store.MARKET_REFUSAL_CODES`: the seven codes market raises today (`market_data_not_loaded`, `market_data_not_refreshed`, `market_year_end_missing`, `no_price_on_date`, `too_few_return_weeks`, `no_risk_free_rate`, `erp_too_few_years`). `MarketDataError` checks its code against this set, with the same kind "engine refusal", so the error text is unchanged.
- The run's refusal catalogue (`REFUSAL_GROUPS`, `ENGINE_REFUSAL_CODES`) stays in analysis, unchanged: it is the union of the engine's and market's codes, which the app's text covers.
- Tests: `MARKET_REFUSAL_CODES <= ENGINE_REFUSAL_CODES`; the codes raised in the four market files (the existing AST scan) are exactly `MARKET_REFUSAL_CODES`, so a new market code must be added to both sets; a `MarketDataError` with an engine-only code (`no_share_count`) is now refused. This narrows what market may raise to what it does raise; no raise changes.

**Step 3. The pinned edge goes** (`tests/shared_kernel/test_import_layers.py`).

- Drop `("domains.market", "domains.analysis")` from `BACK_EDGES`. Market still imports the calculator (`erp.py`, `yields.py`), which is not an edge; a new test checks both, as the fundamentals test does.
- Exit: suite, `ruff check .`, `ruff format --check .` green; three back edges left (with #750 merged).

## Alternatives considered

- **Move the whole catalogue to the kernel.** It would drag `JURISDICTIONS` and the fundamentals warning class down, or split the file awkwardly; note codes are analysis's.
- **Move `ENGINE_REFUSAL_CODES` alone to the kernel.** Keeps market checking against a list it mostly never raises, and puts an engine catalogue in the kernel. Market owning its seven codes, with a test that they are in the catalogue, puts each fact where it belongs.
- **Drop the check in market.** `require_code` exists so an unknown code fails loudly (#519); keep it.

## Files to change

- `shared_kernel/coded.py` (new), `domains/analysis/coded.py`, `domains/market/store.py`.
- Tests: `tests/shared_kernel/test_coded.py` (new), `tests/analysis/test_refusal_codes.py`, `tests/shared_kernel/test_import_layers.py`.
- On merge: `docs/versions.md`, `docs/team-sync.md`.

## Product impact

None. The refusal codes and groups the app reads (`REFUSAL_GROUPS`, `ENGINE_REFUSAL_CODES`, `refusal()`) are unchanged; no code, param or text changes. No brief question is served, changed or broken.

## Data

None needed.
