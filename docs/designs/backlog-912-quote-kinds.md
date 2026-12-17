# Backlog #912: the missing-row guard reads both quote kinds and SQL comments

Status: in progress (dec.17.2026). Branch `backlog-912-quote-kinds`. From the gatekeeper's review of PR #911 (backlog #909, `docs/designs/backlog-909-guard-gaps.md`, Gatekeeper).

## Problem

`tests/shared_kernel/test_fetchone_guard.py` lets an f-string placeholder into an always-one-row aggregate only when it sits alone inside an open SQL quote (`_quoted`, v0.10.155). It decides "open" by counting one quote character in the constant text before the placeholder: an odd count means open. That count does not know about the other quote kind or SQL comments, so three placeholders that sit outside any quote pass:

1. `... WHERE a = '"' AND b = "x"{g}"y"`: the `"` inside the string `'"'` makes the count of `"` odd, so `{g}` reads as open.
2. `... -- it's` then a newline and `WHERE b = 'x'{g}'y'`: the apostrophe in the line comment makes the count of `'` odd.
3. `... /* ' */ WHERE b = 'x'{g}'y'`: the same with a block comment.

In each, `g = " AND 0 GROUP BY 1 "` turns a `COUNT(*)` into a query that returns no row on an empty table, the fault #907 guards against. None of these shapes is in Warren's code today (the only f-string aggregate is `shared_kernel/snapshot.py` `_row_counts`, `f'SELECT COUNT(*) FROM "{n}"'`); this item makes the guard stricter and changes no code outside the test.

## Plan

**Step 0. This doc and its review.** Explainer and analyst, as for #907 and #909 (test hygiene: no method for the professor to judge). Exit: review recorded below.

**Step 1. Read the text before a placeholder with a small SQL lexer (`tests/shared_kernel/test_fetchone_guard.py`).**

A new function `_sql_state(text)` walks the text left to right and returns where its end sits: `code`, inside a `'...'` string, inside a `"..."` identifier, in a `-- ...` line comment, or in a `/* ... */` block comment. The rules are SQLite's:

- In `code`: `'` opens a string, `"` opens an identifier, `--` opens a line comment, `/*` opens a block comment. (SQLite's other identifier quotes, `[...]` and backticks, are treated as code: a placeholder next to them is not next to `'` or `"`, so it is flagged either way.)
- In a string: `''` (both characters inside the text) is an escaped quote and keeps the string open; a lone `'` closes it; `"`, `--` and `/*` mean nothing. The same for an identifier with `""`.
- In a line comment: a newline ends it. In a block comment: `*/` ends it (SQLite also ends one at the end of the input, which here means the placeholder is inside the comment).
- A quote at the very end of the text has no next character to pair with, so it is read on its own. This keeps `'x'{g}'y'` flagged: the `'` after `x` closes the string.

`_quoted` keeps its two edge rules (the constant just before ends with `'` or `"`, the constant just after starts with the same quote) and replaces the count with: the text before the placeholder, with each earlier placeholder written as one plain letter `x`, ends inside a string (for `'`) or inside an identifier (for `"`). Writing earlier placeholders as a letter keeps `'{a}' AND b = '{d}'` reading right, since a quoted placeholder is a token in its own quotes. An earlier unquoted placeholder flags the read on its own, so how it is written does not matter.

Tests, added to `test_guard_flags`: the three shapes above; a placeholder inside a line comment (`-- '{g}'` then a newline); a block comment left open before a placeholder (`/* '{g}'`); and a `'` inside an identifier (`"it's" = 'x'{g}'y'`). Added to `test_guard_passes`: a `'"'` string before a properly quoted `'{d}'`; a line comment with an apostrophe before a properly quoted `'{d}'`; a block comment with quotes before `"{n}"`; a `--` inside a string (`'a--b'`) before `'{d}'`; an escaped `''` immediately before the placeholder (`'it''{d}'`, inside one string). A unit test of `_sql_state` on each state and edge (empty text, `''` at the end, `--` at the end, `/*` never closed, `*/` inside a string).

Exit: the new cases pass, every #909 case keeps its result, the scan over the real code is clean, the full suite and `ruff` pass.

## Alternatives considered

- **Strip comments and string literals with a regular expression, then count.** One line, but a regex that handles both quote kinds, both escapes and both comment forms in one pass is a lexer written badly; the state machine is about 25 lines and each rule is one branch to test.
- **Use a SQL parser (`sqlglot`, `sqlparse`).** A new test dependency for one rule, and neither tells you the lexer state at an arbitrary cut point in a half-built f-string. Not worth it.
- **Flag every placeholder after any comment or any quote of the other kind.** Simpler, but it would flag correct reads a future screen might write (`WHERE a = 'x' AND n = "{n}"`), pushing people to rewrite safe code.

## Files to change

`tests/shared_kernel/test_fetchone_guard.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.

## Product impact

None. Tests only: no call, field, code, text or number the app reads changes. The guard already covers `webapp/`; a screen whose f-string aggregate is quoted correctly still passes.
