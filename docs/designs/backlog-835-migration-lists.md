# Backlog #835: migration tests build the list still to apply from the migrations folder

Status: merged (dec.12.2026) as v0.10.133, PR #836, merge `df63ce4`. Branch `backlog-835-migration-lists`. From the gatekeeper's review of PR #833 (backlog #831, `docs/designs/backlog-831-migration-helpers.md`).

## Problem

Every migration test that upgrades an older database to today's head asserts the exact list the runner applied, written out by hand: `apply_migrations(conn) == [18, 19, ..., 27]`. Some also assert `current_schema_version(conn) == 27`. The issue names two files (`test_migration_0019.py`, `test_migration_0023.py`), but a scan of `tests/` finds 19 such assertions in 15 files:

- `tests/shared_kernel/test_migration_0017.py` (list and head), `0018` (list and head), `0019` (list, and head in the late-0018 test), `0020`, `0021`, `0022`, `0023`, `0024`, `0025`
- `tests/fundamentals/test_revenue_part_filings.py`, `tests/evaluation/test_llm_variants.py`, `tests/evaluation/test_ranges_scaled_stored.py`, `tests/orchestration/test_state_telemetry.py`, `tests/llm/test_calls.py`, `tests/news/test_store.py` (two)

So each new migration has to edit about 15 test files that have nothing to do with it, and a track that forgets one gets a red CI it has to chase. Worse, the edit is mechanical, so it invites a careless "make it pass" habit on assertions.

## Plan

**Step 0. This doc and its review.** Explainer only: tests only, no number, method or output changes, as for #8, #34, #807 and #831. Exit: review recorded below.

**Step 1. Two helpers, every site.** In `tests/shared_kernel/migration_helpers.py`:

- `versions_after(version)`: every version in `list_migrations()` (the real folder, `shared_kernel/migrations/`) above `version`, in order.
- `latest_version()`: the highest version in `list_migrations()`.

Each of the 19 assertions above uses them: `apply_migrations(conn) == versions_after(17)` where it read `[17+1, ..., 27]`, `current_schema_version(conn) == latest_version()` where it read `27`. The starting version in each call is the one the test already applied by hand (its folder filter), so the assertion means exactly what it did: the runner applied every migration above the starting one, in order, and nothing else. Checks that do not name the head stay literal: 0019's `apply_migrations(conn) == [18]` (the late 0018 still applies after 0019 and its successors), `max(apply_migrations(conn, old)) == 11`, `current_schema_version(conn) == 25` after a partial upgrade, and `== []` on a database already at head.

Tests for the helpers themselves: `versions_after(0)` equals every version in the folder and starts at 1; `versions_after(latest_version())` is empty; the list is strictly increasing; `versions_after(17)` has no version at or below 17. Exit: full suite green with the same count of tests as before plus the new ones.

**Step 2. A guard so the habit does not come back.** A test in `tests/shared_kernel/test_migration_helpers.py` reads every `tests/**/*.py` file with Python's `ast` module and fails, naming file and line, on:

1. `apply_migrations(conn) == [...]`, called with one argument (the real folder), where the list literal holds the integer `latest_version()` as computed when the guard runs: a literal list that reaches today's head. A call that passes its own folder as a second argument tests the runner on a made-up folder and keeps its literal; a literal that stops short of the head (0019's `== [18]`) is a fact about one migration, not the head, and is allowed;
2. `current_schema_version(<any arguments>) == N` where `N` is an integer literal equal to `latest_version()` at run time. Literals below the head (`== 25` after a partial upgrade to 25) are allowed.

Either side of `==` is read, and a `version` from `list_migrations()` is the first item of each `(version, path)` pair. The guard parses code only, so the banned shapes written inside string literals for its self-check (below) are not seen. It also checks itself: given a small source string with each banned shape, it reports it; given the allowed shapes (`== [18]`, `== [2]` with a folder argument, `== []`, `== versions_after(17)`, `== 25`), it does not. Exit: the guard passes on the tree after Step 1, and fails when one Step 1 site is put back to its literal by hand (a throwaway edit, not committed, reported in Results). `pytest -q`, `ruff check .`, `ruff format --check .` green.

