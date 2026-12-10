# Backlog #807: the track record and the error range without options, frozen

Issue: https://github.com/sonderbot-ar/warren/issues/807 (from the PR #806 gatekeeper) · Branch `backlog-807-golden-output` · Version v0.10.122 when merged.

Status: Done (dec.10.2026). Merged as v0.10.122 (PR #809, merge `49dbbad`); gatekeeper GO; CI green.

## Problem

`track_record` and `run_ranges` keep gaining fields behind an option (`scaled=True` since v0.10.117 and v0.10.121, backlog #785). Each such PR has had to show, by hand against `main`, that a call without the option gives exactly what it gave before: the gatekeeper of #806 checked five new keys one by one (`fallback`, `n_fallback`, `n_fallback_by_origin`, `without_fallback`, `others_n_fallback`, all `null` without the option). Nothing in CI holds that line, and #785 still has part 2c to come.

## Plan

**Step 0. This doc.**

**Step 1. Frozen text and JSON of both calls, without options.**

- New `tests/evaluation/test_golden_plain.py`, on the hand-made test database (Test Corp, `tests/conftest.py`): OTH's 25 misses per horizon 1–3 and TST's own 13 at horizon 1, all known by 2020-06-01 (the helpers the #785 tests use); three scored TST origins in 2021 (2021-01-04: FY2020Q4 below its range; 2021-02-01: FY2021Q1 inside; 2021-03-15: FY2021Q1 inside and FY2021Q2 above at horizon 2, where a year-earlier benchmark is stored and Warren's miss is the smaller); and a fourth origin, the run dated 2021-06-15, with no reported quarters and with forecast outputs for five quarters and one later year (`Y3`, left out as on real runs).
- `track_record(conn, "TST", 2021-07-01, 200)` and `run_ranges(conn, "TST_2021-06-15_1", 200)`, both with their defaults (`check_basis=True`, the change-of-basis count), are compared with `tests/evaluation/golden/{track_record,run_ranges}_plain.{json,txt}`: the text byte for byte, the JSON byte for byte after `json.dumps(indent=1, ensure_ascii=False)`; each file ends with one newline.
- A later change may add a key to the JSON only if it is `null` without its option and is named in `NEW_NULL_KEYS` (with the PR that added it); the name exempts the key at any depth, its value must be `null` there, and the test removes those keys before the byte comparison, so the frozen files stay as they are. Any other change fails. Regenerating the files (`WARREN_WRITE_GOLDEN=1`; the run then writes and compares the same files, so it cannot fail) is for a change meant to alter the plain output; the PR must say so and its gatekeeper checks the diff of the frozen files. They were generated on this branch, whose evaluation code is `main`'s.
- Two guards: a test that the frozen files hold real content (revenue and EBIT bands with numbers, a quarter past horizon 4, rows held inside, below and above, a benchmark row, coverage cells with rows), so the freeze cannot pass on an empty fixture; and a test of the new-key rule (a named null key passes, an unnamed one or a non-null one fails, at any depth).
- Checked by hand (not committed): changing the range text's last word ("millions" to "million") fails the text check; adding `streak: 0` to the track record's JSON fails with "new key not named". The files are the same under numpy 2.4.6 (the pin) and 2.5.3 (the newest-numpy workflow's).
- Exit: the four tests pass on `main`'s code; both mutations above fail.

## Alternatives considered

- **Real data (a stored snapshot run).** Closer to what students see, but CI starts with no data (`data/` is git-ignored), so it could not run there. Rejected.
- **Compare with `main` at test time** (check out the previous commit and call both). Needs git history and two imports of the same modules; slow and fragile under xdist. Rejected.
- **Freeze only the JSON.** The text is what the commands print and what the owner and the app's developers read; both are cheap to keep. Kept both.
- **Bigger amounts** (the fixture's forecasts are 100, so the text prints 0 at USD millions). The JSON holds every number at full precision; the text check guards labels, codes and layout. Changing the shared helpers to fix the rounding would touch every evaluation test. Not taken.

## Files to change

- New: `tests/evaluation/test_golden_plain.py`, `tests/evaluation/golden/` (four files).
- On merge: `docs/versions.md`, `docs/team-sync.md`. The build plan has no row for backlog items.

## Design review (dec.10.2026)

- **Explainer**: eleven points. Taken: the four origins and which quarter falls where (3), the basis check named (4), the trailing newline and `ensure_ascii` (5), what a regeneration run does and who checks it (6), a named key's depth and that its value must be `null` (7, the code already checked the value), EBIT bands in the guard (8), where the files were generated (10). Answered: the helpers (1, 2) are the #785 tests' own, read in `tests/evaluation/test_run_ranges.py` and `test_track_record.py`; the numpy point (9) is that the two versions give the same files, checked by hand; mutations are by hand as in earlier test-only items (#776).
- Analyst and professor not run (11): tests only, no number, method or output changes, as for earlier test-only items (#776, #757).

## PR review (dec.10.2026)

- **Gatekeeper: GO.** 640 evaluation tests, ruff clean; the golden tests pass twice, in parallel and with `-n 0`; nine mutations tried (a word, key order, a removed key, a shorter list, a changed value, an int turned float, an unnamed new key, a named non-null key: all fail; a named null key passes, as designed). Ideas: the doc repeated a phrase (fixed here); the text prints the fixture's amounts as 0 (said in *Alternatives*); a regeneration should also empty `NEW_NULL_KEYS` (one line added to the test's docstring here).

## Product impact

None. Tests only: no code, output, field, code or text is added, renamed or removed; no brief question is served, changed or broken; no stored number changes. For the front-end team, the plain call's output is now pinned, so an opt-in addition cannot change what the app already reads.

## Data

None needed. The tests build their own rows.
