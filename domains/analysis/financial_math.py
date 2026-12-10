"""Pure DCF formulas: no I/O, no database, no LLM (Decision 4).

Every function is plain arithmetic, so each argument may be a float or, for the Monte Carlo in M4,
a numpy array of samples; sequences are one element per forecast period. Rates are annual decimals
(0.08 = 8%). Invalid inputs raise FinancialMathError instead of returning NaN or infinity: a number
that can't be computed must stop the run, never flow silently into a valuation.

Discounting is end-of-period: a cash flow at the end of period t is discounted over the years
elapsed until then, each period at its own annual rate.
"""

import math
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

Number = Any  # float, or a numpy array of samples (M4)

# Blume (1971): betas regress toward 1 over time; the adjusted beta weights the raw one by 2/3.
BLUME_WEIGHT = 2 / 3

# The smallest positive normal float; below it a float loses precision (backlog #802).
_SMALLEST_NORMAL = sys.float_info.min


# Why a formula has no value, as a code a run can store (backlog #9). The words a reader sees
# live with the report (Decision 11, guardrail 5), not here.
REASONS = frozenset(
    {"growth_not_below_rate", "rate_not_positive", "rate_not_above_minus_100", "invalid_input"}
)


class FinancialMathError(ValueError):
    """An input makes a formula meaningless (e.g. terminal growth at or above the discount rate).

    `reason` is one of REASONS; checks that only guard against bad arguments use invalid_input.
    """

    def __init__(self, message: str, reason: str = "invalid_input"):
        if reason not in REASONS:
            raise ValueError(f"unknown FinancialMathError reason {reason}")
        super().__init__(message)
        self.reason = reason


def _any(condition: Number) -> bool:
    """True if the condition holds for the value, or for any sample in an array."""
    return bool(condition.any()) if hasattr(condition, "any") else bool(condition)


# -- projection -----------------------------------------------------------------------------------


def compound(seed: Sequence[Number], growth: Sequence[Number], lag: int = 1) -> list[Number]:
    """Project a series forward: value[t] = value[t - lag] × (1 + growth[t]).

    lag=1 compounds period on period; lag=4 on quarters grows each quarter from the same quarter a
    year earlier, which keeps seasonality. `seed` holds the last `lag` actual values, oldest first.
    """
    if lag < 1 or len(seed) != lag:
        raise FinancialMathError(f"compound needs exactly lag={lag} seed values, got {len(seed)}")
    values = list(seed)
    for g in growth:
        values.append(values[-lag] * (1 + g))
    return values[lag:]


def fcff(
    ebit: Number, tax_rate: Number, d_and_a: Number, capex: Number, delta_nwc: Number
) -> Number:
    """Unlevered free cash flow: EBIT × (1 − tax) + D&A − capex − ΔNWC (capex is positive)."""
    return ebit * (1 - tax_rate) + d_and_a - capex - delta_nwc


# -- discounting ----------------------------------------------------------------------------------


def discount_factors(rates: Sequence[Number], year_fractions: Sequence[float]) -> list[Number]:
    """End-of-period discount factors under a time-varying annual rate.

    Period i lasts year_fractions[i] years (0.25 for a quarter, 1 for a year) and is discounted at
    rates[i]: factor[t] = Π over i ≤ t of (1 + rates[i]) ** −year_fractions[i].
    """
    if len(rates) != len(year_fractions):
        raise FinancialMathError("rates and year_fractions must have one value per period")
    factors, factor = [], 1.0
    for rate, years in zip(rates, year_fractions, strict=True):
        if _any(rate <= -1):
            raise FinancialMathError(
                f"discount rate must be above -100%, got {rate}", "rate_not_above_minus_100"
            )
        if years <= 0:
            raise FinancialMathError(f"period length must be positive, got {years}")
        factor = factor * (1 + rate) ** -years
        factors.append(factor)
    return factors


def gordon_terminal_value(
    final_annual_cash_flow: Number, discount_rate: Number, terminal_growth: Number
) -> Number:
    """Value, at the end of the last forecast year, of the cash flows after it growing forever."""
    if _any(terminal_growth >= discount_rate):
        raise FinancialMathError(
            f"terminal growth ({terminal_growth}) must be below the discount rate "
            f"({discount_rate})",
            "growth_not_below_rate",
        )
    return final_annual_cash_flow * (1 + terminal_growth) / (discount_rate - terminal_growth)


