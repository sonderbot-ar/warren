# Backlog #802: a miss too small to rescale

Status: in progress (dec.10.2026). Branch `backlog-802-subnormal-miss`. From the PR #801 gatekeeper.

## Problem

`financial_math.rescale_error(e, a, b)` moves a past miss `e` from its own company's typical miss `a` to another company's `b` as `e · (b / a)` (backlog #125, v0.10.113). The property test `test_rescaling_keeps_the_sign_and_scales_the_size` (`tests/analysis/test_financial_math_properties.py`, line 391) says a moved miss keeps its sign. It fails at random, 1 or 2 runs in 52: Hypothesis draws a subnormal miss such as `5e-324` (the smallest float above zero), and with `b < a` the product is below the smallest float, so it rounds to `0.0`. A miss that was above the forecast comes back as no miss at all. Checked by hand on `main` (d7158f1): `rescale_error(5e-324, 1.0, 0.5)` returns `0.0` and `rescale_error(-5e-324, 1.0, 0.4)` returns `-0.0`.

No real miss is anywhere near that size. Misses are log ratios `ln(actual / forecast)` of revenue and differences of two EBIT margins; a nonzero one is at least about one unit in the last place of its inputs, around 1e-17, while underflow needs a product below about 2.2e-308 (and the scales, floored at 0.01 and 0.005 per `scaled_ranges.FLOOR`, keep the ratio `b / a` within a few hundred either way). So this is a flaky test, not a wrong number, but the test is an invariant test (CLAUDE.md), so the fix has to say what the rule is.

## Options

1. **Narrow the test** to normal floats (`allow_subnormal=False`), the issue's recommendation. It is true that no stored miss is subnormal, but it narrows an invariant test's domain to get green, which the standing rules forbid ("never weaken a test"), and it leaves the function free to turn a miss into no miss without saying so.
2. **A rule in the code: refuse a miss that would come back as zero.** `rescale_error` raises `FinancialMathError` when the miss is not zero and the rescaled miss is zero (underflow), naming the miss and the scales. The test keeps its full domain and states the rule: either the result keeps the sign and size, or the call refuses and the exact result `|e| · b / a` is below the smallest normal float.
3. **Keep the sign by returning the smallest float of that sign** (`±5e-324`) on underflow. It keeps the sign, but it makes a number no formula produced, and the size check (`|moved| ≈ |e| · b / a`) would then hold only by the test's absolute tolerance.

**Chosen: option 2.** A refusal never changes a number Warren has stored or shown (no real miss can reach it, above), it is what `financial_math` already does with an input it cannot honour (a scale that is not positive), and the property test becomes stronger, not weaker: it now covers every float in its range and pins the refusal to exactly the case where it is due. A miss of exactly zero still rescales to zero.

For a NumPy array of misses (the function's `Number` type allows one), the same check runs on every element: any nonzero miss that comes back zero refuses the whole call, as the scale check does.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor. Exit: review recorded below.

**Step 1. The rule and its tests.** `domains/analysis/financial_math.py` (`rescale_error`); `tests/analysis/test_financial_math_properties.py`: the sign-and-size property over the same `miss` strategy, with the refusal branch checked against the exact product (`fractions.Fraction`), `@example`s for `5e-324` up and down and for a zero miss; a test that a refused call names the miss; an array test (one subnormal sample refuses, all-normal samples pass). Exit: the property passes 200 runs in a row with `--hypothesis-seed` varied (`-p no:randomly` not needed: the repo pins no seed), `pytest -q`, `ruff check .` and `ruff format --check .` green.

**Step 2. No stored number changes.** On the newest data snapshot: `python -m domains.analysis reproduce --all` and the scaled-ranges build (`python -m domains.evaluation ranges scaled-test`) run without a refusal, with the same summary as v0.10.113. Exit: results written below.

## Alternatives considered

Options 1 and 3 above. Also: **compute in `Fraction` or `Decimal`** to avoid underflow; the result is returned as a float anyway, so it underflows on the way out.

## Files to change

- `domains/analysis/financial_math.py` (`rescale_error`)
- `tests/analysis/test_financial_math_properties.py`
- this doc, then `docs/versions.md`, `docs/team-sync.md` and the issue on merge

## Product impact

None. No stored row, field, code, text or number the app reads changes; the new refusal cannot fire on a real miss.

## Design review

(pending)

## Results

(pending)
