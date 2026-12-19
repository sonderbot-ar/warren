"""The income tax reconciliation a 10-K files, read from EDGAR's company facts (backlog #939).

A 10-K's tax footnote walks from the tax at the statutory rate to the tax the company booked, one
line per cause (state taxes, foreign rates, credits, an impairment no tax deduction follows, a
settlement, the 2017 reform's charge). Koller, Goedhart and Wessels normalise a company's tax rate
item by item from this table, so #939 asks first how much of it the filings tag in a way Warren can
read. This module is the source side of that question (Decision 11: sources behind adapters): it
reads every `IncomeTaxReconciliation*` and `EffectiveIncomeTaxRateReconciliation*` fact of a
company's company facts document, as known on a date, and gives each line the sign the taxonomy
gives it. It stores nothing and changes no reading rule.

Two limits come from the source, not from this code. Company facts carry the standard us-gaap
tags only, so a line a company tagged with its own (custom) tag never reaches Warren; and a
percent line has no debit or credit in the taxonomy, so it takes its amount twin's (the same
cause's `IncomeTaxReconciliation...` amount tag). `tax_reconciliation_tags.csv` holds, for each
tag the universe's filings use, whether it is an amount or a percent, whether a positive value
raises the tax (`debit`) or lowers it (`credit`), where that came from (`table`: the SEC's
Financial Statement and Notes tag tables of 2018q4, 2024q4 and 2026-02, column `crdr`;
`twin:<tag>`; `name` or `assumed`, said in the row), and its role: the `statutory` base line, a
`one_off:<kind>` cause the issue names, or an ordinary `line`. A tag the table does not list is
read with no sign and counted apart, never guessed.
"""

import csv
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from domains.fundamentals.edgar_client import EdgarClient

TAGS_PATH = Path(__file__).parent / "tax_reconciliation_tags.csv"
PREFIXES = ("IncomeTaxReconciliation", "EffectiveIncomeTaxRateReconciliation")
FORMS = ("10-K", "10-K/A")
PERCENT_UNITS = ("pure", "Rate")  # PG tags some percent lines in a unit it calls Rate
# A fiscal year of 52 or 53 weeks, or a calendar year: 364 to 371 days from start to end
YEAR_DAYS = (350, 380)
ROLES = ("statutory", "line")
ONE_OFF_KINDS = (
    "impairment",
    "settlement",
    "rate_change",
    "tax_reform",
    "repatriation",
    "disposal",
)


class TaxReconciliationError(ValueError):
    """tax_reconciliation_tags.csv is malformed."""


@dataclass(frozen=True)
class TagRule:
    tag: str
    kind: str  # amount (in the filing's currency) or percent (a share of pretax income)
    balance: str  # debit: a positive value raises the tax; credit: it lowers it
    balance_from: str
    role: str  # statutory, line or one_off:<kind>

    @property
    def sign(self) -> int:
        return 1 if self.balance == "debit" else -1

    @property
    def one_off(self) -> str | None:
        return self.role.split(":", 1)[1] if self.role.startswith("one_off:") else None

    @property
    def cause(self) -> str:
        """The cause the line names, the same for a tag's amount and percent forms (so one
        filing's two forms of one line are counted once): the tag less its prefix and suffix."""
        if self.role == "statutory":
            return "statutory"
        return cause(self.tag)


def cause(tag: str) -> str:
    for prefix in PREFIXES:
        if tag.startswith(prefix):
            tag = tag[len(prefix) :]
            break
    for suffix in ("Amount", "Percent"):
        if tag.endswith(suffix):
            tag = tag[: -len(suffix)]
    return tag


@cache
def load_tags(path: Path = TAGS_PATH) -> dict[str, TagRule]:
    with path.open(newline="") as f:
        rows = list(csv.DictReader(f))
    out: dict[str, TagRule] = {}
    for row in rows:
        rule = TagRule(**row)
        if not rule.tag.startswith(PREFIXES):
            raise TaxReconciliationError(f"{rule.tag}: not a tax reconciliation tag")
        if rule.kind not in ("amount", "percent"):
            raise TaxReconciliationError(f"{rule.tag}: kind {rule.kind!r}")
        if rule.balance not in ("debit", "credit"):
            raise TaxReconciliationError(f"{rule.tag}: balance {rule.balance!r}")
        if not rule.balance_from:
            raise TaxReconciliationError(f"{rule.tag}: says nowhere where its balance came from")
        if rule.role not in ROLES and rule.one_off not in ONE_OFF_KINDS:
            raise TaxReconciliationError(f"{rule.tag}: role {rule.role!r}")
        if rule.tag in out:
            raise TaxReconciliationError(f"{rule.tag}: listed twice")
        out[rule.tag] = rule
    return out


