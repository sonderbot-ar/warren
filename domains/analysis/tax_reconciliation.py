"""How much of each year's tax reconciliation the filings tag, and where the one-offs sit (backlog
#939, step 1: measure before any rule).

#405 found one-off tax items inside the 0%–50% year screen (Apple FY2024's EU State Aid charge,
PG FY2019's goodwill impairment, Microsoft FY2015 and FY2019) and no median screen that finds them.
The fix the literature gives (Koller, Goedhart and Wessels) is item by item: take the tax on a
one-off out of its year, from the tax footnote's reconciliation. Before any such rule, this report
measures whether Warren can read that footnote. For each profitable fiscal year a run would read
on `as_of` (the engine's own `load_history` and `resolve`, as `tax_screen` does) it takes the
reconciliation filed with the year's tax figure (`domains.fundamentals.tax_reconciliation`) and
shows:

- the tax the tagged lines add up to: the statutory line plus every other line with its
  taxonomy sign, a percent line as its share of the year's pretax income;
- the untagged rest (`residual`): the year's tax less that sum, in points of pretax income. A
  table whose every line is a standard tag closes to within `CLOSES`; a rest larger than that is
  a line Warren cannot read (a company's own tag, which company facts drop) or a sign or base
  the filing set differently;
- the tagged one-off lines (`role` `one_off:<kind>` in the tag table), and the year's rate less
  their tax lines. That is not a normalised rate: a charge no tax deduction follows (PG FY2019's
  impairment) also lowered the pretax income, which the line does not give back.

Read-only and point-in-time: figures and tables filed on or before `as_of` only. For the engine
team's measurements, not for the app. Nothing is stored and no reading rule changes.
"""

import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from domains.analysis.math_engine import EngineError, load_history, resolve
from domains.fundamentals.tax_reconciliation import (
    FiledTable,
    ReconLine,
    company_facts_document,
    filed_tables,
)

# A table closes when its tagged lines come within half a point of the year's own rate: filings
# round each percent line to a tenth of a point (at most 0.05 off), so ten lines are at most half a
# point off and typically about 0.1 (the #939 professor); amounts round to millions on billions of
# pretax income. A missing line of half a point or more is one the report should show.
CLOSES = 0.005
# A one-off line or a rest is listed in the closing lists from one point of pretax income (the
# report's own margin: it chooses what is listed, never what a run reads).
LIST_FROM = 0.01


@dataclass(frozen=True)
class Line:
    """One counted line: its tag, what it adds to the tax in currency, and its kind."""

    tag: str
    cause: str
    amount: float  # signed: positive raises the tax
    one_off: str | None
    from_percent: bool
    # a credit-balance line filed negative: the taxonomy says a positive value lowers the tax,
    # but some filers enter the sign their table prints (PG's "(2.2)%" FDII line, the #939
    # analyst), so its sign is read both ways
    ambiguous: bool = False


@dataclass(frozen=True)
class ReconYear:
    fiscal_year: int
    period_end: date
    pretax: float
    tax: float
    table: FiledTable | None
    same_filing: bool  # the table is from the filing of the tax figure a run reads (else newest)
    statutory: float | None  # the tax at the statutory rate, in currency
    lines: tuple[Line, ...] = ()
    unsigned: tuple[str, ...] = ()  # tags the tag table does not list: not counted
    nested: tuple[str, ...] = ()  # sub-lines left out because their parent line holds them
    unmatched: tuple[str, ...] = ()  # parent lines counted beside sub-lines they do not equal

    @property
    def rate(self) -> float:
        return self.tax / self.pretax

    @property
    def status(self) -> str:
        """`no_table` (no reconciliation filed for the year by `as_of`), `no_statutory` (a table
        with no statutory line to start from), `closes` or `open`."""
        if self.table is None:
            return "no_table"
        if self.statutory is None:
            return "no_statutory"
        return "closes" if abs(self.residual_points or 0.0) <= CLOSES else "open"

    @property
    def residual_other_reading(self) -> float | None:
        """The rest with every ambiguous line read as already signed (its value as filed)."""
        residual = self.residual
        if residual is None:
            return None
        return residual + 2 * sum(line.amount for line in self.lines if line.ambiguous)

    @property
    def status_other_reading(self) -> str:
        """`status` with the ambiguous lines read the other way; the same when there are none."""
        if self.status in ("no_table", "no_statutory"):
            return self.status
        rest = (self.residual_other_reading or 0.0) / self.pretax
        return "closes" if abs(rest) <= CLOSES else "open"

    @property
    def tagged_tax(self) -> float | None:
        if self.statutory is None:
            return None
        return self.statutory + sum(line.amount for line in self.lines)

    @property
    def residual(self) -> float | None:
        tagged = self.tagged_tax
        return None if tagged is None else self.tax - tagged

    @property
    def residual_points(self) -> float | None:
        residual = self.residual
        return None if residual is None else residual / self.pretax

    @property
    def one_offs(self) -> tuple[Line, ...]:
        return tuple(line for line in self.lines if line.one_off)

    @property
    def one_off_points(self) -> float:
        return sum(line.amount for line in self.one_offs) / self.pretax

    @property
    def rate_without_one_offs(self) -> float:
        """The rate less the tagged one-offs' tax lines (pretax unchanged: not a normalised rate,
        see the module's docstring)."""
        return self.rate - self.one_off_points


