# Backlog #909: close three gaps in the missing-row guard

Status: merged (dec.17.2026) as v0.10.155, PR #911, merge `9074f28`. Branch `backlog-909-guard-gaps`. From the gatekeeper's review of PR #908 (backlog #907, `docs/designs/backlog-907-missing-row.md`, Gatekeeper).

## Problem

v0.10.154 added `tests/shared_kernel/test_fetchone_guard.py`, an `ast` scan of every first-party file (`main.py`, `domains/`, `shared_kernel/`, `webapp/`) that fails on a subscript of `<x>.execute(...).fetchone()` unless the query always returns exactly one row. The gatekeeper named three shapes it misses. Today's code has none of them (a grep for `fetchone().__getitem__` and `fetchall()[` in those folders finds nothing, and the one f-string aggregate is `shared_kernel/snapshot.py` `_row_counts`: `f'SELECT COUNT(*) FROM "{n}"'`), so this item only makes the guard stricter; no code outside the test changes.

1. **A placeholder can carry a forbidden word.** The aggregate rule looks for `GROUP BY`, `LIMIT` and the rest in an f-string's constant parts only, so `f"SELECT COUNT(*) FROM t {g}"` passes although `g` could be `"GROUP BY k"`, and then an empty table gives no row.
2. **`.fetchone().__getitem__(0)`** is the same keyed read spelt as a call, and is not looked for.
3. **`.fetchall()[0]`** raises `IndexError: list index out of range` on an empty result, which names neither table nor key, the same fault as #907's `TypeError`. It is not looked for.

## Plan

**Step 0. This doc and its review.** Explainer and analyst, as for #907 (a test-hygiene item: no method for the professor to judge). Exit: review recorded below.

**Step 1. The guard reads the three shapes (`tests/shared_kernel/test_fetchone_guard.py`).**

