# Backlog #811: the relative-width property test and float cancellation

Status: merged (dec.10.2026) as v0.10.124, PR #814, merge `10f6b59`. Branch `backlog-811-relative-width-test`. Found while building #785 part 2c.

## Problem

`tests/analysis/test_financial_math_properties.py::test_relative_width_is_width_over_centre` draws `low`, `extra` and `centre`, calls `financial_math.relative_width(low, low + extra, centre)` and expects `extra / centre` within `pytest.approx`'s default (relative 1e-6, absolute 1e-12). On Hypothesis's draw `low=32768.0, extra=1e-9, centre=1.0` it fails: `32768.0 + 1e-9` is rounded to the nearest float, which sits only `9.968e-10` above `low`, so the function correctly returns `9.968e-10`, 0.3% off what the test expects. The code is right; the test's expectation is not the width of the range it passes in. CI passed so far only because Hypothesis had not drawn such a pair there. It is an invariant test (`CLAUDE.md`), so the fix must keep or tighten what it checks.

`relative_width` is `(high − low) / centre` (`domains/analysis/financial_math.py`, line 563), used for the very-wide range note (#785). It does not change.

## Options

1. **Compare with the exact width of the range actually passed in.** Keep the same draws and `high = low + extra`, and compute the expectation as `(Fraction(high) − Fraction(low)) / Fraction(centre)`, exactly in rationals. The function does two correctly rounded operations (a subtraction and a division), so a normal result is within (1 + u)² − 1 = 2u + u² of the exact one, below 4u (u = 2⁻⁵³, the test's `_U`); the test allows 4u. Below the smallest normal float a subtraction is exact (Hauser 1996) and a division's error is absolute, at most λu = 2⁻¹⁰⁷⁵, half the smallest subnormal (Higham 2002, §2.4, eq. 2.8), so the bound adds 2⁻¹⁰⁷⁴ (twice that, on purpose). Also: the result is never negative, and zero when `high == low`.
2. **Draw `low` and `high` and expect `(high − low) / centre` in floats** (the issue's second idea). This repeats the function's own formula, so it could not catch a wrong rounding or a changed formula that the float expression shares.
3. **Narrow the draws** (keep `extra` large next to `low`). Narrows an invariant test to get green; ruled out by the standing rules.

**Chosen: option 1.** It is strictly stronger than the old test: the old tolerance was relative 1e-6 plus absolute 1e-12; the new one is relative 4u (about 4.4e-16) plus 2⁻¹⁰⁷⁴ (about 4.9e-324). A mutation that multiplies the result by (1 + 1e-14) now fails; the old test let it pass. The draws are unchanged.

Not changed: `relative_width` itself. Unlike `rescale_error` (#802), a subnormal relative width is harmless here: the function's only use compares a band's width with a threshold of the order of 1 (the very-wide note), and its only caller (`domains/evaluation/run_ranges.py`, `very_wide`) passes a revenue band in dollars over the revenue forecast and compares the result with 0.5 (`VERY_WIDE`); a subnormal result would need a band about 1e-300 of revenue, and would still read correctly as not very wide, so no refusal rule is needed. If it ever is, it is a separate change.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor. Exit: review recorded below.

**Step 1. The test.** `tests/analysis/test_financial_math_properties.py`: the exact expectation and bound above, with pinned `@example`s CI runs every time: `(32768.0, 1e-9, 1.0)` (the flake), `(0.0, 5e-324, 1e6)` (a width that underflows to zero), `(1.0, 0.0, 1.0)` (no width), `(-0.1, 0.4, 3.0)` (a subtraction that rounds), `(-1e6, 1e6, 1e-3)` (the widest width over the smallest centre). Exit: the test passes 60 runs with a random `--hypothesis-seed` each; the mutation above fails it; `pytest -q`, `ruff check .`, `ruff format --check .` green.

No data step: no code under `domains/` changes, so no stored number can change.

## Alternatives considered

Options 2 and 3 above. Also: an `@example` alone with a looser `pytest.approx` (e.g. relative 1e-2): it weakens the check for every other input.

## Files to change

- `tests/analysis/test_financial_math_properties.py`
- this doc, then `docs/versions.md`, `docs/team-sync.md` and the issue on merge

## Product impact

None. Tests only; no call, field, code, text or number the app reads changes.

## Design review

dec.10.2026. *Analyst*: GO. Confirmed the only caller (`run_ranges.py:369`, called at `:463` with revenue in dollars, compared with `VERY_WIDE = 0.5` at `:242`), so no real input is near underflow; the new test is strictly stronger (same draws; 4u and 2⁻¹⁰⁷⁴ against 1e-6 and 1e-12; two new checks); the mutation fails it. Ideas taken: an example whose subtraction rounds; the caller named correctly above. *Professor*: SOUND. Hauser 1996 (ACM TOPLAS 18(2)) and Higham 2002 eq. 2.8 are the right sources; the tight bound is (2u + u²)E + 2⁻¹⁰⁷⁵, the test allows about twice that. Suggestions taken: say 2u + u², not 2u, and say the absolute term is twice λu on purpose. *Explainer*: ten guesses, answered above or by the plan (the formula is one subtraction and one division; `_U` is 2⁻⁵³; examples are pinned inputs, not draws; the mutation is a temporary hand edit; Step 1 starts after this review).

## Results

dec.10.2026. The test passed 60 of 60 runs, each with a random `--hypothesis-seed` (100 cases per run, so about 6,000 draws), plus the five pinned inputs every run. Patching `relative_width` to return its result times (1 + 1e-14) fails it; the old test let that pass. Full suite: 3,980 passed, 10 skipped; `ruff check .` and `ruff format --check .` clean. No code under `domains/` changes, so no stored number can change.

## PR review

Gatekeeper GO on PR #814 (3,980 passed, 10 skipped; ruff clean; the test on five more seeds; nothing under `domains/` changed; the bound checked against Higham's model). CI green. No blockers.
