# Backlog #732: member spellings, the small follow-ups (items 1, 2, 5)

Issue: https://github.com/sonderbot-ar/warren/issues/732 (from the review of PR #731, `docs/designs/backlog-727-member-spellings.md`) · Branch `backlog-732-spelling-followups` · Version v0.10.94 when merged.

Status: Done (dec.05.2026). Merged as v0.10.94 (PR #734, merge `bb0600c`); gatekeeper GO (3,401 passed, 10 skipped; a mutation check with the date filter removed fails both new tests); CI green. Follow-up #735.

## Problem

The gatekeeper on PR #731 left five notes on v0.10.93's spelling rule. None changes an output on the eight companies. Three are small enough to settle now:

1. **Contradicting maps.** In `_with_spellings` (`domains/fundamentals/revenue_parts.py`), when the respellings say X → Y and the relabels say Y → X, the result is Y → X: the relabel wins and nothing loops. The docstring's "keeps its own" covers only real loops, so a reader could expect both names to keep their own.
2. **"Newest" in `series_member`** is the series' period order, not the filing date. The docstring says "the newest period", which is right but easy to misread.
3. (Not now) The side-by-side guard is axis-wide. Conservative and documented; revisit only if a filer ever gives two spellings side by side.
4. (Not now) A filer-label guard needs the SEC's FSN TAG file, which Warren does not load.
5. **`revenue-parts halves` has no `--as-of`.** It reads every stored filing. Fine for a diagnostic, but every query that may feed an analysis should be point-in-time (CLAUDE.md, standing rules).

## Plan

**Step 0. This doc.**

**Step 1. Items 1, 2 and 5** (`domains/fundamentals/revenue_parts.py`, `domains/fundamentals/__main__.py`, `tests/fundamentals/test_revenue_parts.py`).

- Item 1: keep the behaviour (the relabel wins). A relabel is a filing that gives one period under a new name; that is stronger evidence than which spelling happened to be filed last. Say so in the docstring. The case is already pinned by `test_relabels_and_respellings_resolve_to_one_newest_name` (relabels `{"ab": "AB"}`, the first argument, against respellings `{"AB": "ab"}` give `{"ab": "AB"}`). No note says a respelling was overruled: `rename_conflict` stays about relabels, and the member's `member_renamed` note already names both spellings, so no new test.
- Item 2: the `_series_names` docstring says "newest" means the series' period order (by period end, as `revenue_parts_series` builds it), not the filing date. `_spellings`, which folds names across filings, still means the newest filing day; the two answer different questions (which filing settles a spelling, and which name a chart shows).
- Item 5: `unpaired_flat_halves(conn, as_of=None, now=...)` reads only filings on or before `as_of` (default the last day ended in New York, the same default as `revenue-parts show`), for both the names it lists and the pairs that excuse a half. The command gets `--as-of YYYY-MM-DD`.
- Scope unchanged otherwise: one-axis members on a segment axis only, and a half is excused when any filing on or before `as_of` gives both halves of its segment on one tag and period (v0.10.93's rule).
- Tests: a filing after the default day is not read; a half whose partner is filed after `as_of` is listed as `no_partner`; a half-like spelling filed after `as_of` is not listed; the default reads everything up to the last ended day; the command passes `--as-of` through.
- Exit: full suite and ruff green; the existing halves test unchanged.

## Alternatives considered

- **Item 1, both names keep their own** when the maps contradict. Safer in one sense (no fold), but it would drop a relabel the filings state outright, and a relabel alone already works that way (`_renames`). Rejected.
- **Item 2, order by filing date.** Would let a recast filed later rename an earlier period's member in the chart, which is what `members_change` must show. Rejected; documented instead.
- **Item 5, leave it.** It does not feed a report today, but a diagnostic that reads the future is a trap the next reader steps in. Cheap to fix.

## Files to change

- `domains/fundamentals/revenue_parts.py`: docstrings of `_with_spellings` and `_series_names`; `unpaired_flat_halves` takes `as_of`.
- `domains/fundamentals/__main__.py`: `revenue-parts halves --as-of`.
- `tests/fundamentals/test_revenue_parts.py`: two tests.
- On merge: `docs/versions.md`, `docs/team-sync.md`. The build plan has no row for backlog items, so its status table does not move. Items 3 and 4 stay open on #732.

## Product impact

None. No output of `revenue_parts` or `revenue_parts_series` changes; `revenue-parts halves` is for the engine team only and has no app call. No brief question is served, changed or broken.

## Design review (dec.05.2026)

- **Explainer**, two blockers, both taken: the series is ordered by period end, not "fiscal year and period" (`_series_names` docstring corrected); the default `as_of` was not tested against a later filing (a filing dated after the default day is now in the test and is not read). Ideas taken: which map is the relabels, the overruled respelling has no note, the two meanings of "newest", the pairing scope, the build plan. Not taken: a friendly message for a malformed `--as-of` (`revenue-parts show` behaves the same; one fix for both belongs elsewhere).
- Analyst and professor not run: two docstrings and a date filter on an engine-only diagnostic, no number or method changes (the skill's "twice per item at most" spent on the explainer and the gatekeeper).

## Data

No data needed: items 1 and 2 are docstrings, and item 5 is checked on test rows. On today's store, without `--as-of`, the command reads every filing up to the last ended day, which is every stored filing, so its output is unchanged.
