# Backlog #659: the quarterly-annual parity test covers every form Warren can store

Issue: https://github.com/sonderbot-ar/warren/issues/659 (from the PR #658 gatekeeper) · Branch `backlog-659-parity-forms` · Version v0.10.69 when merged.

Status: Done (nov.30.2026). Merged as v0.10.69, merge commit `1ac71d2` (PR #661), after CI green and a gatekeeper GO (mutation checks on `ingest.FORMS`, the schema CHECK and `QUARTERLY_FORMS` each failed the expected test). Its non-blocking notes (a case-insensitive schema parser, a clearer failure message) are filed as backlog #662.

## Problem

Since v0.10.68 the quarterly-annual rule (a fact from a 10-Q or 10-Q/A that Warren labels `FY` from its own dates, and that is a duration with a start date, not a balance, is not read; an unlabelled row is kept) lives in two places: `facts.is_quarterly_annual` (Python, used by the facts layer) and `facts.not_quarterly_annual_sql` (the same rule as SQL, used by the three reads that go to `financial_facts` directly). `tests/fundamentals/test_quarterly_annual_reads.py` checks that the two keep the same rows, but only on the four forms the schema admits today (`10-K`, `10-Q`, `10-K/A`, `10-Q/A`; `shared_kernel/migrations/0002_fundamentals.sql:41`, and `0022_filing_labels.sql:10`). If a later change admits another form, such as a transition report (`10-KT`, `10-QT`; backlog #316), or widens `QUARTERLY_FORMS`, nothing makes the parity test look at it, and nothing makes anyone decide whether the new form's year belongs in the rule.

No run reads differently today: the schema refuses any other form at insert, and the ingest (`ingest.FORMS`) skips them.

## Plan

**Step 0. This doc.**

**Step 1. Tests only** (`tests/fundamentals/test_quarterly_annual_reads.py`):

- `FORMS` adds `10-KT`, `10-QT`, `10-KT/A` and `10-QT/A`. The test table already has no CHECK, so the Python and SQL rules are compared on them too. Both keep every transition-form row today (neither is in `QUARTERLY_FORMS`), so the count of rows left out stays 2.
- `test_the_parity_forms_cover_every_form_warren_can_store`: reads every `CHECK (form IN (...))` list in every migration, adds `ingest.FORMS` and `QUARTERLY_FORMS`, and fails if any of them is not in `FORMS`. It also pins today's schema list, so a parser that stops finding the lists fails instead of passing on an empty set.
- `test_every_quarterly_form_warren_can_store_is_in_the_rule`: the forms whose name starts with `10-Q` that Warren can store (by schema or ingest) must equal `QUARTERLY_FORMS`. Admitting a `10-QT` fails it, which forces the choice below. A form left out of the rule on purpose means changing this test, with its reason.
- Admitting a form by migration also means updating the pinned schema list in the first new test, so the parser can never pass on an empty set.
- Checked by hand, not committed: adding `10-QT` to `ingest.FORMS` fails the second new test; adding `20-F` fails the first.
- Exit: the new tests pass; every existing test passes; ruff clean.

**Decision on `10-QT` (the issue's question).** Decided: not added to `QUARTERLY_FORMS` now. A 10-QT reports a transition period shorter than six months (Exchange Act Rule 13a-10); a figure it gives for the period's total is not a fiscal year either, so when transition reports are admitted the likely answer is to leave it out too. But Warren cannot store a 10-QT today, so adding it changes nothing and would change the reading-rules fingerprint for no row. The second test hands the choice to whoever admits transition reports (#316), at the moment it matters.

## Alternatives considered

- **Add `10-QT` to `QUARTERLY_FORMS` now.** Rejected for the reason above: a code change with no row behind it, a new reading-rules version, and the choice made before the transition-report labels it depends on (#316) exist.
- **Read the forms from a migrated database** (try inserting each form) instead of parsing the migration text. More moving parts for the same answer; the parser is pinned by the equality check, so it cannot silently find nothing.

## Files to change

- `tests/fundamentals/test_quarterly_annual_reads.py`
- `docs/designs/backlog-659-parity-forms.md` (this doc), and on merge `docs/versions.md`, `docs/team-sync.md`.

No engine code, no migration, no reading-rules version: the fingerprint is code only and no code changes.

## Product impact

None. No brief question in `docs/product/brief.md` is served, changed or broken; no output, code, param or text is added, renamed or removed. The test only keeps the rule that hides a quarterly filing's full-year figure the same in its two copies, which every answer built on reported figures (brief Q1, Q2, Q5) relies on.

## Review notes

Explainer (nov.30.2026): clear restatement; 15 notes. Accepted and fixed: the rule's three parts are now spelled out (Problem); "10-Q type" is now "name starts with 10-Q", as the test matches; the test's docstring no longer offers an exclusion list it doesn't have; the mutation check is stated per form and as a one-off; the pinned schema list is named as a second edit; the 10-QT choice is stated as decided. Not changed: the doc's Step 1 reads as future work because the doc was written before the tests (normal for a design doc); the three direct reads, reading-rules fingerprint and Rule 13a-10 are explained in `backlog-655-quarterly-annual-reads.md` and `reading_rules.md`, which this item does not touch. A design that changes no engine code got the explainer only; the gatekeeper reviews the PR.