def value_driver_terminal_value(
    final_annual_nopat: Number, discount_rate: Number, terminal_growth: Number
) -> Number:
    """Value, at the end of the last forecast year, when new investment earns its cost of capital.

    The value-driver formula NOPAT × (1 + g) × (1 − g / RONIC) / (WACC − g) with RONIC = WACC
    (Koller, Goedhart & Wessels, Valuation, 7th ed., ch. 14): reinvestment is tied to growth and
    growth adds no value, so it reduces to NOPAT × (1 + g) / WACC. The cancellation holds only
    where the perpetuity converges, g < WACC; at g ≥ WACC there is no value (backlog #79).
    """
    if _any(discount_rate <= 0):
        raise FinancialMathError(
            f"discount rate must be positive, got {discount_rate}", "rate_not_positive"
        )
    if _any(terminal_growth >= discount_rate):
        raise FinancialMathError(
            f"terminal growth ({terminal_growth}) must be below the discount rate "
            f"({discount_rate})",
            "growth_not_below_rate",
        )
    return final_annual_nopat * (1 + terminal_growth) / discount_rate


@dataclass(frozen=True)
class DCFValue:
    pv_explicit: Number  # present value of the forecast-period cash flows
    terminal_value: Number  # at the end of the last forecast period
    pv_terminal: Number
    enterprise_value: Number

    @property
    def terminal_share(self) -> Number:
        """Share of enterprise value that comes from the terminal value."""
        return self.pv_terminal / self.enterprise_value


def enterprise_value(
    cash_flows: Sequence[Number],
    rates: Sequence[Number],
    year_fractions: Sequence[float],
    terminal_growth: Number,
    final_annual_cash_flow: Number | None = None,
    final_annual_nopat: Number | None = None,
) -> DCFValue:
    """DCF enterprise value: forecast cash flows plus a terminal value, both discounted.

    With final_annual_nopat the terminal value is the value-driver form with new investment
    earning WACC (M4); without it, a Gordon growth of an annual cash flow, which defaults to the
    last period's cash flow (right when the last period is a year). Either is discounted at the
    last period's rate.
    """
    if len(cash_flows) != len(rates):
        raise FinancialMathError("cash_flows and rates must have one value per period")
    if not cash_flows:
        raise FinancialMathError("at least one forecast period is required")
    factors = discount_factors(rates, year_fractions)
    pv_explicit = sum(cf * df for cf, df in zip(cash_flows, factors, strict=True))
    if final_annual_nopat is not None:
        terminal = value_driver_terminal_value(final_annual_nopat, rates[-1], terminal_growth)
    else:
        final = cash_flows[-1] if final_annual_cash_flow is None else final_annual_cash_flow
        terminal = gordon_terminal_value(final, rates[-1], terminal_growth)
    pv_terminal = terminal * factors[-1]
    return DCFValue(pv_explicit, terminal, pv_terminal, pv_explicit + pv_terminal)


# -- enterprise value to value per share ----------------------------------------------------------


def roll_forward(value: Number, rate: Number, years: float) -> Number:
    """A value at one date carried `years` later at an annual rate: value × (1 + rate) ** years."""
    if years < 0:
        raise FinancialMathError(f"can only roll a value forward, got {years} years")
    return value * (1 + rate) ** years


def equity_value(enterprise: Number, net_debt: Number, minority_interest: Number = 0.0) -> Number:
    """Equity value attributable to shareholders: EV − net debt − noncontrolling interests."""
    return enterprise - net_debt - minority_interest


def value_per_share(equity: Number, shares: Number) -> Number:
    if _any(shares <= 0):
        raise FinancialMathError(f"share count must be positive, got {shares}")
    return equity / shares


# -- reported ratios (backlog #140) ---------------------------------------------------------------


def ratio(numerator: Number, denominator: Number) -> Number:
    """A share or margin, as a fraction (0.2 = 20%): numerator ÷ a positive denominator.

    A zero or negative base (revenue, pretax income) makes a margin or a rate meaningless, so it
    raises instead of returning infinity or a sign-flipped share."""
    if _any(denominator <= 0):
        raise FinancialMathError(f"a ratio needs a positive base, got {denominator}")
    return numerator / denominator


def growth(current: Number, prior: Number) -> Number:
    """Growth as a fraction: current ÷ prior − 1, over a positive prior value."""
    if _any(prior <= 0):
        raise FinancialMathError(f"growth needs a positive prior value, got {prior}")
    return current / prior - 1


