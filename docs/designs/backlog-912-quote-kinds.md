# Backlog #912: the missing-row guard reads both quote kinds and SQL comments

Status: merged (dec.17.2026) as v0.10.156, PR #914, merge `adaec64`. Branch `backlog-912-quote-kinds`. From the gatekeeper's review of PR #911 (backlog #909, `docs/designs/backlog-909-guard-gaps.md`, Gatekeeper).

## Problem

`tests/shared_kernel/test_fetchone_guard.py` lets an f-string placeholder into an always-one-row aggregate only when it sits alone inside an open SQL quote (`_quoted`, v0.10.155). It decides "open" by counting one quote character in the constant text before the placeholder: an odd count means open. That count does not know about the other quote kind or SQL comments, so three placeholders that sit outside any quote pass:

1. `... WHERE a = '"' AND b = "x"{g}"y"`: the `"` inside the string `'"'` makes the count of `"` odd, so `{g}` reads as open.
2. `... -- it's` then a newline and `WHERE b = 'x'{g}'y'`: the apostrophe in the line comment makes the count of `'` odd.
3. `... /* ' */ WHERE b = 'x'{g}'y'`: the same with a block comment.

In each, `g = " AND 0 GROUP BY b HAVING b = "` (checked on SQLite by the analyst) turns a `COUNT(*)` into a query that returns no row on an empty table, the fault #907 guards against. None of these shapes is in Warren's code today (the only f-string aggregate is `shared_kernel/snapshot.py` `_row_counts`, `f'SELECT COUNT(*) FROM "{n}"'`); this item makes the guard stricter and changes no code outside the test.

## Plan

**Step 0. This doc and its review.** Explainer and analyst, as for #907 and #909 (test hygiene: no method for the professor to judge). Exit: review recorded below.

**Step 1. Read the text before a placeholder with a small SQL lexer (`tests/shared_kernel/test_fetchone_guard.py`).**

A new function `_sql_state(text)` walks the text left to right and returns where its end sits: `code`, inside a `'...'` string, inside a `"..."` identifier, in a `-- ...` line comment, or in a `/* ... */` block comment. The rules are SQLite's:

- In `code`: `'` opens a string, `"` opens an identifier, `[` and a backtick open SQLite's other two identifier quotes, `--` opens a line comment, `/*` opens a block comment.
- Inside any quote, nothing but its own closing character means anything (another quote kind, `--`, `/*`). For `'`, `"` and the backtick, the closing character doubled (both inside the text) is an escape and keeps the quote open; `[...]` has no escape, so the first `]` closes it.
- In a line comment: a newline ends it. In a block comment: the first `*/` ends it; block comments do not nest, and `/*/` opens one without closing it. An unclosed block comment runs to the end of the input, which here means the placeholder is inside the comment.
- A quote at the very end of the text has no next character to pair with, so it is read on its own. This keeps `'x'{g}'y'` flagged: the `'` after `x` closes the string.

`_quoted` keeps its two edge rules (the constant just before ends with `'` or `"`, the constant just after starts with the same quote) and replaces the count with: the text before the placeholder, with each earlier placeholder written as one plain letter `x`, ends inside a string (for `'`) or inside an identifier (for `"`). The scan is left to right, and a doubled quote is an escape only when both characters are in the text, so `'it''{d}'` reads as inside one string and `'x'{g}'y'` as outside.

