"""Which of a company's filings on one day came later (backlog #714 item 2, #719 item 1).

EDGAR's filing date carries no time, and accession numbers come from the filer agent's sequence,
not the SEC's clock, so filings made on one day are not ordered (#711), with one exception: an
amendment is always filed after the filing it amends (Exchange Act Rule 12b-15). The revenue-parts
store (`revenue_parts`) and the facts store (`facts`) both order a day by this one rule; each says
what a filing's own period is, because the two stores date their rows differently.
"""

from collections import defaultdict
from collections.abc import Hashable, Iterable
from dataclasses import dataclass
from datetime import date

AMENDS = {"10-K/A": "10-K", "10-Q/A": "10-Q"}


@dataclass(frozen=True)
class Filing:
    accession_no: str
    cik: str
    form: str
    filed_at: date | str
    # the period the filing reports on, as its store knows it; None when not known, and then the
    # filing is never ordered against another
    own: Hashable | None


def later_same_day(filings: Iterable[Filing]) -> set[str]:
    """The accession numbers of amendments filed the same day as the one original they amend.

    A filing date is ordered when it holds exactly one original (10-K or 10-Q) and every other
    filing that day amends it: the same CIK, the same form once amended, and the same own period
    (not None). Any other mix stays one unordered group, and the result holds none of its
    filings; two amendments of one original are both in the result, unordered between them. A
    filing the caller does not pass (a 10-K/A with no stored row) is not seen and does not stop
    the order. Each accession is counted once, whatever number of times it is passed."""
    by_day: dict[date | str, dict[str, Filing]] = defaultdict(dict)
    for f in filings:
        by_day[f.filed_at].setdefault(f.accession_no, f)
    later: set[str] = set()
    for day in by_day.values():
        originals = [f for f in day.values() if f.form not in AMENDS]
        if len(day) < 2 or len(originals) != 1:
            continue
        (original,) = originals
        others = [f for f in day.values() if f is not original]
        if original.own is not None and all(
            AMENDS[f.form] == original.form and f.own == original.own and f.cik == original.cik
            for f in others
        ):
            later |= {f.accession_no for f in others}
    return later