def pooled_ratio(numerators: Sequence[float], bases: Sequence[float]) -> float:
    """Σ numerators ÷ Σ bases over several periods (backlog #477): a ratio weighted by each
    period's base, as a multi-year margin or tax rate is computed (Σ EBIT ÷ Σ revenue), so a
    larger year counts for more than in the plain mean of the yearly ratios."""
    if len(numerators) != len(bases) or not bases:
        raise FinancialMathError("a pooled ratio needs one base per numerator, at least one")
    return ratio(sum(numerators), sum(bases))


def base_shares(bases: Sequence[float]) -> list[float]:
    """Each period's share of the summed base: its weight in a pooled ratio (backlog #477)."""
    if not bases or sum(bases) <= 0:
        raise FinancialMathError("base shares need bases that sum to a positive figure")
    total = sum(bases)
    return [b / total for b in bases]


def mean(values: Sequence[float]) -> float:
    """The plain average of the values: each period counts the same (backlog #477)."""
    if not values:
        raise FinancialMathError("a mean needs at least one value")
    return sum(values) / len(values)


# -- sensitivity grid (backlog #142) --------------------------------------------------------------


def reinvestment_rate(fcff_value: Number, nopat: Number) -> Number:
    """Share of NOPAT reinvested: 1 − FCFF ÷ NOPAT, over a positive NOPAT (Koller, Goedhart &
    Wessels, *Valuation*, ch. 14). Negative when the company takes out more than it puts in."""
    if _any(nopat <= 0):
        raise FinancialMathError(f"a reinvestment rate needs a positive NOPAT, got {nopat}")
    return 1 - fcff_value / nopat


def implied_ronic(growth_rate: Number, reinvestment: Number) -> Number:
    """Return on new invested capital that growth g at a reinvestment rate implies: g ÷ rate
    (g = reinvestment rate × RONIC; Damodaran, *Investment Valuation*, ch. 12). Only a positive
    reinvestment rate gives a return; at zero or below, growth would come from nothing."""
    if _any(reinvestment <= 0):
        raise FinancialMathError(
            f"an implied return needs a positive reinvestment rate, got {reinvestment}"
        )
    return growth_rate / reinvestment


def change_per_point(
    low_value: Number, high_value: Number, base_value: Number, low_step: float, high_step: float
) -> Number:
    """How much a value moves, as a fraction of its base, per point (0.01) of an input between
    two steps of that input: (high − low) ÷ base ÷ ((high step − low step) × 100)."""
    if high_step <= low_step:
        raise FinancialMathError(f"steps must rise, got {low_step} to {high_step}")
    return ratio(high_value - low_value, base_value) / ((high_step - low_step) * 100)


def net_debt(debt: Number, cash_and_investments: Number) -> Number:
    """Debt − cash and investments; negative means net cash."""
    if _any(debt < 0) or _any(cash_and_investments < 0):
        raise FinancialMathError("debt and cash must be non-negative")
    return debt - cash_and_investments


# -- cost of capital ------------------------------------------------------------------------------


def capm_cost_of_equity(risk_free: Number, beta: Number, equity_risk_premium: Number) -> Number:
    """CAPM: risk-free rate + beta × equity risk premium."""
    return risk_free + beta * equity_risk_premium


def wacc(
    equity_market_value: Number,
    debt: Number,
    cost_of_equity: Number,
    cost_of_debt: Number,
    tax_rate: Number,
) -> Number:
    """Weighted average cost of capital, with debt's cost after tax."""
    if _any(equity_market_value <= 0) or _any(debt < 0):
        raise FinancialMathError("equity value must be positive and debt non-negative")
    total = equity_market_value + debt
    # kept as written since M2: regrouping the debt term moves stored WACCs in the last bit
    return equity_market_value / total * cost_of_equity + debt / total * cost_of_debt * (
        1 - tax_rate
    )


def after_tax_cost_of_debt(cost_of_debt: Number, tax_rate: Number) -> Number:
    """Debt's cost after the tax saving on interest: the lower end of where a WACC can lie."""
    return cost_of_debt * (1 - tax_rate)


def _leverage_factor(debt: Number, equity_market_value: Number, tax_rate: Number) -> Number:
    """1 + (1 − t) × D ÷ E: how much leverage scales an asset beta into an equity beta."""
    if _any(equity_market_value <= 0) or _any(debt < 0):
        raise FinancialMathError("equity value must be positive and debt non-negative")
    if _any(tax_rate < 0) or _any(tax_rate >= 1):
        raise FinancialMathError(f"tax rate must be in [0, 1), got {tax_rate}")
    return 1 + (1 - tax_rate) * debt / equity_market_value