1. *Placeholders in an always-one-row aggregate.* In an f-string, every placeholder must sit alone inside an open SQL quote: the constant part just before it ends with `"` or `'`, that quote is open (the constant text before the placeholder holds an odd count of it; SQL's escaped `''` counts two, so it keeps the parity), and the constant part just after it starts with the same quote (a quoted identifier such as `"{n}"`, or a quoted string literal such as `'{d}'`). Any other placeholder flags the read: one at the start, one inside the prefix (`COUNT({c})`), two side by side, and the debug form `"{n=}"` (Python stores its `n=` as constant text, so the quote is not next to the placeholder). A quoted placeholder cannot add a clause unless its value itself holds the quote; that is a runtime value, which a scan of source cannot see, and Warren's only such read takes table names from `sqlite_master`. The prefix rule (the text up to the first placeholder starts with `SELECT COUNT(`, ...) and the forbidden words in every constant part stay as they are. The PRAGMA rule stays: a PRAGMA f-string with any placeholder is flagged.
2. *`__getitem__`.* A call `<fetch>.__getitem__(...)` is read as a subscript of `<fetch>`.
3. *`fetchall()` and `fetchmany()`.* A subscript (or `__getitem__` call) of `<x>.execute(...).fetchall()` is allowed only on an always-one-row query and only at `[0]` or `[-1]`, the only places in a one-row list (`[1]` always raises). A slice of either is allowed, since a slice of a list never raises; a slice of `fetchone()` is still flagged (a slice of `None` raises `TypeError`). Any index into `fetchmany(...)` is flagged: `fetchmany(0)` is `[]` even on a `COUNT`, and nothing in Warren uses one.

Tests (inline source strings in `test_guard_flags` and `test_guard_passes`, as the guard's own tests already are): flagged: `f"SELECT COUNT(*) FROM t {g}"`, `f"SELECT COUNT(*) FROM {t}"`, `f'SELECT COUNT(*) FROM "{a}{b}"'`, `f"... WHERE a = 'x'{g}'y'"` (a placeholder between two closed literals), `f'... "{n=}"'`, `f"SELECT COUNT({c}) FROM t"`, `f"{q}"`, `.fetchone().__getitem__(0)`, a slice of `fetchone()`, `.fetchall()[0]` and `.fetchall().__getitem__(0)` on a keyed query, `.fetchall()[0]` on `GROUP BY`, `.fetchall()[1]` and `[i]` on a `COUNT(*)`, `.fetchmany(5)[0]`, a cursor in a variable; passed: `f'SELECT COUNT(*) FROM "{n}"'` (snapshot's shape), `f"... WHERE d = '{d}'"`, the same after an escaped `'it''s'`, `.fetchall()[0]` on a `COUNT(*)`, `.fetchall()[-1]` on a `MAX`, `.fetchall()[1:]`, `.fetchmany(5)[:2]`, `__getitem__(0)` and `fetchall()[0]` on `PRAGMA journal_mode`. The scan over every first-party file still finds nothing.

Exit: the new cases pass, the scan over the real code is clean, the full suite and `ruff` pass.

## Alternatives considered

- **Forbid every placeholder in an aggregate.** Simplest, but it would flag snapshot's `_row_counts`, which can't take the table name as a `?` parameter (SQLite binds values, not identifiers), and force a rewrite of a correct read.
- **Allow a placeholder only as the whole table name (`FROM "{n}"`).** Narrower than "any quoted token", but a quoted string literal in a `WHERE` can't change the row count either, and the rule "inside matching quotes" is one line to state and test.
- **Also flag `next(cursor)`, `list(cursor)[0]`, `cursor.fetchone()` kept in a variable then indexed.** `next` raises `StopIteration`, the others need flow analysis; none is in Warren's code or its recorded bugs. Left out, as #907 left out the two-line form.

## Files to change

`tests/shared_kernel/test_fetchone_guard.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.

## Product impact

None. Tests only: no call, field, code, text or number the app reads changes. The guard already covers `webapp/`, so a screen's future `fetchall()[0]` must check for an empty result too.

## Review

dec.17.2026, Step 0.

- **Analyst: GO with changes.** Re-ran the scan on today's code: 16 `fetchone()[...]` reads, all literal `COUNT`/`MAX`/PRAGMA except `shared_kernel/snapshot.py:178`, which the new rule passes; no `fetchall`, `fetchmany` or `__getitem__` index anywhere; implicit string joins and format specs don't change the f-string's parts. Taken: the blocker, "ends with a quote" is not "inside a quote" (`'x'{g}'y'` passed the first rule and returns no row on an empty table with `g = " AND 0 GROUP BY "`), so the quote before must be open (odd count); `fetchall()` only at `[0]` or `[-1]`; every `fetchmany` index flagged (`fetchmany(0)` is `[]`); tests for a placeholder at the start, inside the prefix, and the `{n=}` debug form (flagged).
- **Explainer:** 11 points. Fixed: what a quoted placeholder means at the edges, side by side and with mixed quotes; a placeholder at the start or in the prefix; that `__getitem__`, `fetchall` and `fetchmany` on a cursor in a variable are flagged like `fetchone`; which index each fetch allows; slices of every kind; the PRAGMA case for `fetchall`; which test functions hold the cases. Points 10 and 11 (unverified claims, the empty review) are answered by the analyst's scan and this section.

## Gatekeeper

dec.17.2026: **GO** (352 tests in `tests/shared_kernel/`, full suite 4387 passed, ruff clean; the scan over real code clean; the code matches Step 1 point for point). Admitted limit, filed as #912: the open-quote count reads one quote type and ignores the other kind and SQL comments, so a placeholder after `'"'`, `-- it's` or `/* ' */` can pass outside any quote; no such shape is in Warren's code, and the guard is stricter than v0.10.154 either way.

## Results

dec.17.2026.

- Tests: `tests/shared_kernel/test_fetchone_guard.py` now has 28 flagged shapes (12 before) and 17 allowed (8 before); the scan over every first-party file is still clean.
- No code outside the test changes, and no real data is needed: no number, stored row or command output changes.
