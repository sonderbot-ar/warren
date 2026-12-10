# Backlog #807: the track record and the error range without options, frozen

Issue: https://github.com/sonderbot-ar/warren/issues/807 (from the PR #806 gatekeeper) · Branch `backlog-807-golden-output` · Version v0.10.122 when merged.

Status: In progress (dec.10.2026).

## Problem

`track_record` and `run_ranges` keep gaining fields behind an option (`scaled=True` since v0.10.117 and v0.10.121, backlog #785). Each such PR has had to show, by hand against `main`, that a call without the option gives exactly what it gave before: the gatekeeper of #806 checked five new keys one by one (`fallback`, `n_fallback`, `n_fallback_by_origin`, `without_fallback`, `others_n_fallback`, all `null` without the option). Nothing in CI holds that line, and #785 still has part 2c to come.

## Plan

**Step 0. This doc.**

**Step 1. Frozen text and JSON of both calls, without options.**

- New `tests/evaluation/test_golden_plain.py`, on the hand-made test database (Test Corp, `tests/conftest.py`): OTH's 25 misses per horizon 1–3 and TST's own 13 at horizon 1, all known by 2020-06-01 (the helpers the #785 tests use); three scored TST origins in 2021 (one quarter inside its range, one below, one above at horizon 2, one with a benchmark Warren beats); and a run dated 2021-06-15 with forecast outputs for five quarters and one later year (`Y3`, left out as on real runs).
- `track_record(conn, "TST", 2021-07-01, 200)` and `run_ranges(conn, "TST_2021-06-15_1", 200)`, both with their defaults (the basis check on), are compared with `tests/evaluation/golden/{track_record,run_ranges}_plain.{json,txt}`: the text byte for byte, the JSON byte for byte after `json.dumps(indent=1)`.
- A later change may add a key to the JSON only if it is `null` without its option and is named in `NEW_NULL_KEYS` (with the PR that added it); the test removes those keys before the byte comparison, so the frozen files stay as they are. Any other change fails. Regenerating the files (`WARREN_WRITE_GOLDEN=1`) is for a change meant to alter the plain output, and the PR must say so.
- Two guards: a test that the frozen files hold real content (numeric bands, a quarter past horizon 4, rows held inside, below and above, a benchmark row, coverage cells with rows), so the freeze cannot pass on an empty fixture; and a test of the new-key rule (a named null key passes, an unnamed one or a non-null one fails, at any depth).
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

- Analyst and professor not run: tests only; no number, method or output changes.

## Product impact

None. Tests only: no code, output, field, code or text is added, renamed or removed; no brief question is served, changed or broken; no stored number changes. For the front-end team, the plain call's output is now pinned, so an opt-in addition cannot change what the app already reads.

## Data

None needed. The tests build their own rows.