@dataclass(frozen=True)
class CompanyRecon:
    ticker: str
    as_of: date
    years: list[ReconYear]
    losses: list[int] = field(default_factory=list)  # loss years: no rate to reconcile (#393)
    unreadable: list[int] = field(default_factory=list)  # no pretax or tax Warren can read

    def count(self, status: str, other_reading: bool = False) -> int:
        return sum(
            1
            for y in self.years
            if (y.status_other_reading if other_reading else y.status) == status
        )


def counted_lines(
    table: FiledTable, pretax: float
) -> tuple[float | None, list[Line], list[str], list[str], list[str]]:
    """The statutory line, the other counted lines, the unsigned tags, the nested sub-lines and
    the unmatched parents of one filed table. A cause filed as both an amount and a percent
    counts once, as the amount. A parent cause filed with its sub-causes (`TaxCredits` with
    `TaxCreditsResearch`) counts alone when it equals their sum within `CLOSES`. Otherwise every
    line counts: the parent is then an "other" line beside named ones, or a total of which only
    some sub-lines are tagged, which double counts, so it is named in `unmatched`."""
    by_cause: dict[str, ReconLine] = {}
    unsigned: list[str] = []
    for line in table.lines:
        if line.rule is None:
            unsigned.append(line.tag)
            continue
        key = line.rule.cause
        held = by_cause.get(key)
        if held is None or (held.percent and not line.percent):
            by_cause[key] = line

    def amount(line: ReconLine) -> float:
        assert line.rule is not None
        value = line.value * pretax if line.percent else line.value
        return line.rule.sign * value

    statutory_line = by_cause.pop("statutory", None)
    statutory = amount(statutory_line) if statutory_line else None
    amounts = {key: amount(line) for key, line in by_cause.items()}
    nested: set[str] = set()  # causes a parent line holds
    unmatched: list[str] = []
    for parent in sorted(amounts, key=len):
        children = [k for k in amounts if k != parent and k.startswith(parent)]
        if not children or parent in nested:
            continue
        if abs(amounts[parent] - sum(amounts[k] for k in children)) <= CLOSES * abs(pretax):
            nested.update(children)
        else:
            unmatched.append(by_cause[parent].tag)
    lines = []
    for key, line in sorted(by_cause.items()):
        if key in nested:
            continue
        rule = line.rule
        assert rule is not None
        ambiguous = rule.sign == -1 and line.value < 0
        lines.append(Line(line.tag, key, amounts[key], rule.one_off, line.percent, ambiguous))
    nested_tags = sorted(by_cause[k].tag for k in nested)
    return statutory, lines, sorted(unsigned), nested_tags, sorted(unmatched)


def _table_for(tables: list[FiledTable], accession: str | None) -> tuple[FiledTable | None, bool]:
    """The table filed with the year's tax figure, or else the newest one for the year."""
    for table in tables:
        if accession is not None and table.accession_no == accession:
            return table, True
    return (tables[-1], False) if tables else (None, False)


