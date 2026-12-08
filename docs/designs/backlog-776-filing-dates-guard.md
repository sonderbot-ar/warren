# Backlog #776: filing dates after #765 item 1, a real equality check and a guard on callers

Issue: https://github.com/sonderbot-ar/warren/issues/776 (from the PR #774 gatekeeper, non-blocking ideas) · Branch `backlog-776-filing-dates-guard` · Version v0.10.110 when merged.

Status: Done (dec.08.2026). Merged as v0.10.110 (PR #778, merge `f276d36`); gatekeeper GO; CI green.

## Problem

Since v0.10.109 (#765 item 1), `facts.filing_dates` returns a `FilingDates`: the accession → filing date dict it always was, plus `later`, the accessions filed after another filing of their own day (a same-day 10-K/A after its 10-K). Five functions read that order from their `filed_at` argument: `facts.side_of_recast`, `facts.meaning_state`, `facts.state_for_change`, `facts.dating_changes` and `math_engine.period_accessions`.

1. **A test that cannot fail.** `tests/fundamentals/test_same_day_tiers.py`, `test_filing_dates_carry_the_same_day_order`, ends (on `main`) with `assert dict(every) == {k: v for k, v in every.items()}`, which compares the mapping with itself. It was meant to show the dates are the same as before #765.
2. **A plain dict silently drops the order.** A caller that builds its own dict (or copies the `FilingDates` with `dict(...)`, `{**...}` or a comprehension) has no `later`, so a filing and its same-day amendment are compared by date alone, with no error (`docs/designs/backlog-765-same-day-tiers.md`, *Alternatives*). Today every caller outside the tests gets the mapping from `filing_dates`; nothing keeps it that way.

## Plan

**Step 0. This doc.**

**Step 1. The equality check reads the database.**

- The last check of `test_filing_dates_carry_the_same_day_order` compares `dict(filing_dates(conn, cik))` with the accession → first filing date read straight from `financial_facts` (the query `filing_dates` used before #765, rows with no date left out as it does), and the `as_of` version with the same rows cut at the date. Both test filings must be in it.
- Exit: the check fails if `filing_dates` drops, adds or re-dates an accession; it passes on `main`'s code.

**Step 2. A scan that every caller hands on a `filing_dates` mapping.**

New `tests/fundamentals/test_filing_dates_callers.py`, an `ast` walk over every first-party file (`main.py`, `domains/`, `shared_kernel/`, `webapp/`; not the tests, which pass plain dicts on purpose to test the "no order" case), in the style of `tests/shared_kernel/test_import_layers.py`:

- For every call to one of the five functions, find the `filed_at` argument (by keyword, or by position: from the real signature via `inspect` for the five, so a signature change fails the test loudly, and from its definition for a carrier).
- Follow it back inside the calling function. It passes when it is a call to `filing_dates` or `_dates_of` (the facts layer's builder from query rows; not `FilingDates(...)`, which takes any dict); an attribute `x.filed_at` when at least one assignment to an attribute `.filed_at` exists in first-party code and every one is such a call (today one, `reported._Filings`; any other, a tuple, an annotated or an augmented one, is a problem of its own, used or not); or a local name every assignment of which passes (looking in the enclosing function for a closure or lambda). Anything else is flagged with file and line: a dict literal, `dict(...)`, `{**...}`, `None`, an unpacked or loop-bound name, a starred argument, a left-out argument (it defaults to `None`, no dates at all).
- When the argument is a parameter of the calling function, that function becomes a *carrier* and its own callers are checked the same way, until no new carrier turns up. Today the carriers are `reported._ratios`, `_growth`, `_meaning_note`, `math_engine._meaning_notes` and `facts.meaning_of`. A bare-name call in a file that defines a function of that name is that file's own function (`math_engine._meaning_note` is not `reported._meaning_note`); attribute calls (`obj.f(...)`) match a carrier of that name in any file, which can only flag more.
- The repository test asserts no problem and that the scan really reached the five carriers above, so it cannot pass by finding nothing.
- Tests of the scan on small sources: a `filing_dates` mapping through a carrier passes; a dict literal, `dict(x)`, `FilingDates({})`, a left-out argument, a starred argument, `filed_at=None`, an unbound name, a `self.filed_at = {}`, a tuple assignment to `.filed_at`, and an `x.filed_at` with no assignment anywhere are each flagged once; a carrier's own caller with a plain dict is flagged; a method carrier skips `self`, and a lambda reads the outer function's name.
- What it does not see, said plainly: calls through an aliased import, a function passed as a value or `getattr`; a `*args, **kwargs` wrapper that forwards the mapping (it is never a carrier); and whether a mapping is complete (`_dates_of` builds one from the query's own rows, and an accession missing from it falls back to tier 0, `facts.fact_moment`). A helper that returns `filing_dates(...)` would be flagged though it is right; none exists, and the fix would be to call `filing_dates` directly or add the helper to the makers. These are rare enough in this code base that the scan is still worth having; the tests of the scan pin what it does see.
- Checked by hand on mutated copies of the real sources (not committed): `self.filed_at = dict(filing_dates(...))` in `reported._Filings` is flagged at that line; `{**filing_dates(...)}` in `run_baseline` flags `period_accessions` and `_meaning_notes`; `_meaning_notes(result, changes, {})` is flagged.
- Exit: the scan passes on the branch and flags each mutation above.

## Alternatives considered

- **A runtime check in the five functions** (raise when `filed_at` is a plain dict). It would catch every caller, including dynamic ones, but it changes the functions' contract: a plain dict means "no order" by design (#765 *Alternatives*), and many tests pass one on purpose. Rejected; the scan leaves the code unchanged.
- **A runtime spy test** (patch the five functions and run `reported_period` and `run_baseline` on a test database). It only sees the paths its fixture reaches; the meaning-change and recast notes need special data. The static scan sees every direct call, whatever data reaches it.
- **Drop plain-dict support** and require `FilingDates` in the type hints. Type hints are not checked in CI (no mypy), so it would not stop anything on its own.

## Files to change

- `tests/fundamentals/test_same_day_tiers.py` (one check).
- New: `tests/fundamentals/test_filing_dates_callers.py`.
- On merge: `docs/versions.md`, `docs/team-sync.md`. The build plan has no row for backlog items.

## Design review (dec.08.2026)

- **Explainer**: thirteen points, taken or answered. (1) "on `main`" added to Problem 1. (2) The test now checks all five carriers, `math_engine._meaning_notes` included. (3, 4) Every assignment to `.filed_at` is checked (tuples, annotated, augmented), and a bad one is a problem even when nothing reads it; found and fixed on the way: `harness.py:368`'s `at_filing[actual.filed_at] = ...` is a subscript, not an attribute assignment. (5) `FilingDates(...)` is no longer a maker, since it takes any dict. (6, 7, 8, 9) What the scan does not see is now listed in Step 2. (10) The file set is `tests/shared_kernel/test_calendar._source_files`, as stated. (11) Positions come from `inspect` for the five, from the AST for carriers; stated. (12) The Step 1 query leaves out rows with no date, as `filing_dates` does. (13) Not a gap: read by the author.
- Analyst and professor not run: tests only; no number, method or output changes.

## PR review (dec.08.2026)

- **Gatekeeper: GO.** 722 fundamentals tests and the full suite (3811 passed, 10 skipped) green, ruff clean; in a scratch copy the scan caught six mutations of real callers (`dict(...)` and `{**...}` copies, `{}`, a left-out argument, `None`, `.rows` in place of `.filed_at`), and the new equality check caught three mutations of `filing_dates` that `main`'s check let through. Ideas: (1) the scan's docstring still named `FilingDates` as a maker: fixed on the branch. (2) The Step 1 check repeats `filing_dates`'s query, so a change to both would not show; not taken: the same test also checks the two filings' known date (`every[LOW] == every[HIGH] == D`), and the query is the pre-#765 one on purpose. (3) `reported._Filings` reads `filing_dates` without `as_of`: answered in #765's design (*Step 1*, point-in-time): only accessions of the query's own facts, all public by its date, are looked up.

## Product impact

None. Tests only: no code, output, field, code or text is added, renamed or removed; no brief question is served, changed or broken; no stored number changes.

## Data

None needed. The tests build their own rows and read source files.
