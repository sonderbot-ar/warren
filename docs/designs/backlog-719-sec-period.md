# Backlog #719 item 2: the SEC's own period for each revenue-part filing

Issue: https://github.com/sonderbot-ar/warren/issues/719 (item 2, from the review of PR #718) · Branch `backlog-719-sec-period` · Version v0.10.112 when merged.

Status: In progress (dec.08.2026).

## Problem

Revenue parts (`domains/fundamentals/revenue_parts.py`) order the filings of one day in one case: an amendment filed the same day as the one original it amends comes after it (`_tiered`, rule in `filing_order.later_same_day`, Exchange Act Rule 12b-15). The rule needs each filing's *own period*, so that a 10-K/A of last year filed beside this year's 10-K is never read as amending it. Today that period is inferred: the latest `period_end` among the filing's stored revenue rows (`_tiered`, `revenue_parts.py` around line 518). That is a guess from the facts a filing happens to carry. A 10-K/A that restates only an older comparative year, or that carries revenue rows for a later stub period, would get the wrong own period, and the pair would stay unordered (or, in the worst case, an unrelated pair would be ordered).

The SEC states the period itself. Each filing's row in the Financial Statement and Notes data sets (`sub.txt`) carries `period` (the balance-sheet date, rounded to the nearest month end, the same rounding as the facts' `ddate`), `fy` and `fp`. Warren's FSN cache already keeps them (`fsn_client.SUB_COLUMNS`), but `load_file` drops them: only `form` and `filed` reach `revenue_part_facts`.

Measured on the stored data (snapshot of dec.01.2026): 285 revenue-part filings, every one found in the cached file it was loaded from, and for all 285 the SEC's `period` equals the latest `period_end` among its rows. So nothing changes on the eight companies today; this replaces a guess with the filer's own statement and adds a check that would show the day the two disagree.

`prevrpt` is never used: the SEC sets it as of the data set's later cut-off, so it is not point-in-time (#719).

## Plan

**Step 0. This doc.**

**Step 1. Store each filing's SEC period.**

- Migration `0026_revenue_part_filings.sql`: a table `revenue_part_filings`, one row per filing (`accession_no` primary key, `cik` zero-padded, `form`, `filed_at`, `period` ISO date, `fy` integer or NULL, `fp` text or NULL, `source_file` referencing `revenue_part_files`). `fy` and `fp` are stored as the SEC gives them (`fy` is known to be wrong at times, #316), for later checks; nothing reads them yet.
- `load_file` writes one row per `sub` it owns: the same rule as the facts (an accession already stored from another file is skipped whole), `INSERT OR IGNORE`, so loading a file twice adds nothing. A `sub` with an unreadable `period` (empty or not eight digits) is not stored; the filing then falls back to the inferred period (Step 2).
- `backfill_filings(conn, cache_dir)`: fills the table for every file already in `revenue_part_files` from its cached copy (`fsn_client.read_cached`), no download; a file with no cached copy is listed, not an error. Command `python -m domains.fundamentals revenue-parts filings [--backfill] [--json]`.
- Tests (`tests/fundamentals/test_revenue_part_filings.py`): the migration on a database at 25; `load_file` stores the sub's period, fy and fp; idempotent; an accession owned by another file is not stored twice; a blank period is skipped; the backfill reads the cache and lists a missing cached file; the migration lists in older migration tests end at 26.
- Exit: on real data, after `--backfill`, 285 of 285 filings have a stored period.

**Step 2. Order by the SEC's period, and check it against the facts.**

- `_rows` reads the stored periods of the filings it returns (same `cik IN … AND filed_at <= as_of` cut, so nothing after `as_of`); `_tiered` takes an optional `periods: dict[accession → date]` and uses the SEC's period as a filing's own period when stored, else the latest `period_end` as today.
- `period_checks(conn)`: every stored filing whose SEC period differs from the latest `period_end` among its revenue rows, and every filing with rows but no stored period. Printed by `revenue-parts filings` (counts, then one line each).
- Tests: a same-day 10-K and 10-K/A whose rows' latest `period_end` differ but whose SEC period is the same are ordered (tier 1 on the amendment), where the old rule left them unordered; the reverse case (same latest `period_end`, different SEC periods) stays unordered; no stored period falls back to the old rule; the checks list a mismatch and a missing period.
- Exit: on real data, `revenue-parts filings` reports 0 mismatches and 0 missing; every company's `revenue-parts show` output for its latest year and quarter is byte-identical to `main`'s.

## Alternatives considered

- **Keep inferring the period** (today): works on the eight companies, but rests on which rows a filing happens to carry.
- **Add `period`, `fy`, `fp` as columns of `revenue_part_facts`**: repeats the filing's fields on every fact (12,786 rows for 285 filings) and needs a rebuild of the table; a filing table is the normal form and leaves room for the acceptance time (#714 item 3) later.
- **Download the FSN zips again**: not needed; the cache already holds the three fields.
- **Use `fy`/`fp` as the own period** (as the facts layer does with the companyfacts `fy`/`fp`): the SEC's `fy` is sometimes off by a year (#316), while `period` is a date the filer states on the cover; the date is the safer key.

## Files to change

- `shared_kernel/migrations/0026_revenue_part_filings.sql` (new).
- `domains/fundamentals/revenue_parts.py`: `load_file`, `_rows`, `_tiered`, `backfill_filings`, `period_checks`.
- `domains/fundamentals/__main__.py`: `revenue-parts filings`.
- Tests: new `tests/fundamentals/test_revenue_part_filings.py`; migration lists in `tests/shared_kernel/test_migration_00{18,19,20,21,24}.py`, `tests/llm/test_calls.py`, `tests/evaluation/test_llm_variants.py`, `tests/orchestration/test_state_telemetry.py`.
- On merge: `docs/versions.md`, `docs/team-sync.md`, the issue.

## Product impact

None on the brief's questions. No call, field, note code or English text is added, renamed or removed in what the app reads (`revenue_parts.read` and `reported_period`); the new table and command are internal. On the eight companies no output changes (Step 2's exit). On a future company whose same-day amendment carries rows for a different latest period than its original, the amendment would now be read as the newer filing, as Rule 12b-15 says, instead of the pair staying unordered.

## Where the work stopped

- dec.08.2026: design doc written; review next.