def company_recon(
    conn: sqlite3.Connection,
    ticker: str,
    cik: str,
    as_of: date,
    document: dict[str, Any],
) -> CompanyRecon:
    history = load_history(conn, cik, as_of)
    tables = filed_tables(document, as_of)
    years: list[ReconYear] = []
    losses: list[int] = []
    unreadable: list[int] = []
    for fiscal_year in sorted({y for (name, y) in history.annual if name == "revenue"}):
        get = history.year(fiscal_year)
        where = f"FY{fiscal_year}"
        try:
            pretax = resolve("pretax", get, where)
            tax = resolve("tax", get, where)
        except EngineError:
            unreadable.append(fiscal_year)
            continue
        if pretax.value <= 0:
            losses.append(fiscal_year)
            continue
        fact = tax.facts[0] if tax.facts else None
        period_end = fact.period_end if fact else pretax.facts[0].period_end
        table, same = _table_for(tables.get(period_end, []), fact.accession_no if fact else None)
        if table is None:
            empty = ReconYear(fiscal_year, period_end, pretax.value, tax.value, None, False, None)
            years.append(empty)
            continue
        statutory, lines, unsigned, nested, unmatched = counted_lines(table, pretax.value)
        years.append(
            ReconYear(
                fiscal_year,
                period_end,
                pretax.value,
                tax.value,
                table,
                same,
                statutory,
                tuple(lines),
                tuple(unsigned),
                tuple(nested),
                tuple(unmatched),
            )
        )
    return CompanyRecon(ticker, as_of, years, losses, unreadable)


def all_recon(
    conn: sqlite3.Connection,
    as_of: date,
    ticker: str | None = None,
    documents: Callable[[str], dict[str, Any]] | None = None,
) -> Iterator[CompanyRecon]:
    """Each company's report; `documents(cik)` gives its company facts (default: the EDGAR
    cache, through `company_facts_document`)."""
    read = documents or company_facts_document
    rows = conn.execute("SELECT ticker, cik FROM companies ORDER BY ticker").fetchall()
    for name, cik in rows:
        if ticker is None or name == ticker:
            yield company_recon(conn, name, cik, as_of, read(cik))


def _points(value: float) -> str:
    return f"{value * 100:+.1f} pts"


def lines(company: CompanyRecon) -> list[str]:
    """The report for one company: a header with its counts, then one line per profitable year."""
    n = len(company.years)
    head = (
        f"{company.ticker:5} {n} profitable years: {company.count('closes')} close within "
        f"{CLOSES * 100:.1f} pts, {company.count('open')} open, "
        f"{company.count('no_statutory')} without a statutory line, "
        f"{company.count('no_table')} without a table; "
        f"{company.count('closes', other_reading=True)} close with ambiguous signs read as filed, "
        f"{sum(1 for y in company.years if y.status == 'closes' and not y.same_filing)} "
        "close on a table not filed with the tax figure"
    )
    out = [head]
    if company.losses:
        out.append("      loss years: " + ", ".join(f"FY{y}" for y in company.losses))
    if company.unreadable:
        out.append("      unreadable: " + ", ".join(f"FY{y}" for y in company.unreadable))
    for year in company.years:
        text = f"      FY{year.fiscal_year} {year.rate:6.1%}  {year.status:12}"
        if year.table is not None:
            where = "the tax figure's filing" if year.same_filing else "newest table"
            text += f" {year.table.form} {year.table.filed_at.isoformat()} ({where})"
        if year.residual_points is not None:
            text += f"  untagged {_points(year.residual_points)}"
        if any(line.ambiguous for line in year.lines):
            other = (year.residual_other_reading or 0.0) / year.pretax
            text += f" (ambiguous sign: {_points(other)} read as filed)"
        for line in year.one_offs:
            text += f"  {line.one_off} {_points(line.amount / year.pretax)}"
        if year.unsigned:
            text += "  unsigned: " + ", ".join(year.unsigned)
        if year.unmatched:
            text += "  parent beside sub-lines: " + ", ".join(year.unmatched)
        out.append(text)
    return out


def largest_rests(companies: list[CompanyRecon], n: int = 10) -> list[tuple[str, ReconYear]]:
    """The `n` years whose untagged rest is largest in size (from `LIST_FROM`), ties by ticker
    then year."""
    rows = [
        (c.ticker, y)
        for c in companies
        for y in c.years
        if y.residual_points is not None and abs(y.residual_points) >= LIST_FROM
    ]
    return sorted(rows, key=lambda r: (-abs(r[1].residual_points or 0), r[0], r[1].fiscal_year))[:n]


def tagged_one_offs(companies: list[CompanyRecon]) -> list[tuple[str, ReconYear, Line]]:
    """Every tagged one-off line of at least `LIST_FROM` of its year's pretax income."""
    return [
        (c.ticker, y, line)
        for c in companies
        for y in c.years
        for line in y.one_offs
        if abs(line.amount / y.pretax) >= LIST_FROM
    ]