@dataclass(frozen=True)
class ReconLine:
    """One line of one 10-K's tax reconciliation for one fiscal year, as filed."""

    tag: str
    unit: str
    value: float  # as filed: a currency amount, or a share of pretax income for a percent
    period_start: date
    period_end: date
    form: str
    accession_no: str
    filed_at: date
    rule: TagRule | None  # None: a tag the table does not list (no sign is guessed)

    @property
    def percent(self) -> bool:
        return self.unit in PERCENT_UNITS


@dataclass(frozen=True)
class FiledTable:
    """The lines one filing gave one fiscal year."""

    period_end: date
    accession_no: str
    form: str
    filed_at: date
    lines: tuple[ReconLine, ...]


def _iter_reconciliation(facts_json: dict[str, Any]) -> Iterable[tuple[str, str, dict]]:
    for tag, concept in facts_json.get("facts", {}).get("us-gaap", {}).items():
        if not tag.startswith(PREFIXES):
            continue
        for unit, rows in concept.get("units", {}).items():
            for row in rows:
                yield tag, unit, row


def filed_tables(facts_json: dict[str, Any], as_of: date) -> dict[date, list[FiledTable]]:
    """Every 10-K's (or 10-K/A's) reconciliation lines for each full fiscal year, filed on or
    before `as_of` (point in time), grouped by the year's end and then by filing, oldest filing
    first. A line for a period that is not a full year (a quarter's rate in a 10-Q, a stub) is
    not read."""
    rules = load_tags()
    grouped: dict[date, dict[str, list[ReconLine]]] = {}
    for tag, unit, row in _iter_reconciliation(facts_json):
        if row.get("form") not in FORMS or not row.get("start"):
            continue
        filed = date.fromisoformat(row["filed"])
        if filed > as_of:
            continue
        start, end = date.fromisoformat(row["start"]), date.fromisoformat(row["end"])
        if not YEAR_DAYS[0] <= (end - start).days <= YEAR_DAYS[1]:
            continue
        line = ReconLine(
            tag=tag,
            unit=unit,
            value=float(row["val"]),
            period_start=start,
            period_end=end,
            form=row["form"],
            accession_no=row["accn"],
            filed_at=filed,
            rule=rules.get(tag),
        )
        grouped.setdefault(end, {}).setdefault(line.accession_no, []).append(line)
    out: dict[date, list[FiledTable]] = {}
    for end, by_filing in sorted(grouped.items()):
        tables = [
            FiledTable(
                end,
                accession,
                lines[0].form,
                min(x.filed_at for x in lines),
                tuple(sorted(lines, key=lambda x: (x.tag, x.unit))),
            )
            for accession, lines in by_filing.items()
        ]
        out[end] = sorted(tables, key=lambda t: (t.filed_at, t.accession_no))
    return out


def company_facts_document(cik: str, client: "EdgarClient | None" = None) -> dict[str, Any]:
    """A company's company facts document as Warren's ingest reads it: from the EDGAR cache (a
    download only when it is missing), with a linked successor's filings merged in (#573). The
    cut by date is `filed_tables`' job."""
    from domains.fundamentals.edgar_client import EdgarClient, pad_cik
    from domains.fundamentals.ingest import IngestResult, merge_company_facts
    from domains.fundamentals.universe import load_universe

    client = client or EdgarClient()
    document = client.get_company_facts(cik)
    for company in load_universe():
        if company.cik is None or pad_cik(company.cik) != pad_cik(cik):
            continue
        if company.successor_linked and company.successor_cik and company.history_ends:
            successor = client.get_company_facts(company.successor_cik)
            scratch = IngestResult(ticker=company.ticker, cik=pad_cik(cik))
            document = merge_company_facts(document, successor, company.history_ends, scratch)
    return document
