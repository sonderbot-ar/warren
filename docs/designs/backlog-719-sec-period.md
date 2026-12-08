# Backlog #719 item 2: the SEC's own period for each revenue-part filing

Issue: https://github.com/sonderbot-ar/warren/issues/719 (item 2, from the review of PR #718) · Branch `backlog-719-sec-period` · Version v0.10.112 when merged.

Status: Done (dec.08.2026). Merged as v0.10.112 (PR #782); gatekeeper GO; CI green.

## Problem

Revenue parts (`domains/fundamentals/revenue_parts.py`) order the filings of one day in one case: an amendment filed the same day as the one original it amends comes after it (`_tiered`, rule in `filing_order.later_same_day`, Exchange Act Rule 12b-15). The rule needs each filing's *own period*, so that a 10-K/A of last year filed beside this year's 10-K is never read as amending it. Today that period is inferred: the latest `period_end` among the filing's stored revenue rows (`_tiered`, `revenue_parts.py` around line 518). That is a guess from the facts a filing happens to carry. A 10-K/A that restates only an older comparative year, or that carries revenue rows for a later stub period, would get the wrong own period, and the pair would stay unordered (or, in the worst case, an unrelated pair would be ordered).

The SEC states the period itself. Each filing's row in the Financial Statement and Notes data sets (`sub.txt`) carries `period` (the balance-sheet date; the SEC documents month-end rounding only for `num.ddate`, but all 286 cached `sub` rows fall on a month end, a measurement, which Step 2's check keeps watching), `fy` and `fp`. Warren's FSN cache already keeps them (`fsn_client.SUB_COLUMNS`), but `load_file` drops them: only `form` and `filed` reach `revenue_part_facts`.

Measured on the stored data (snapshot of dec.01.2026): 285 revenue-part filings, every one found in the cached file it was loaded from, and for all 285 the SEC's `period` equals the latest `period_end` among its rows. So nothing changes on the eight companies today; this replaces a guess with the filer's own statement and adds a check that would show the day the two disagree.

`prevrpt` is never used: the SEC sets it as of the data set's later cut-off, so it is not point-in-time (#719).

## Plan

**Step 0. This doc.**

**Step 1. Store each filing's SEC period.**

