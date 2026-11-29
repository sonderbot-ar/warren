"""Figures a 10-K may have filed under the wrong fiscal year (backlog #613 item 1).

Both misdated figures found so far (`domains/analysis/misdated_facts.csv`, backlog #610) have one
shape, an error SEC staff name ("using an incorrect year when tagging comparative prior period
information", data quality reminder of 2022-01-14): a filing's annual figure for year Y is exactly
the figure filed earlier for year Y-1 under the same tag, the filing itself gives Y-1 no equal
figure, and no filing on another year gives Y that figure. A 10-K shows three years of income
statement (Regulation S-X 3-02), so a true figure is usually given again by the next 10-Ks; one
only its own filing gives is the suspect. A filing's year is the fiscal year of its own period
(`filing_labels`, backlog #310: the latest duration of the form's length that ends by its filing
date, placed in the same filing calendar as every fact's `fiscal_year`; backlog #623 item 4), so a
filing whose annual figures are all comparatives (a 10-Q repeating last year's total) is still
the later year's report; only a filing with no placed label falls back to the newest fiscal year
it gives any annual figure for, the old rule kept on purpose for a database ingested before
labels existed (it can still take a filing of comparatives for a copy). An amendment of the
same year's report (a 10-K/A that re-files the 10-K, as P&G's 0000080424-20-000059 and Exxon's
0001193125-11-050134 do) has its 10-K's own period: a copy, not a second source, so it does not
corroborate.

The same column can also land two years off (backlog #623 item 1): Y's figure is exactly the one
filed earlier for Y-2, and the filing gives neither Y-2 nor Y-1 an equal figure (one equal for
Y-1 too is a figure repeated year after year, not a moved column). A 10-K's three years put a
comparative at most two years off (three years of income statement and of cash flows,
Regulation S-X 3-02), so no wider shift is tried. A fact with both shapes is proposed once, at
one year back: there the earlier Y-1 and Y-2 figures were equal too, and the nearer year is where
a reader looks first (a tie-break, not a likelihood).

This module finds that shape in the facts as known on a date and proposes each hit as a
candidate. It never leaves a figure out: only the filing's own text can say the year is wrong,
so a person reads it and, if it names the earlier year, adds a row to the list. A candidate can
appear on one date and go away on a later one, when a later filing gives the year the same
figure.

On the snapshot of nov.27.2026 the shape alone gives 27 hits over the eight companies; 25 are
true repeats of rounded figures (J&J's amortization of 1,200M two years running) or a filing
repeating itself. With the conditions it finds the two listed rows and nothing else on the first
of every month from 2009 to 2026, but the conditions were fitted on those two errors, so that is
in sample by construction: a tripwire, not a measured detector. Two years back, the shape alone
gives 8 hits on that snapshot and none pass the conditions. It misses a misdated figure a
later filing repeats (staff also name "context dates carried over from a prior period's filing"),
a figure moved three years or more, or moved and revised, and quarters and balances.
"""

import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

SHIFTS = (1, 2)  # years back; a 10-K's three-year statements put a comparative at most two off

# Reads every FY figure, a 10-Q's too, though the facts layer leaves those out (backlog #648):
# this scan audits stored rows, and a 10-Q repeating last year's total is a candidate (#623, #655).
QUERY = """
SELECT f.xbrl_concept, f.fiscal_year, f.value, f.accession_no, f.form, f.filed_at,
       c.canonical_name
FROM financial_facts f JOIN concepts c USING (xbrl_concept)
WHERE f.cik = ? AND f.filed_at <= ? AND f.fiscal_period = 'FY' AND f.unit = 'USD'
  AND f.fiscal_year IS NOT NULL AND c.period_type = 'duration'
"""

# each filing's own fiscal year, as placed when it was ingested (backlog #310, #623 item 4)
LABELS = """
SELECT accession_no, fiscal_year FROM filing_labels
WHERE cik = ? AND filed_at <= ? AND fiscal_year IS NOT NULL
"""