def unlevered_beta(
    beta: Number, debt: Number, equity_market_value: Number, tax_rate: Number
) -> Number:
    """Hamada (1972), with the tax term as Damodaran teaches it: the beta of the business alone,
    βu = βL ÷ (1 + (1 − t) D ÷ E). Assumes the debt carries no market risk (debt beta 0)."""
    return beta / _leverage_factor(debt, equity_market_value, tax_rate)


def relevered_beta(
    unlevered: Number, debt: Number, equity_market_value: Number, tax_rate: Number
) -> Number:
    """Hamada's equity beta at a new capital structure: βL = βu × (1 + (1 − t) D ÷ E)."""
    return unlevered * _leverage_factor(debt, equity_market_value, tax_rate)


def cost_of_debt(interest: Number, average_debt: Number) -> Number:
    """Pre-tax cost of debt: a year's interest over the average debt outstanding in that year."""
    if _any(average_debt <= 0):
        raise FinancialMathError(f"average debt must be positive, got {average_debt}")
    return interest / average_debt


def blended_rate(
    long_rate: Number, long_amount: Number, short_rate: Number, short_amount: Number
) -> Number:
    """Two rates weighted by the amounts they apply to (backlog #543: a company's stated rates
    on its long-term and short-term debt, by the debt each covers at a year end). The amounts
    must be zero or above and add up to more than zero."""
    if _any(long_amount < 0) or _any(short_amount < 0):
        raise FinancialMathError(
            f"amounts must be zero or above, got {long_amount} and {short_amount}"
        )
    total = long_amount + short_amount
    if _any(total <= 0):
        raise FinancialMathError(f"the amounts must add up to more than zero, got {total}")
    # the long-term rate moved toward the short-term one by the short-term share: the same
    # weighted mean, but it stays between the two rates even for amounts so small that
    # rate × amount underflows to zero (Hypothesis, 5e-324)
    return long_rate + (short_rate - long_rate) * (short_amount / total)


def ols_beta(stock_returns: Sequence[float], market_returns: Sequence[float]) -> float:
    """Slope of stock returns on market returns: cov(stock, market) / var(market)."""
    n = len(stock_returns)
    if n != len(market_returns):
        raise FinancialMathError("stock and market returns must cover the same dates")
    if n < 3:
        raise FinancialMathError(f"at least 3 returns are needed for a beta, got {n}")
    mean_s, mean_m = sum(stock_returns) / n, sum(market_returns) / n
    cov = sum(
        (s - mean_s) * (m - mean_m) for s, m in zip(stock_returns, market_returns, strict=True)
    )
    var = sum((m - mean_m) ** 2 for m in market_returns)
    if var == 0:
        raise FinancialMathError("market returns have no variance")
    return cov / var


def blume_adjusted_beta(raw_beta: Number) -> Number:
    return BLUME_WEIGHT * raw_beta + (1 - BLUME_WEIGHT)


def ols_beta_std_error(stock_returns: Sequence[float], market_returns: Sequence[float]) -> float:
    """Ordinary least squares standard error of `ols_beta`'s slope on the same returns:
    sqrt(Σ residual² / (n − 2) / Σ (m − m̄)²), under the estimate's own assumptions (plain
    OLS, no correction for autocorrelation or changing variance; backlog #481)."""
    beta = ols_beta(stock_returns, market_returns)  # checks the lengths, n >= 3, the variance
    n = len(stock_returns)
    mean_s, mean_m = sum(stock_returns) / n, sum(market_returns) / n
    alpha = mean_s - beta * mean_m
    residuals = sum(
        (s - alpha - beta * m) ** 2 for s, m in zip(stock_returns, market_returns, strict=True)
    )
    var = sum((m - mean_m) ** 2 for m in market_returns)
    return math.sqrt(max(residuals, 0.0) / (n - 2) / var)


def blume_adjusted_std_error(raw_std_error: Number) -> Number:
    """The Blume-adjusted beta's standard error: the adjustment is linear in the raw beta
    (BLUME_WEIGHT × raw + a constant), so its error is BLUME_WEIGHT × the raw beta's."""
    return BLUME_WEIGHT * raw_std_error


# -- equity risk premium --------------------------------------------------------------------------