- Migration `0026_revenue_part_filings.sql`: a table `revenue_part_filings`, one row per filing (`accession_no` primary key, `cik` zero-padded, `form`, `filed_at`, `period` ISO date, `fy` integer or NULL, `fp` text or NULL, `source_file` referencing `revenue_part_files`). `fy` and `fp` are stored as the SEC gives them (`fy` is known to be wrong at times, #316), for later checks; nothing reads them yet.
- `load_file` writes one row for every `sub` in the file, also a filing with no revenue rows (KO's Part III-only 10-Q/A of 2024-05-30, so 286 rows today). Owner: the file whose facts are stored for that accession when it has any (the facts' rule, `revenue_parts.py` around line 134); otherwise the first file loaded (`INSERT OR IGNORE`). Loading a file twice adds nothing. `period` is stored as an ISO date (`_iso`); empty `fy` or `fp` become NULL. A `sub` with an unreadable `period` (not eight digits) is not stored; the filing then falls back to the inferred period (Step 2).
- `backfill_filings(conn, cache_dir=fsn_client.FSN_DIR)`: fills the table for every file already in `revenue_part_files` from its cached copy (`fsn_client.read_cached`), no download; a file with no cached copy is returned in a list and printed, not an error. Command `python -m domains.fundamentals revenue-parts filings [--backfill] [--json]`.
- Tests (`tests/fundamentals/test_revenue_part_filings.py`): the migration on a database at 25; `load_file` stores the sub's period, fy and fp; idempotent; an accession owned by another file is not stored twice; a blank period is skipped; the backfill reads the cache and lists a missing cached file; the migration lists in older migration tests end at 26.
- Exit: on real data, after `--backfill`, 286 filings are stored and all 285 with revenue rows have a period.

**Step 2. Order by the SEC's period, and check it against the facts.**

- `_rows` reads, in a second query with the same `cik IN … AND filed_at <= as_of` cut (so nothing after `as_of`), the stored periods of its filings; `Row` is unchanged. `_tiered` takes an optional `periods: dict[accession → date]`. On a filing date where every filing has a stored period, those are the own periods; on a date where any filing lacks one, every filing that day uses the latest `period_end` as today, so one day never compares the two kinds. The facts layer keeps its own period (companyfacts `fy`/`fp`), unchanged. `_tiered`'s docstring says the new rule.
- `period_checks(conn)`: an audit, never an analysis input (no `as_of`): every stored filing whose SEC period differs from the latest `period_end` among its revenue rows, every filing with rows but no stored period, and every stored period that is not a month end (analyst). Printed by `revenue-parts filings` (counts, then one line each).
- Tests: a same-day 10-K and 10-K/A whose rows' latest `period_end` differ but whose SEC period is the same are ordered (tier 1 on the amendment), where the old rule left them unordered; the reverse case (same latest `period_end`, different SEC periods) stays unordered; no stored period falls back to the old rule; the checks list a mismatch and a missing period.
- Exit: on real data, `revenue-parts filings` reports 0 mismatches, 0 missing and 0 off month end; every company's `revenue-parts show` output for its latest year and quarter is byte-identical to `main`'s.

**What real data can and cannot show.** No day in the store holds two revenue-part filings of one company (P&G's 10-K/A of 2020-08-10 follows its 10-K of 2020-08-06; KO's 10-Q/A has no facts), so the new ordering never runs on the eight companies. Byte-identical output proves no regression only; the ordering itself is shown by the synthetic tests (analyst). Transition reports (10-KT, 10-QT) are not loaded at all (`fsn_client.FORMS`), a known gap, not a risk of this change.

## Alternatives considered

- **Keep inferring the period** (today): works on the eight companies, but rests on which rows a filing happens to carry.
- **Add `period`, `fy`, `fp` as columns of `revenue_part_facts`**: repeats the filing's fields on every fact (12,786 rows for 285 filings) and needs a rebuild of the table; a filing table is the normal form and leaves room for the acceptance time (#714 item 3) later.
- **Download the FSN zips again**: not needed; the cache already holds the three fields.
- **Use `fy`/`fp` as the own period** (as the facts layer does with the companyfacts `fy`/`fp`): the SEC's `fy` is sometimes off by a year (#316), while `period` is a date the filer states on the cover; the date is the safer key.

## Files to change

- `shared_kernel/migrations/0026_revenue_part_filings.sql` (new).
- `domains/fundamentals/revenue_parts.py`: `load_file`, `_rows`, `_tiered`, `backfill_filings`, `period_checks`.
- `domains/fundamentals/__main__.py`: `revenue-parts filings`.
- Tests: new `tests/fundamentals/test_revenue_part_filings.py`; the migration lists that end at the latest migration: `tests/shared_kernel/test_migration_00{17..25}.py`, `tests/news/test_store.py`, `tests/llm/test_calls.py`, `tests/evaluation/test_llm_variants.py`, `tests/orchestration/test_state_telemetry.py`.
- On merge: `docs/versions.md`, `docs/team-sync.md`, the issue.

## Product impact

None on the brief's questions. No call, field, note code or English text is added, renamed or removed in what the app reads (`revenue_parts.read` and `reported_period`); the new table and command are internal. On the eight companies no output changes (Step 2's exit). On a future company whose same-day amendment carries rows for a different latest period than its original, the amendment would now be read as the newer filing, as Rule 12b-15 says, instead of the pair staying unordered.

## Design review (dec.08.2026)

- **Analyst: GO, no blockers.** Checked 285 of 285 periods equal on real data, 44 of 44 files cached, `prevrpt` excluded as look-ahead (SEC FSN documentation, SUB table). Ideas taken: the month-end rounding is a measurement, not an SEC rule, and the check flags an off-month-end period; real data never runs the new path (said above and in the desk entry); filings with no facts are stored (286 rows). Ideas left: an `fp`-against-form check (later, with #316).
- **Explainer: two blockers, both taken.** Ownership of a filing with no facts (now defined in Step 1); a day mixing a stored and an inferred period (now one kind per day, Step 2). Gaps also answered in Step 1–2: types, `cache_dir`, how periods reach `_tiered`, the facts layer unchanged, the docstring.
- Professor not run: no method changes beyond replacing a guessed date with the filer's stated one.

## PR review (dec.08.2026)

- **Gatekeeper: GO**, no blockers. Full suite 3,827 passed, ruff clean; migration 0026 re-applied on a copy of the real database at 25 (table added, nothing else touched), backfill 286, checks 0/0/0, `foreign_key_check` clean. Ideas taken: a test name that claimed an `as_of` cut it could not show is renamed (the periods query's cut is redundant, since only accessions already in the rows are looked up); the files list above corrected. Left: an `fp`-against-form check, with #316.

## Where the work stopped

- dec.08.2026: Steps 1 and 2 built. On the dec.01 snapshot: `revenue-parts filings --backfill` stored 286 filings (44 cached files, none missing); 0 differ, 0 missing, 0 not a month end. `revenue-parts show --as-of 2026-12-01 --years 8 --json` byte-identical to `main` for all eight companies. Full suite 3,827 passed. Next: PR, gatekeeper.
