"""Actual revenue and EBIT as first reported, on a run's own EBIT definition (backlog #751).

Moved from the evaluation harness so the AI's shock proposals (`domains/llm/propose.py`), which
sit below evaluation, read them from the engine. The harness wraps both readers and turns an
`ActualsError` into its own `EvaluationError`, with the same message.
"""

from dataclasses import dataclass
from datetime import date

from domains.analysis.math_engine import CHAINS, trace
from domains.fundamentals.schemas import Fact

ITEMS = sorted({"revenue", *(item for alt in CHAINS["ebit"] for item in alt)})


class ActualsError(ValueError):
    """An actual can't be read on the run's definition."""


def label(fiscal_year: int, quarter: int) -> str:
    return f"FY{fiscal_year}Q{quarter}"


def ebit_alternative(method: str) -> int:
    """Which EBIT alternative a history:ebit row used (0 primary, i for the i-th fallback)."""
    if not method.startswith("fallback: "):
        return 0
    items = tuple(method.removeprefix("fallback: ").split(" = ", 1)[0].split(" + "))
    try:
        return CHAINS["ebit"].index(items)
    except ValueError as e:
        raise ActualsError(f"unrecognised EBIT method: {method[:80]}") from e


@dataclass(frozen=True)
class Actual:
    revenue: Fact
    ebit: float
    ebit_facts: list[Fact]
    filed_at: date

    @property
    def derived(self) -> bool:
        return self.revenue.derived or any(f.derived for f in self.ebit_facts)

    @property
    def method(self) -> str:
        return "; ".join(trace(f) for f in [self.revenue, *self.ebit_facts])


def first_reported(
    facts: dict[tuple, Fact], fiscal_year: int, quarter: int, alternative: int
) -> Actual | None:
    """A quarter's revenue and EBIT as first reported, EBIT on the run's own definition.

    None when the quarter isn't reported yet. Fails when it is reported but only under another
    EBIT definition, so forecast and actual are never on different definitions.
    """
    period = f"Q{quarter}"
    revenue = facts.get(("revenue", fiscal_year, period))
    if revenue is None:
        return None
    alternatives = CHAINS["ebit"]
    chosen = [facts.get((item, fiscal_year, period)) for item in alternatives[alternative]]
    if any(f is None for f in chosen):
        others = [
            " + ".join(alt)
            for i, alt in enumerate(alternatives)
            if i != alternative and all(facts.get((n, fiscal_year, period)) for n in alt)
        ]
        detail = f"reported only as {', '.join(others)}" if others else "not reported"
        raise ActualsError(
            f"EBIT for {label(fiscal_year, quarter)} on the run's definition "
            f"({' + '.join(alternatives[alternative])}) is {detail}"
        )
    used = [f for f in chosen if f is not None]
    filed = max(f.filed_at for f in [revenue, *used])
    return Actual(revenue, sum(f.value for f in used), used, filed)