def bond_total_return(start_yield: float, end_yield: float, maturity: int = 10) -> float:
    """One year's total return on a par bond: the coupon plus the price change as yields move.

    Bought at par at start_yield (so its coupon is start_yield) and priced a year later at
    end_yield, as a bond of the same maturity (the standard approximation, as in Damodaran's
    historical returns).
    """
    if start_yield <= -1 or end_yield <= -1:
        raise FinancialMathError("yields must be above -100%")
    discount = (1 + end_yield) ** -maturity
    annuity = maturity if end_yield == 0 else (1 - discount) / end_yield
    price = start_yield * annuity + discount
    return start_yield + price - 1


@dataclass(frozen=True)
class RiskPremium:
    geometric: float  # geometric mean equity return − geometric mean bond return
    arithmetic: float  # mean of the yearly excess returns
    std_error: float  # of the arithmetic mean: stdev of yearly excess returns / √years
    years: int


def _geometric_mean(returns: Sequence[float]) -> float:
    return math.prod(1 + r for r in returns) ** (1 / len(returns)) - 1


def historical_premium(
    equity_returns: Sequence[float], bond_returns: Sequence[float]
) -> RiskPremium:
    """Realized premium of stocks over bonds, from yearly total returns over the same years."""
    n = len(equity_returns)
    if n != len(bond_returns):
        raise FinancialMathError("equity and bond returns must cover the same years")
    if n < 2:
        raise FinancialMathError(f"at least 2 years are needed for a premium, got {n}")
    excess = [e - b for e, b in zip(equity_returns, bond_returns, strict=True)]
    mean = sum(excess) / n
    stdev = math.sqrt(sum((x - mean) ** 2 for x in excess) / (n - 1))
    return RiskPremium(
        geometric=_geometric_mean(equity_returns) - _geometric_mean(bond_returns),
        arithmetic=mean,
        std_error=stdev / math.sqrt(n),
        years=n,
    )


# -- shocks (M4, Decision 6) ----------------------------------------------------------------------

# z of the 90th percentile of a standard normal: low and high sit this many σ from the median
Z90 = 1.2815515655446004


def shock_shape(start: int, horizon: int, decay: float, quarters: int) -> list[float]:
    """Share of a shock's magnitude in force at each quarter h = 1…quarters.

    decay^(h − start) for start ≤ h < start + horizon, else 0 (Build Plan M4). decay = 1 keeps
    the effect constant over the horizon.
    """
    if not 0 < decay <= 1:
        raise FinancialMathError(f"decay must be in (0, 1], got {decay}")
    if horizon < 1 or start < 1 or start + horizon - 1 > quarters:
        raise FinancialMathError(
            f"a shock from quarter {start} lasting {horizon} must fit in {quarters} quarters"
        )
    return [
        decay ** (h - start) if start <= h < start + horizon else 0.0
        for h in range(1, quarters + 1)
    ]


def split_normal(low: float, base: float, high: float, z: Number) -> Number:
    """A magnitude whose p10, p50 and p90 are low, base and high, from standard normal draws z.

    Below the median it is a normal with σ = (base − low) / Z90, above it one with
    σ = (high − base) / Z90, each side with half the probability, so an asymmetric range keeps
    its three quantiles exactly. low = base = high gives a constant.
    """
    if not low <= base <= high:
        raise FinancialMathError(f"need low ≤ base ≤ high, got {low}, {base}, {high}")
    sigma_low, sigma_high = (base - low) / Z90, (high - base) / Z90
    if hasattr(z, "shape"):
        import numpy as np

        return base + z * np.where(z < 0, sigma_low, sigma_high)
    return base + z * (sigma_low if z < 0 else sigma_high)


# -- forecast errors and ranges (M9) --------------------------------------------------------------


def log_ratio(actual: float, forecast: float) -> float:
    """ln(actual / forecast): a revenue miss as a multiplicative error (M9). Needs both > 0."""
    if not (actual > 0 and forecast > 0):
        raise FinancialMathError(f"log ratio needs positive values, got {actual} and {forecast}")
    return math.log(actual / forecast)


def margin_error(actual_ebit: float, forecast_ebit: float, actual_revenue: float) -> float:
    """(actual EBIT − forecast EBIT) / actual revenue: an EBIT miss in margin points (M9)."""
    if actual_revenue == 0:
        raise FinancialMathError("cannot scale an EBIT error by a zero revenue")
    return (actual_ebit - forecast_ebit) / abs(actual_revenue)