@dataclass(frozen=True)
class MisdatingCandidate:
    ticker: str
    canonical_name: str
    xbrl_concept: str
    fiscal_year: int  # Y, the year the filing's dates give the figure
    value: float
    accession_no: str  # the filing that gives Y the figure
    form: str
    filed_at: str
    prior_accession_no: str  # the earliest earlier filing that gave Y-shift the same figure
    prior_filed_at: str
    shift: int = 1  # how many years back the same figure was filed: 1 or 2 (backlog #623)

    @property
    def stated_fiscal_year(self) -> int:
        """The year to look for in the filing's text: the one the same figure was filed for."""
        return self.fiscal_year - self.shift


def misdating_candidates(
    conn: sqlite3.Connection, cik: str, as_of: date | str
) -> list[MisdatingCandidate]:
    """Annual US-dollar flow figures filed on or before `as_of` that have the misdated shape
    (module docstring): one per (item, tag, fiscal year, filing), sorted by item, year and
    filing. Reads every tag of every mapped item, not only the one the selection rule picks."""
    as_of = as_of.isoformat() if isinstance(as_of, date) else as_of
    company = conn.execute("SELECT ticker FROM companies WHERE cik = ?", (cik,)).fetchone()
    ticker = company[0] if company else cik
    rows: dict[tuple, list[sqlite3.Row]] = defaultdict(list)
    newest: dict[str, int] = {}  # a filing's newest annual fiscal year: the fallback
    for row in conn.execute(QUERY, (cik, as_of)):
        rows[(row["canonical_name"], row["xbrl_concept"], row["fiscal_year"])].append(row)
        accession = row["accession_no"]
        newest[accession] = max(newest.get(accession, row["fiscal_year"]), row["fiscal_year"])
    own = dict(conn.execute(LABELS, (cik, as_of)).fetchall())
    # the year a filing reports on: its own period's, else the guess (module docstring)
    report_year = {accession: own.get(accession, year) for accession, year in newest.items()}
    found: dict[tuple, MisdatingCandidate] = {}
    for (name, tag, year), same_year in rows.items():
        for row in same_year:
            if row["value"] == 0:
                continue
            for shift in SHIFTS:
                earlier = _shifted_match(rows, report_year, name, tag, year, row, shift)
                if earlier is None:
                    continue
                found.setdefault(
                    (name, tag, year, row["accession_no"]),
                    MisdatingCandidate(
                        ticker=ticker,
                        canonical_name=name,
                        xbrl_concept=tag,
                        fiscal_year=year,
                        value=row["value"],
                        accession_no=row["accession_no"],
                        form=row["form"],
                        filed_at=row["filed_at"],
                        prior_accession_no=earlier["accession_no"],
                        prior_filed_at=earlier["filed_at"],
                        shift=shift,
                    ),
                )
                break  # one candidate per fact, at the nearer year (module docstring)
    return [found[k] for k in sorted(found)]


def _shifted_match(
    rows: dict, report_year: dict, name: str, tag: str, year: int, row: sqlite3.Row, shift: int
) -> sqlite3.Row | None:
    """The earliest earlier filing that gave year - `shift` the row's figure, when the row has
    the misdated shape at that shift (module docstring); otherwise None."""
    value, accession = row["value"], row["accession_no"]
    target = rows.get((name, tag, year - shift), [])
    earlier = sorted(
        (p for p in target if p["value"] == value and p["filed_at"] < row["filed_at"]),
        key=lambda p: (p["filed_at"], p["accession_no"]),
    )
    if not earlier:
        return None
    # the filing states the figure for the shifted year (or, two years back, for the year
    # between too): a true repeat of a figure, not a column under the wrong year
    for between in range(1, shift + 1):
        if any(
            p["accession_no"] == accession and p["value"] == value
            for p in rows.get((name, tag, year - between), [])
        ):
            return None
    own_report = report_year[accession]
    if any(
        o["accession_no"] != accession
        and o["value"] == value
        and report_year[o["accession_no"]] != own_report
        for o in rows[(name, tag, year)]
    ):
        return None  # a filing on another year gives this year the same figure: corroborated
    return earlier[0]
