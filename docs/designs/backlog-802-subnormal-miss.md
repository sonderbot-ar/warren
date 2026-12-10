# Backlog #802: a miss too small to rescale

Status: merged (dec.10.2026) as v0.10.120, PR #804, merge `d0d164d`. Branch `backlog-802-subnormal-miss`. From the PR #801 gatekeeper.

## Problem

`financial_math.rescale_error(e, a, b)` moves a past miss `e` from its own company's typical miss `a` to another company's `b` as `e · (b / a)` (backlog #125, v0.10.113). The property test `test_rescaling_keeps_the_sign_and_scales_the_size` (`tests/analysis/test_financial_math_properties.py`, line 391) says a moved miss keeps its sign. It fails at random, 1 or 2 runs in 52: Hypothesis draws a subnormal miss such as `5e-324` (the smallest float above zero), and with `b < a` the product is below the smallest float, so it rounds to `0.0`. A miss that was above the forecast comes back as no miss at all. Checked by hand on `main` (d7158f1): `rescale_error(5e-324, 1.0, 0.5)` returns `0.0` and `rescale_error(-5e-324, 1.0, 0.4)` returns `-0.0`.

No real miss is anywhere near that size. Misses are log ratios `ln(actual / forecast)` of revenue and differences of two EBIT margins; a nonzero one is at least about one unit in the last place of its inputs, around 1e-17, while underflow needs a product below about 2.2e-308 (and the scales, floored at 0.01 and 0.005 per `scaled_ranges.FLOOR`, keep the ratio `b / a` within a few hundred either way). So this is a flaky test, not a wrong number, but the test is an invariant test (CLAUDE.md), so the fix has to say what the rule is.

## Options

1. **Narrow the test** to normal floats (`allow_subnormal=False`), the issue's recommendation. It is true that no stored miss is subnormal, but it narrows an invariant test's domain to get green, which the standing rules forbid ("never weaken a test"), and it leaves the function free to turn a miss into no miss without saying so.
2. **A rule in the code: refuse a miss too small to rescale.** `rescale_error` raises `FinancialMathError` (reason `invalid_input`, as for a scale that is not positive) when the miss is not zero and either the miss or the rescaled miss is below the smallest normal float, about 2.2e-308, naming the miss and the scales. Below that line a float keeps only a few bits: at zero the sign is lost, and above zero the size is (`3e-323 · 0.7` gives `2e-323`, 4.8% off the exact product; analyst). A subnormal miss going in is refused too, so a miss moved between equal scales is never returned to the bit and refused when moved by a hair. The tests keep their full domain and state the rule: every input either refuses, where the rule says so, or keeps its sign and its size within 4u of the exact product (`fractions.Fraction`; two correctly rounded operations give at most 2u).
3. **Keep the sign by returning the smallest float of that sign** (`±5e-324`) on underflow. It keeps the sign, but it makes a number no formula produced, and the size check (`|moved| ≈ |e| · b / a`) would then hold only by the test's absolute tolerance.

**Chosen: option 2.** A refusal never changes a number Warren has stored or shown (no real miss can reach it, above), it is what `financial_math` already does with an input it cannot honour (a scale that is not positive), and the property test becomes stronger, not weaker: it now covers every float in its range and pins the refusal to exactly the case where it is due. A miss of exactly zero still rescales to zero.

For a NumPy array of misses (the function's `Number` type allows one), the check is `_any((error != 0) & tiny)`, element by element: any such sample refuses the whole call, as the scale check does. NaN and infinity are never refused by it (neither compares below the line), and a miss of 0.0 or -0.0 rescales to itself.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor. Exit: review recorded below.

**Step 1. The rule and its tests.** `domains/analysis/financial_math.py` (`rescale_error`, its docstring citing Goldberg 1991 on signalling underflow); `tests/analysis/test_financial_math_properties.py`: all three rescaling properties (equal scales, there and back, sign and size) over the same `miss` strategy, each input checked against the rule with the exact product (a 4u band around the line is left to rounding); pinned `@example`s, so CI runs them every time: `(5e-324, 1.0, 0.5)` and `(-5e-324, 1.0, 0.4)` (the flake), `(3e-323, 1.0, 0.7)` (a nonzero result far off), `(3e-308, 10.0, 1e-4)` (a normal miss that would come back below the line), zero and minus zero; a test that a refused call names the miss; an array test. The reading rules' fingerprint changes, so `domains/analysis/reading_rules.md` gains a row under version 19. Exit: the rescaling tests pass 60 runs with a random `--hypothesis-seed` each, `pytest -q`, `ruff check .` and `ruff format --check .` green.

**Step 2. No stored number changes.** On the newest data snapshot in the project's shared folder (`warren-20261208T103214Z`): `python -m domains.analysis reproduce --all`; the scaled-ranges report (`python -m domains.evaluation ranges scaled-test`, the only real caller) with the new code and with `main`'s, byte for byte; the smallest nonzero stored miss. Exit: results written below.

## Alternatives considered

Options 1 and 3 above. Also: **refuse only a result of exactly zero** (this doc's first draft): it leaves nonzero subnormal results whose size is off by percent (analyst and professor, blocker). **A new reason code** for the refusal (analyst idea): `REASONS` are the causes a run stores when a formula has no value; this one, like the scale check beside it, guards an argument that no real run can pass, so it stays `invalid_input`. And: **compute in `Fraction` or `Decimal`** to avoid underflow; the result is returned as a float anyway, so it underflows on the way out.

## Files to change

- `domains/analysis/financial_math.py` (`rescale_error`)
- `tests/analysis/test_financial_math_properties.py`
- this doc, then `docs/versions.md`, `docs/team-sync.md` and the issue on merge

## Product impact

None. No stored row, field, code, text or number the app reads changes; the new refusal cannot fire on a real miss.

## Design review

dec.10.2026, on the first draft. *Analyst*: NO-GO, two blockers, both taken: refusing only an exact zero leaves nonzero subnormal results far off (`3e-323 · 0.7`), so the rule now refuses anything below the smallest normal float; the there-and-back test would start raising, so all three properties now take the rule. Ideas taken: the array form of the check; the pinned examples; Step 2 records the smallest miss. Not taken: a reason code (above). The analyst confirmed from the code that no real miss can reach the line (misses finite, `ranges._finite_miss`; scales floored, `scaled_ranges.FLOOR`). *Professor*: NOT SOUND on the test plan only, the same blocker (gradual underflow gives an absolute error, Higham 2002 eq. 2.8), taken; the rule itself defensible (Goldberg 1991; Higham 2002 §2.1), and narrowing the strategy would be a weakening. Ideas taken: cite Goldberg in the docstring; pin the examples; a tighter refusal bound (the tests now use the exact product within 4u). Note: `pytest.approx(x, rel=1e-12)` also allows an absolute 1e-12, so the old size check never failed near zero; the new one has no absolute term. *Explainer*: ten gaps, all answered above (the trigger, the subnormal branch, the reason code, the array check, the snapshot, the examples).

## Results

dec.10.2026, on snapshot `warren-20261208T103214Z` (schema 26). The rescaling tests passed with 60 random seeds (Hypothesis default of 100 cases per test per seed, so about 6,000 cases per test in all) and the full suite: 3,945 passed, 10 skipped. **No number changes:** 2,764 of 2,764 runs reproduce to the cent; the scaled-ranges report on build `ranges_2026-11-25_1` is identical byte for byte with `main`'s code and with this branch's (268 lines, 11 s each); the smallest nonzero stored miss is 2.7e-5 (revenue, of 2,748) and 5.5e-5 (EBIT), about 300 orders of magnitude above the line. No stored miss is exactly zero.

## PR review

Gatekeeper GO on PR #804 (3,945 passed, 10 skipped; ruff clean; the rescaling tests on twelve more seeds; reading-rules fingerprint `16a237d4b3b4` matches the new row). Taken: a comment at the only caller (`scaled_ranges.rescaled`) saying the refusal is unreachable there; the Results line now states the Hypothesis setting. No blockers.