def apply_revenue_error(forecast: Number, error: Number) -> Number:
    """A revenue forecast with a past log-ratio error applied: F · exp(e) (M9)."""
    if hasattr(forecast, "shape") or hasattr(error, "shape"):
        import numpy as np

        return forecast * np.exp(error)
    return forecast * math.exp(error)


def apply_margin_error(forecast_ebit: Number, error: Number, revenue: Number) -> Number:
    """An EBIT forecast with a past margin-point error applied: F + e · |R| (M9).

    `revenue` is the revenue drawn with the same error, so an origin's own error applied to its
    own forecast gives back its actual."""
    return forecast_ebit + error * abs(revenue)


def rescale_error(error: Number, from_scale: Number, to_scale: Number) -> Number:
    """A past miss moved from its own company's scale to another's: e · (to / from) (backlog
    #125). Written as one ratio, so a miss rescaled between equal scales is returned to the bit.
    Both scales must be positive.

    A miss that is not zero but is, or would come back, below the smallest normal float (about
    2.2e-308) is refused (backlog #802): below it a float keeps only a few bits, so the moved miss
    would lose its size, and at zero its sign, without saying so. IEEE 754 lets a program signal
    underflow instead of passing it on silently (Goldberg 1991, section 2.2.4). No real miss comes
    near it: a nonzero log ratio or margin difference is about 1e-17 or more."""
    if _any(from_scale <= 0) or _any(to_scale <= 0):
        raise FinancialMathError(
            f"rescaling a miss needs positive scales, got {from_scale} and {to_scale}"
        )
    moved = error * (to_scale / from_scale)
    tiny = (abs(error) < _SMALLEST_NORMAL) | (abs(moved) < _SMALLEST_NORMAL)
    if _any((error != 0) & tiny):
        raise FinancialMathError(
            f"the miss {error!r} moved from scale {from_scale!r} to {to_scale!r} is below the "
            "smallest normal float, so its size or sign would be lost"
        )
    return moved


def log_ratio_as_shares(size: float) -> tuple[float, float]:
    """A miss of `size` log points (ln(actual / forecast), M9) as shares of the forecast, upward
    and downward: (exp(s) − 1, 1 − exp(−s)) (backlog #785). The two differ: 0.262 is +29.9% and
    −23.0%. Needs a size of zero or more."""
    if not size >= 0:
        raise FinancialMathError(f"a miss's size must be zero or more, got {size}")
    return math.expm1(size), -math.expm1(-size)


def relative_width(low: float, high: float, centre: float) -> float:
    """(high − low) / centre: a range's width as a share of its centre (backlog #785, the
    very-wide note). Needs a positive centre."""
    if not centre > 0:
        raise FinancialMathError(f"a relative width needs a positive centre, got {centre}")
    return (high - low) / centre


# -- the inputs behind an answer (backlog #471) ---------------------------------------------------


def growth_contribution(current: Number, prior: Number, prior_total: Number) -> Number:
    """One part's contribution to the growth of a total: (part now − the same part a year
    earlier) ÷ the year-earlier total, over a positive total. The parts' contributions add up to
    the total's growth exactly when the parts add up to the total in both years."""
    if _any(prior_total <= 0):
        raise FinancialMathError(f"a contribution needs a positive prior total, got {prior_total}")
    return (current - prior) / prior_total


def difference(current: Number, prior: Number) -> Number:
    """A part's change between two periods, current − prior, in the parts' own currency (the bar
    behind a quarter's contribution to the year's growth)."""
    return current - prior


def contribution_amount(contribution: Number, prior_total: Number) -> Number:
    """A contribution to a total's growth turned back into an amount: contribution × the
    year-earlier total (what the quarters leave unexplained, in the total's currency). The inverse
    of `growth_contribution` over the same positive total."""
    if _any(prior_total <= 0):
        raise FinancialMathError(f"a contribution needs a positive prior total, got {prior_total}")
    return contribution * prior_total


# -- what moved a total (backlog #683) ------------------------------------------------------------


def share_of_change(part_change: Number, total_change: Number) -> Number:
    """A part's share of a total's change: part change ÷ total change. The parts' shares add up to
    1 when their changes add up to the total's; the sign says whether the part moved with the
    total (positive) or against it (negative). A total that did not move has no shares."""
    if _any(total_change == 0):
        raise FinancialMathError("a share of change needs a total that changed")
    return part_change / total_change
