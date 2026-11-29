"""Annual figures in quarterly filings, far from the 10-Ks' figure for the year (backlog #646).

A 10-Q reports quarters and the year to date; a figure dated over a whole fiscal year is rare in
one (a comparative of last year's total). Caterpillar's Q1 2011 10-Q (0001104659-11-027403) is
the only 10-Q in the snapshot of nov.28.2026 with such a fact on a mapped item: amortization of
intangibles of 15M dated 2010-01-01 to 2010-12-31, against 76M in all three 10-Ks that give
FY2010. The 10-Q's own Q1 2011 figure is 22M and Caterpillar's quarterly amortization ran near
15M, so it is most likely the Q1 2010 comparative tagged with a full-year context, an error SEC
staff name ("context dates carried over from a prior period's filing").

Interim statements cover the quarter, the year to date and their comparatives (Regulation S-X
10-01(c)), so every annual flow figure a 10-Q or 10-Q/A gives is listed, in any unit, with the
figures 10-Ks and 10-K/As filed by the date give the same item, tag, unit and fiscal year, and the
10-Q's figure as a share of each. The period's length cannot show the error (both dates are a full
year); only the value can. A figure is *far* when there is at least one 10-K figure, every one of
the same sign, and the 10-Q's is outside half to twice every one of them (FAR_RATIO): likely a
shorter period under a year's dates. A quarter tagged as a year is near a quarter of the year
(Caterpillar: 0.20); a 10-Q repeating last year's total, or a restatement of a few percent, is
near 1; half sits between, and twice keeps the band symmetric. The band is a judgment placed
around the quarter's 0.25, not a published rule; a half-year under a year's dates (about 0.5)
can fall either side and nine months (about 0.75) inside, which is why every figure is listed.
A figure of the other sign is the sign-flip check's (backlog #280). Prior art misses this shape:
XBRL US DQC_0006 checks a period's length against the filing's period focus (both are a year),
and DQC_0108 a shorter period larger than a longer one inside one filing (15 is smaller).

This only lists, from the stored rows. Since backlog #648 every figure it lists is also left out
of every read (`facts.is_quarterly_annual`), so the annual read takes the year from the 10-Ks
by rule, not by the tie-break between two periods with one end date that kept Caterpillar's 76M
before (`facts._one_per_period`).
"""

import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

FAR_RATIO = 2.0  # outside 1/FAR_RATIO to FAR_RATIO times every 10-K figure (module docstring)

QUERY = """
SELECT f.xbrl_concept, f.fiscal_year, f.period_start, f.period_end, f.value, f.unit,
       f.accession_no, f.form, f.filed_at, c.canonical_name
FROM financial_facts f JOIN concepts c USING (xbrl_concept)
WHERE f.cik = ? AND f.filed_at <= ? AND f.fiscal_period = 'FY'
  AND f.fiscal_year IS NOT NULL AND c.period_type = 'duration'
  AND f.form IN ('10-Q', '10-Q/A', '10-K', '10-K/A')
"""


@dataclass(frozen=True)
class AnnualFigure:
    """A 10-K's figure the quarterly filing's figure was compared with."""

    value: float
    accession_no: str
    filed_at: str


@dataclass(frozen=True)
class AnnualInQuarterly:
    ticker: str
    canonical_name: str
    xbrl_concept: str
    fiscal_year: int
    period_start: str
    period_end: str
    value: float
    unit: str
    accession_no: str  # the 10-Q
    form: str
    filed_at: str
    annual_figures: tuple[AnnualFigure, ...]  # every 10-K figure for the year, oldest first
    far: bool  # outside half to twice every 10-K figure, same sign (module docstring)


@dataclass(frozen=True)
class AnnualInQuarterlyScan:
    figures: list[AnnualInQuarterly] = field(default_factory=list)  # every one, far or not

    @property
    def findings(self) -> list[AnnualInQuarterly]:
        """The far ones: likely a shorter period under a year's dates."""
        return [f for f in self.figures if f.far]

    @property
    def without_10k(self) -> int:
        """Figures with no 10-K figure for the year to compare."""
        return sum(1 for f in self.figures if not f.annual_figures)


def annual_figures_in_quarterly_filings(
    conn: sqlite3.Connection, cik: str, as_of: date | str
) -> AnnualInQuarterlyScan:
    """Every 10-Q annual figure filed on or before `as_of`, with the 10-Ks' figures and whether
    it is far from them (module docstring), sorted by item, year and filing. Reads every tag
    and unit of every mapped flow item."""
    as_of = as_of.isoformat() if isinstance(as_of, date) else as_of
    company = conn.execute("SELECT ticker FROM companies WHERE cik = ?", (cik,)).fetchone()
    ticker = company[0] if company else cik
    quarterly: list[sqlite3.Row] = []
    annual: dict[tuple, list[sqlite3.Row]] = defaultdict(list)
    for row in conn.execute(QUERY, (cik, as_of)):
        if row["form"].startswith("10-Q"):
            quarterly.append(row)
        else:
            annual[_key(row)].append(row)
    found = []
    for row in quarterly:
        figures = sorted(
            annual.get(_key(row), []), key=lambda r: (r["filed_at"], r["accession_no"])
        )
        found.append(
            AnnualInQuarterly(
                ticker=ticker,
                canonical_name=row["canonical_name"],
                xbrl_concept=row["xbrl_concept"],
                fiscal_year=row["fiscal_year"],
                period_start=row["period_start"],
                period_end=row["period_end"],
                value=row["value"],
                unit=row["unit"],
                accession_no=row["accession_no"],
                form=row["form"],
                filed_at=row["filed_at"],
                annual_figures=tuple(
                    AnnualFigure(f["value"], f["accession_no"], f["filed_at"]) for f in figures
                ),
                far=bool(figures) and all(_far(row["value"], f["value"]) for f in figures),
            )
        )
    found.sort(key=lambda f: (f.canonical_name, f.fiscal_year, f.filed_at, f.accession_no, f.unit))
    return AnnualInQuarterlyScan(figures=found)


def _key(row: sqlite3.Row) -> tuple:
    return (row["canonical_name"], row["xbrl_concept"], row["unit"], row["fiscal_year"])


def _far(value: float, annual: float) -> bool:
    """Same sign, and outside 1/FAR_RATIO to FAR_RATIO times the 10-K's figure."""
    if value == 0 or annual == 0 or (value > 0) != (annual > 0):
        return False
    ratio = value / annual
    return ratio < 1 / FAR_RATIO or ratio > FAR_RATIO