The placeholder itself must be plain: a conversion (`{g!r}`, `{g!s}`, `{g!a}`) or a format spec (`{g:>5}`) flags the read. `repr` adds quotes of its own, so `'{g!r}'` puts the value outside any quote (the analyst's finding; this was open before #912 too). Writing earlier placeholders as a letter keeps `'{a}' AND b = '{d}'` reading right, since a quoted placeholder is a token in its own quotes. An earlier unquoted placeholder flags the read on its own, so how it is written does not matter.

Tests, added to `test_guard_flags` (11, each passed the v0.10.155 guard): the three shapes above; a placeholder inside a line comment (`-- '{g}'` then a newline); inside an unclosed block comment (`/* '{g}'`); a `'` inside a `"..."`, `[...]` or backtick identifier before `'x'{g}'y'`; `'{g!r}'`, `'{g!s}'` and `'{g:>5}'`. Added to `test_guard_passes` (7): a `'"'` string, a line comment with an apostrophe, or `--` inside a string or inside `[a--b]` before a properly quoted `'{d}'`; a block comment holding both quotes before `"{n}"`; `'it''{d}'`; two quoted placeholders in a row. A new `test_sql_state` pins 23 cases of the lexer: each state, doubled quotes at the end, `[a]]`, nested and unclosed block comments, `/*/`, `*/` inside a string.

Exit: the new cases pass, every #909 case keeps its result, the scan over the real code (`test_no_new_keyed_fetchone_reads`) is clean, the full suite and `ruff` pass.

## Alternatives considered

- **Strip comments and string literals with a regular expression, then count.** One line, but a regex that handles both quote kinds, both escapes and both comment forms in one pass is a lexer written badly; the state machine is about 25 lines and each rule is one branch to test.
- **Use a SQL parser (`sqlglot`, `sqlparse`).** A new test dependency for one rule, and neither tells you the lexer state at an arbitrary cut point in a half-built f-string. Not worth it.
- **Flag every placeholder after any comment or any quote of the other kind.** Simpler, but it would flag correct reads a future screen might write (`WHERE a = 'x' AND n = "{n}"`), pushing people to rewrite safe code.

## Files to change

`tests/shared_kernel/test_fetchone_guard.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.

## Product impact

None. Tests only: no call, field, code, text or number the app reads changes. The guard already covers `webapp/`; a screen whose f-string aggregate is quoted correctly still passes.

## Review

dec.17.2026, Step 0.

- **Analyst: GO with changes.** Built the lexer as written and ran each shape on SQLite (sqlite.org itself was unreachable from the session): an unclosed `/*` runs to the end, block comments do not nest, `'it''{d}'` passes and `'x'{g}'y'` is flagged; with the rule patched in, all 129 first-party files stay clean (the one f-string aggregate, `shared_kernel/snapshot.py:178`, ends inside a `"` identifier). Taken: blocker 1, `[...]` and backticks as code left a bypass (`FROM [it's] WHERE b = 'x'{g}'y'` passed and returned no row), so both are lexer states now; blocker 2, `'{g!r}'` passed (before this change too), so a conversion or format spec flags the read; a payload that really runs in the Problem; `/* /* */` and quotes inside `[...]` and backticks pinned in `test_sql_state`.
- **Explainer:** 12 points. Fixed: the review section (1); the lexer's states and expected results, now in `test_sql_state` (2); left-to-right scan and when a doubled quote is an escape (3); a quote inside `[...]` (5); `/*/` (6); which test is "the scan" (11). Answered: a trailing `-`, `/` or `*` before a placeholder (4) is flagged by the edge rule, which needs a quote there; an earlier unquoted placeholder (7) is flagged by its own `_quoted` call in `_sql_parts`; the edge rules still read the last character of the constant before (8); the prefix rule reads only the text before the first placeholder, so no substitution is needed there (9); each case's reason (10) is in the Plan above; `webapp/` is in `_source_files` (`tests/shared_kernel/test_calendar.py`) (12).

## Gatekeeper

dec.17.2026: **GO** (ruff clean, 393 tests in `tests/shared_kernel/` pass; the code matches Step 1 point for point). Tried to find a bypass: a brute-force comparison against a separate per-character lexer over every shape `C0 {a} C1 {g} C2` with constants up to 4 characters from `' " x - / * newline [ ] backtick` found none; `'{g=}'` and `'{g:{w}}'` are flagged; SQLite treats `/*/ 'x' */` as one comment and `[a]]` as a syntax error, as the lexer assumes. Named limit, not a blocker: the guard reads the query's shape, not its values, so a value holding its own quote still escapes a quoted placeholder (true before #912 too); now said in `_quoted`'s docstring.

## Results

dec.17.2026, Step 1.

- `tests/shared_kernel/test_fetchone_guard.py`: 39 flagged shapes (28 before), 24 allowed (17 before), 23 lexer cases; all 11 new flagged shapes passed the v0.10.155 guard. The scan over every first-party file is still clean.
- Full suite: 4428 passed, 10 skipped; `ruff check` and `ruff format --check` clean.
- No code outside the test changes, and no real data is needed: no number, stored row or command output changes.