No data step: no code under `domains/`, `shared_kernel/` or `webapp/` changes, so no stored number can change.

## Alternatives considered

- **Only the two files the issue names.** Leaves 13 more files to edit on each new migration; the cost the issue describes stays.
- **Assert only that the head is reached, not the list.** Weaker: it would no longer notice a runner that skips or reorders a migration. Building the list from the folder keeps the full check.
- **A shared fixture that upgrades and returns the applied list.** Hides the starting version in the fixture; the plain function keeps it visible in each test.
- **A regex scan instead of `ast`.** Several sites span many lines after `ruff format`; `ast` reads them as one comparison.

## Files to change

- `tests/shared_kernel/migration_helpers.py` (two helpers)
- `tests/shared_kernel/test_migration_helpers.py` (new: helper tests and the guard)
- the 15 test files listed above (assertions only)
- this doc, then `docs/versions.md`, `docs/team-sync.md` and the issue on merge

## Product impact

None. Tests only; no call, field, code, text or number the app reads changes.

## Design review

dec.12.2026, explainer (read only, from the doc alone). Restated the plan correctly. Nine points, answered here: (1) rule 1 as first written would have flagged 0019's `== [18]`, which Step 1 keeps; the rule now bans only a literal list holding today's head, so `[18]` passes; (2) "the literal latest version" is now `latest_version()` computed at run time, and `== 25` is allowed because it is below the head; (3) the helpers take the version from each `(version, path)` pair, now said; (4) each site's starting version was checked against its folder filter while building (0017 from `<= 16`, 0018 from `<= 17`, 0019 from `<= 17`, 0020 to 0025 from the version below, 0026 test in fundamentals from `<= 25`, 0027 from `<= 26`, LLM variants from `<= 15`, telemetry from `<= 14`, LLM calls from `<= 11`, news from `<= 8` and `<= 10`), and a wrong one fails the test, since the list would differ; (5, 6) Results and this section are added; (7) the guard parses code, so its own string fixtures are not seen, now said; (8) `current_schema_version` is matched with any arguments; (9) the exit's throwaway edit is now described.

## Results

dec.12.2026. `tests/shared_kernel/migration_helpers.py` gains `versions_after(version)` and `latest_version()`, both read from `list_migrations()`. All 19 assertions in the 15 files listed above now use them, each starting from the version its own folder filter stops at (16 for 0017; 17 for 0018 and 0019; 19 to 24 for 0020 to 0025; 25 and 26 for the revenue-parts and scaled-range tests; 15, 14 and 11 for LLM variants, telemetry and LLM calls; 8 and 10 for the two news tests); a wrong start would change the list and fail. No test file outside `tests/` changes, and no assertion is dropped: each still checks the exact list applied, in order. The literal checks that do not name the head stay (0019's `[18]`, `[2]` on a made-up folder, `== []`, `== 25`).

`tests/shared_kernel/test_migration_helpers.py` (new, 18 tests) holds the helper tests (they landed with the guard in the Step 2 commit rather than Step 1) and the guard, which parses every file under `tests/`. Throwaway edit, run by hand and not committed: `test_migration_0023.py` put back to `[23, 24, 25, 26, 27]` makes the guard fail naming `tests/shared_kernel/test_migration_0023.py:12`. Full suite: 4,061 passed, 10 skipped (4,043 before, plus the 18 new tests); `ruff check .` and `ruff format --check .` clean. No code under `domains/`, `shared_kernel/` or `webapp/` changes.

## PR review

dec.12.2026. Gatekeeper GO on PR #836 (full suite 4,061 passed, 10 skipped; ruff clean; only tests and this doc change). It checked every site's starting version against its folder filter, and its own breaks (a literal put back in 0023, a wrong start in 0020) each failed. Not blocking: the guard misses shapes none of today's tests use (the real folder passed explicitly, a chained `==`, `range()` or a tuple, a result stored in a variable first), filed as #837.
