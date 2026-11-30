# Backlog #662: the parity-forms test reads the schema in any case and says what to edit

Issue: https://github.com/sonderbot-ar/warren/issues/662 (from the PR #661 gatekeeper) · Branch `backlog-662-parity-parser` · Version v0.10.70 when merged.

Status: Done (nov.30.2026). Merged as v0.10.70, merge commit `9c763f5` (PR #665), after CI green and a gatekeeper GO (a lower-case `'10-KT'` in a migration fails with this PR and passed with the old test).

## Problem

Since v0.10.69, `tests/fundamentals/test_quarterly_annual_reads.py` reads every `CHECK (form IN (...))` list in the migrations so that a newly admitted form cannot escape the test that keeps the Python and SQL copies of the quarterly-annual rule equal. Two gaps, both in the test, none in the engine (line numbers as on `main` at v0.10.69):

1. The regex (line 74) is case-sensitive and wants the column written `form`, bare. A migration written `check (FORM in (...))`, or with the column quoted (`"form"`), would be missed. The docstring does not say what the parser cannot see (a CHECK on two columns, a trigger, a form admitted by a table rebuilt without the CHECK), so a reader may think it covers more than it does.
2. When a migration admits a new form, the pin on today's schema list (line 83) fails first with a bare set diff. The reminder to add the form to `FORMS` lives in the docstring and the next assert, so the person admitting the form sees it only after fixing the pin.

No run reads differently today.

## Plan

**Step 0. This doc.**

**Step 1. Tests only** (`tests/fundamentals/test_quarterly_annual_reads.py`):

- The parser becomes `forms_in_checks(text)`, run on each migration by `schema_forms()`. Its regex ignores case and accepts the column bare or quoted with `"`, `` ` `` or `[...]`. Its docstring states its scope: a CHECK whose condition opens with `form IN (...)` (the list is read even if `OR ...` follows); a CHECK whose form list is not first, a trigger, or a table rebuilt without the CHECK are not seen, and the pin is the backstop that fails when the lists it finds change. Forms come back as written, so a lower-case `'10-q'` in a migration is a new form the pin refuses (SQLite compares the CHECK case-sensitively, so it would be one).
- `test_the_schema_parser_reads_any_case_and_quoting`: the parser, on synthetic SQL, reads a lower-case list, an upper-case one, a quoted column, a bracketed column, a list spread over lines; and ignores a CHECK on another column (`form_type IN (...)`) and a `NOT IN` list.
- The pin and the cover assert in `test_the_parity_forms_cover_every_form_warren_can_store` each carry a message naming the edits: when the migrations' lists change, update the pinned schema list and add any new form to `FORMS` (so the parity test compares the rules on it); when the ingest's `FORMS` or `QUARTERLY_FORMS` admits a new form, add it to `FORMS`.
- Checked by hand, not committed (edit a migration's list, run `pytest -k cover`, revert): adding `'10-KT'` in lower-case SQL to a migration's list now fails the pin with the message; before this change, a lower-case `check (form in (...))` was skipped silently.
- Exit: the new test passes; every existing test passes; ruff clean.

## Alternatives considered

- **Parse the migrations with a SQL parser (sqlglot).** A new dependency for one test; the regex with a stated scope and a pin is enough, and the pin already catches what the regex misses on today's lists.
- **Read the CHECK from a migrated database** (`sqlite_master`). Still text to parse, and it would miss a form an earlier migration admitted and a later one narrowed, which the migration text keeps. Rejected again for the reason in `backlog-659-parity-forms.md`.
- **Probe a migrated database by inserting each candidate form.** Needs a list of candidates, which is the thing being checked. Rejected.

## Files to change

- `tests/fundamentals/test_quarterly_annual_reads.py`
- `docs/designs/backlog-662-parity-parser.md` (this doc), and on merge `docs/versions.md`, `docs/team-sync.md`.

No engine code, no migration, no reading-rules version.

## Product impact

None. No brief question in `docs/product/brief.md` is served, changed or broken; no output, code, param or text is added, renamed or removed.

## Review notes

Explainer (nov.30.2026): clear restatement; 10 notes. Accepted and fixed: line numbers are now stated as on `main` before this change; the message's three sources are named in the plan; the docstring and the plan now say a lower-case form is returned as written (a new form the pin refuses) and that a list followed by `OR ...` is still read, while a form list that is not first in the CHECK is not; the hand check says how to repeat it. Not changed: the doc reads as future work because it was written before the test (normal for a design doc); notes 7 to 10 asked for files and history the explainer could not open, and the hand check above confirms note 7 (a lower-case `'10-KT'` in `0022_filing_labels.sql` failed the pin with the new message). A design that changes no engine code got the explainer only; the gatekeeper reviews the PR.

Gatekeeper (PR #665, nov.30.2026): GO; a lower-case `'10-KT'` in a migration fails with this PR and passes with `main`'s test. Notes 1 and 2 (one message misled when a list narrows, and asked for a pin update when only the ingest changed) fixed in the PR with a message per assert. Note 3 (`"form"IN` with no space) not changed: no SQL in the repo writes it, and the pin is the backstop.
