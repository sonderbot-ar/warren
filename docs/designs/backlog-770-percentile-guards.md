# Backlog #770: percentiles after #492, a check on the newest numpy and a type guard

Issue: https://github.com/sonderbot-ar/warren/issues/770 (from the PR #769 gatekeeper, non-blocking ideas) · Branch `backlog-770-percentile-guards` · Version v0.10.108 when merged.

Status: Done (dec.07.2026). Merged as v0.10.108 (PR #772, merge `581a58b`); gatekeeper GO (523 evaluation tests passed; ruff clean); CI green (`tests` and `numpy-newest`, numpy 2.5.5).

## Problem

Since v0.10.107 (#492), `domains/evaluation/ranges.py` reads the baseline's p10/p50/p90 and medians from the drawn counts instead of sorting 10,000 samples, and gives numpy's digits to the bit:

1. **The blend mirrors a private numpy function.** `draw_percentiles` repeats numpy's linear blend (`_lerp`, numpy 2.4.6 as pinned in `requirements.txt:19`). If a later numpy changes that blend, the pinned CI job cannot see it; the first sign would be a failing test on the day someone upgrades the pin, or, worse, a silent drift if the tests were not rerun. Checked today by hand: the 44 tests of `tests/evaluation/test_range_percentiles.py` pass on numpy 2.5.5, the newest release, in a Python 3.13 virtual environment with `requirements.txt` installed and numpy then upgraded (numpy 2.5 needs Python 3.12 or newer; Warren runs on 3.11, `requirements.txt:13`).
2. **Both fast paths view the samples as `int64`.** `draw_percentiles` (`ranges.py:359`) and `sample_median` (`ranges.py:392`) compare bits through `x.view(np.int64)`, which only lines up with 8-byte samples. Every caller passes float64 today, but on a float32, int32 or other narrower array of odd length both functions raise `ValueError` ("When changing to a larger dtype…"), where numpy returns a number; on an even length `draw_percentiles` falls to numpy only because the shapes happen to differ, and a two-dimensional `sample_median` input reaches `math.isfinite` on a row and raises `TypeError`. Today's callers: the baseline's `constant_samples` (`np.full` of a Python float, float64) and the simulation's sample arrays (float64).

## Plan

**Step 0. This doc.**

**Step 1. A type guard on both fast paths.**

- `draw_percentiles` and `sample_median` take the fast path only for a one-dimensional float64 array (`x.dtype == np.float64 and x.ndim == 1`); anything else goes to `np.percentile` / `np.median` itself, with the same result numpy gives. Input that is not a numpy array (a list, which `x.view` cannot take today) also goes to numpy.
- The docstring of `draw_percentiles` also stops claiming the tests cover every stored subject: the tests use random draws and one baseline; #492's real check (its design doc, Step 2) compared every stored track-record row.
- Tests (`tests/evaluation/test_range_percentiles.py`): samples of three values repeated as the baseline draws them (`idx = arange(n) % 3`, `pool_size` 3), in float32, float16, int64, int32 and uint8, of odd and even length, and a two-dimensional float64 array and a plain list: both functions return numpy's answer to the bit, as a Python float, and no longer raise (they do on `main`). A test with numpy's `percentile` and `median` patched to fail shows float64 input still takes the fast path.
- Exit: the new tests fail on `main` (the odd-length median raises) and pass on the branch; every existing test passes unchanged; no stored number changes (every caller passes float64, so the fast path is taken exactly as before).

**Step 2. A weekly check against the newest numpy.**

- New workflow `.github/workflows/numpy-newest.yml`, job `numpy-newest`: Python 3.13 (numpy 2.5 and later need 3.12 or newer), `pip install -r requirements.txt`, then `pip install --upgrade numpy`, print the version, and run `tests/evaluation/test_range_percentiles.py` only. It runs every Monday at 12:00 UTC (schedule), on demand (`workflow_dispatch`), and on a pull request that touches `domains/evaluation/ranges.py`, that test file or the workflow itself.
- It is a separate workflow, not a step in `tests`: the required `tests` check keeps testing the pinned numpy that Warren runs on, and a new numpy release can never block an unrelated merge. A failing Monday run shows on the Actions page and in GitHub's failed-run email; the next engine run that sees it files a backlog issue (read numpy's release notes, fix `ranges.py`, then upgrade the pin). A failure to install or import (say a newer numpy that pandas 3.0.6 cannot load) also fails the job; it is noise for the blend but still news for the next upgrade. A pull request that changes the percentile code sees the drift before it merges.
- The `requirements.txt` note on upgrading numpy names the workflow.
- Exit: the workflow runs green on this PR (it touches the test file and the workflow) against numpy 2.5.5 or newer, and the `tests` job is unchanged.

## Alternatives considered

- **Add newest numpy as a matrix entry of `tests`.** The required check would then fail on a numpy release Warren does not use, blocking every merge until someone acts; the drift would be noticed, but at the cost of an unrelated PR.
- **Drop the mirror and call numpy's private `_lerp`.** Private API can move or vanish without notice; the mirror plus a weekly check is safer than importing it.
- **Cast non-float64 input to float64 and keep the fast path.** It changes numpy's answer for float32 (numpy computes in the input's precision), so "same digits or nothing" would break.

## Files to change

- `domains/evaluation/ranges.py` (two guards and their docstrings).
- `tests/evaluation/test_range_percentiles.py`.
- New: `.github/workflows/numpy-newest.yml`.
- `requirements.txt` (the comment only).
- On merge: `docs/versions.md`, `docs/team-sync.md`. The build plan has no row for backlog items.

## Design review (dec.07.2026)

- **Explainer**: twelve points, taken or answered. (1) Python version: numpy 2.5 needs 3.12 or newer, so the job runs on 3.13; the hand check named. (2) `draw_percentiles` raises too on an odd-length narrower type; Problem 2 corrected. (3) The docstring's "every stored subject" claim corrected in Step 1. (4) The test setup is named. (5) Two-dimensional input raised `TypeError` in `sample_median`; now numpy. (6) Lists go to numpy, tested. (7) Callers named. (8) 2.4.6 named. (9) Method named. (10) What a failure means, and who acts, named. (11) Time named. (12) Option 1 explained.
- Analyst and professor not run: no number, method or output changes; the change only sends inputs no caller passes to numpy's own functions.

## PR review (dec.07.2026)

- **Gatekeeper: GO.** Every real caller still passes a one-dimensional float64 array (`ranges.py:327–329`; `constant_samples`; `montecarlo.sample_lines` broadcasts a float array), so the fast path is taken as before; the guard runs before any int64 view; the workflow parses and cannot be confused with `tests`. Ideas taken on the branch: a read-only token (`permissions: contents: read`) and an import step before the tests, so a package clash reads apart from a change in numpy's blend. Idea not taken: calling a red `numpy-newest` on a PR "not a merge blocker"; CLAUDE.md says never merge with a failing check, and a PR that changes the percentile code should see the drift.

## Product impact

None. No brief question is served, changed or broken; no output, field, code or text is added, renamed or removed; no stored number changes. Front-end option 1 of #492 (build the track record once when the app starts, so the first answer does not wait about 1.8 s) stays the front-end team's to take.

## Data

None needed. The tests draw their own samples.
