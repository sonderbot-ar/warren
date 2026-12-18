"""Ingestion: flatten EDGAR company facts into financial_facts, keeping every filing's version.

Fiscal labels come from the company's own filing calendar, not from the JSON's fy/fp, because
those describe the *filing*: a prior-year comparative in the FY2024 10-K carries fy=2024.
"""

import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from domains.fundamentals.concepts import (
    ConceptRow,
    concept_map_sha256,
    load_concept_map,
    sync_concepts,
)
from domains.fundamentals.edgar_client import (
    EdgarClient,
    EdgarError,
    is_financial_sic,
    parse_company,
)
from domains.fundamentals.facts import UnlabelledFiling, filings_without_label

FORMS = {"10-K", "10-Q", "10-K/A", "10-Q/A"}
FP_TO_QUARTER = {"Q1": 1, "Q2": 2, "Q3": 3, "FY": 4}

# Duration lengths in days (end - start) for 52/53-week and calendar fiscal years.
MONTHS_BY_DAYS = [
    (range(84, 99), 3),
    (range(175, 191), 6),
    (range(266, 283), 9),
    (range(357, 379), 12),
]
# Which YTD label a duration gets, keyed by (months, quarter its end falls in).
DURATION_LABELS = {(6, 2): "H1", (9, 3): "M9", (12, 4): "FY"}

SAME_END_TOLERANCE_DAYS = 7  # 52/53-week years move period ends by a few days
CROWDED_OPENING_CONCEPTS = 2  # more mapped balances than this on one opening date warn (#671, #675)
# ... and only when the day before holds fewer than this share of the date's tags (#675)
CROWDED_OPENING_SHARE = 0.5
YEAR_DRIFT_TOLERANCE_DAYS = 10  # when placing a period a whole number of years before/after


@dataclass(frozen=True)
class CalendarEntry:
    end: date
    fiscal_year: int
    quarter: int  # 1-4; 4 is the fiscal year end


@dataclass(frozen=True)
class LabelCollision:
    """One fiscal label given to periods with different ends (backlog #310)."""

    fiscal_year: int
    fiscal_period: str
    kind: str  # "duration" or "instant"
    ends: tuple[str, ...]  # ISO period ends, oldest first

    def __str__(self) -> str:
        return f"{self.fiscal_period}{self.fiscal_year} {self.kind}: {', '.join(self.ends)}"


@dataclass(frozen=True)
class YearBreak:
    """Two fiscal year ends one year apart whose labels are not consecutive (backlog #310)."""

    older_end: date
    older_year: int
    newer_end: date
    newer_year: int

    def __str__(self) -> str:
        return f"FY{self.older_year} ({self.older_end}) then FY{self.newer_year} ({self.newer_end})"


@dataclass(frozen=True)
class Renumbered:
    """A filing-calendar entry whose fiscal year `_continuous_year_numbers` moved (#306, #310)."""

    end: date
    filed_label: str  # as the filings number it, e.g. "FY2013" or "FY2013Q3"
    label: str  # Warren's, e.g. "FY2014"

    def __str__(self) -> str:
        return f"{self.end} {self.filed_label} -> {self.label}"


@dataclass(frozen=True)
class FilingLabel:
    """A filing's own period: the SEC's fy/fp for it beside Warren's label (backlog #310)."""

    accession_no: str
    form: str
    filed_at: str
    period_end: date | None  # None when the filing has no us-gaap facts
    filed_fiscal_year: int | None
    filed_fiscal_period: str | None  # Q1-Q3 or FY, as the SEC's fp
    fiscal_year: int | None
    fiscal_period: str | None


@dataclass
class IngestResult:
    ticker: str
    cik: str
    facts_seen: int = 0
    facts_kept: int = 0
    facts_new: int = 0
    calendar_entries: int = 0
    unlabelled: int = 0  # stored, but no fiscal period could be assigned
    opening_balances: int = 0  # of those, balances dated the day after a period end (#462)
    opening_concepts: dict[str, set[str]] = field(default_factory=dict)  # by date (#671)
    instant_concepts: dict[str, set[str]] = field(default_factory=dict)  # every date (#675)
    renumbered: list[Renumbered] = field(default_factory=list)  # backlog #306, by name in #310
    filing_labels: list[FilingLabel] = field(default_factory=list)  # backlog #310
    label_collisions: list[LabelCollision] = field(default_factory=list)  # backlog #310
    year_breaks: list[YearBreak] = field(default_factory=list)  # backlog #310
    skipped: Counter = field(default_factory=Counter)
    # stored facts whose filing this ingest no longer labels (backlog #765 item 2)
    filings_without_label: list[UnlabelledFiling] = field(default_factory=list)


# -- filing calendar -------------------------------------------------------------------------


def _iter_facts(facts_json: dict[str, Any]):
    """Yield (taxonomy, tag, unit, fact) for every fact in a companyfacts document."""
    for taxonomy, concepts in facts_json.get("facts", {}).items():
        for tag, concept in concepts.items():
            for unit, rows in concept.get("units", {}).items():
                for row in rows:
                    yield taxonomy, tag, unit, row


def build_filing_calendar(facts_json: dict[str, Any]) -> list[CalendarEntry]:
    """Label each 10-K/10-Q's own period end with the filing's fy/fp.

    A filing's own period is the end date most of its facts share (comparatives are a minority).
    When filings disagree about an end date, the majority label wins. A company that changed
    how it numbers its fiscal years is renumbered to its newer numbering (backlog #306).
    """
    return _continuous_year_numbers(_raw_calendar(facts_json))


def _raw_calendar(facts_json: dict[str, Any]) -> list[CalendarEntry]:
    """The calendar exactly as the filings number it."""
    votes: dict[date, Counter] = defaultdict(Counter)
    for primary_end, fy, fp in _primary_periods(facts_json).values():
        votes[primary_end][(fy, FP_TO_QUARTER[fp])] += 1

    entries = []
    for end, counter in sorted(votes.items()):
        (fy, quarter), _ = counter.most_common(1)[0]
        entries.append(CalendarEntry(end=end, fiscal_year=fy, quarter=quarter))
    return entries


def _one_year_apart(older: CalendarEntry, newer: CalendarEntry) -> bool:
    return abs((newer.end - older.end).days - 365.25) <= YEAR_DRIFT_TOLERANCE_DAYS


def _continuous_year_numbers(entries: list[CalendarEntry]) -> list[CalendarEntry]:
    """Renumber older fiscal years when a company changed how it numbers them.

    Two fiscal year ends one year apart must carry consecutive fiscal years. When they don't
    (Walmart's filings named the year ending January 2014 fy=2013 and the next one fy=2015,
    because it switched from the year a fiscal year starts in to the year it ends in), the
    newer filings' numbering wins and every entry up to the older year end is shifted to meet
    it. The shift chains through newer shifts and can be up or down by any number of years.

    - The newer numbering must hold for at least two consecutive year ends (the newer year end
      and the one after it, one year apart and consecutive once renumbered); otherwise the
      break is left as filed, so one wrong `fy` in the newest 10-K cannot renumber a whole
      history. A wrong `fy` in an older 10-K is renumbered to fit its neighbours, and the
      years before it are compared with that corrected number, so they keep theirs.
    - Across year ends further apart (a gap in the calendar, or a change of year end) the
      shift carries on unchanged, since nothing there says the numbering changed.
    - An entry takes the shift of the first year end on or after its own end (within
      SAME_END_TOLERANCE_DAYS); entries after the newest year end never move.
    - Only quarter-4 entries (a filing's own fiscal year end) define year ends.

    Only labels move; no value or date changes.
    """
    year_ends = [e for e in entries if e.quarter == 4]
    shifts: dict[date, int] = {}  # year end -> how many years its fiscal year moves
    shift = 0
    for i in range(len(year_ends) - 2, -1, -1):
        older, newer = year_ends[i], year_ends[i + 1]
        after = year_ends[i + 2] if i + 2 < len(year_ends) else None
        newer_number = newer.fiscal_year + shifts.get(newer.end, 0)
        newer_holds = (
            after is not None
            and _one_year_apart(newer, after)
            and after.fiscal_year + shifts.get(after.end, 0) == newer_number + 1
        )
        if _one_year_apart(older, newer) and newer_holds:
            shift = newer_number - 1 - older.fiscal_year
        shifts[older.end] = shift
    if not any(shifts.values()):
        return entries

    def shift_for(end: date) -> int:
        for year_end in year_ends:
            if year_end.end >= end - timedelta(days=SAME_END_TOLERANCE_DAYS):
                return shifts.get(year_end.end, 0)
        return 0

    return [
        CalendarEntry(end=e.end, fiscal_year=e.fiscal_year + shift_for(e.end), quarter=e.quarter)
        for e in entries
    ]


def label_collisions(rows: list[tuple]) -> list[LabelCollision]:
    """Labels that name more than one period among `extract_facts` rows.

    Rows are grouped by (fiscal year, fiscal period, duration or instant); a group whose period
    ends lie more than SAME_END_TOLERANCE_DAYS apart is a collision. Cover-page (`dei`) facts
    are left out: they are dated near the filing day and take the filing's own label by design.
    """
    ends: dict[tuple[int, str, str], set[str]] = defaultdict(set)
    for row in rows:
        _cik, concept, start, end, fy, fp = row[:6]
        if fy is None or concept.startswith("dei:"):
            continue
        ends[(fy, fp, "instant" if start is None else "duration")].add(end)
    found = []
    for (fy, fp, kind), group in sorted(ends.items()):
        dates = sorted(date.fromisoformat(e) for e in group)
        if (dates[-1] - dates[0]).days > SAME_END_TOLERANCE_DAYS:
            found.append(LabelCollision(fy, fp, kind, tuple(d.isoformat() for d in dates)))
    return found


def year_breaks(calendar: list[CalendarEntry]) -> list[YearBreak]:
    """Consecutive fiscal year ends one year apart whose fiscal years are not consecutive.

    A year left without a label (Apple had no FY2008 before backlog #310) or a renumbering
    `_continuous_year_numbers` declined shows here.
    """
    year_ends = [e for e in calendar if e.quarter == 4]
    return [
        YearBreak(older.end, older.fiscal_year, newer.end, newer.fiscal_year)
        for older, newer in zip(year_ends, year_ends[1:], strict=False)
        if _one_year_apart(older, newer) and newer.fiscal_year != older.fiscal_year + 1
    ]


def _label(fiscal_year: int, quarter: int) -> str:
    return f"FY{fiscal_year}" if quarter == 4 else f"FY{fiscal_year}Q{quarter}"


def renumbered_entries(facts_json: dict[str, Any]) -> list[Renumbered]:
    """The filing-calendar entries `_continuous_year_numbers` renumbered (none for most)."""
    raw = _raw_calendar(facts_json)
    return [
        Renumbered(a.end, _label(a.fiscal_year, a.quarter), _label(b.fiscal_year, b.quarter))
        for a, b in zip(raw, _continuous_year_numbers(raw), strict=True)
        if a != b
    ]


def filing_labels(facts_json: dict[str, Any], calendar: list[CalendarEntry]) -> list[FilingLabel]:
    """One row per 10-K, 10-Q or amendment: its own period, the SEC's fy/fp, Warren's label.

    fy/fp are the filing's first fact's that carries them (they describe the filing, so all its
    facts share them). A filing with no us-gaap facts (a cover-only 10-Q/A) has no own period.
    """
    primary = _primary_periods(facts_json)
    seen: dict[str, dict[str, Any]] = {}
    for _taxonomy, _tag, _unit, row in _iter_facts(facts_json):
        if row.get("form") not in FORMS:
            continue
        info = seen.setdefault(row["accn"], {"form": row["form"], "filed": row["filed"]})
        if "fy" not in info and row.get("fy") and row.get("fp") in FP_TO_QUARTER:
            info["fy"], info["fp"] = row["fy"], row["fp"]
    labels = []
    for accn, info in sorted(seen.items(), key=lambda kv: (kv[1]["filed"], kv[0])):
        end = primary[accn][0] if accn in primary else None
        placed = place_period_end(calendar, end) if end is not None else None
        fiscal_year, fiscal_period = (None, None)
        if placed is not None:
            fiscal_year, fiscal_period = placed[0], "FY" if placed[1] == 4 else f"Q{placed[1]}"
        labels.append(
            FilingLabel(
                accn,
                info["form"],
                info["filed"],
                end,
                info.get("fy"),
                info.get("fp"),
                fiscal_year,
                fiscal_period,
            )  # fmt: skip
        )
    return labels


def filing_periods(
    facts_json: dict[str, Any], calendar: list[CalendarEntry]
) -> dict[str, tuple[int, int]]:
    """accession -> (fiscal_year, quarter) of the filing's own period, placed in the calendar."""
    placed = {
        accn: place_period_end(calendar, primary_end)
        for accn, (primary_end, _fy, _fp) in _primary_periods(facts_json).items()
    }
    return {accn: p for accn, p in placed.items() if p is not None}


# How many months a filing's own period can span, by form: a 10-K's year, a 10-Q's quarter or
# its year to date (backlog #310). Lengths in days come from MONTHS_BY_DAYS, as for labels.
OWN_PERIOD_MONTHS = {"10-K": {12}, "10-Q": {3, 6, 9}}


def _own_length(form: str, start: str | None, end: str) -> bool:
    """True when a duration fact has the length of its filing's own period."""
    if start is None:
        return False
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days
    months = next((m for span, m in MONTHS_BY_DAYS if days in span), None)
    return months in OWN_PERIOD_MONTHS[form.removesuffix("/A")]


def _primary_periods(facts_json: dict[str, Any]) -> dict[str, tuple[date, int, str]]:
    """accession -> (its own period end, the filing's fy, the filing's fp).

    A filing's own period is the latest end among its duration facts of the form's length (a
    year for a 10-K; a quarter, half or nine months for a 10-Q) that end by its filing date:
    comparatives always end earlier. Counting which end most facts share instead put three
    10-Ks a year or two early, because their comparatives outnumbered their own year (Apple's
    fiscal 2009 10-K and its amendment, Caterpillar's 2009 10-K; backlog #310). A filing with
    no such duration falls back to that majority end.
    """
    ends_by_accession: dict[str, Counter] = defaultdict(Counter)
    own_ends: dict[str, set[str]] = defaultdict(set)
    label_by_accession: dict[str, tuple[int, str]] = {}
    for taxonomy, _tag, _unit, row in _iter_facts(facts_json):
        if taxonomy != "us-gaap" or row.get("form") not in FORMS:
            continue
        if not row.get("fy") or row.get("fp") not in FP_TO_QUARTER:
            continue
        ends_by_accession[row["accn"]][row["end"]] += 1
        label_by_accession.setdefault(row["accn"], (row["fy"], row["fp"]))
        if row["end"] <= row["filed"] and _own_length(row["form"], row.get("start"), row["end"]):
            own_ends[row["accn"]].add(row["end"])

    periods = {}
    for accn, ends in ends_by_accession.items():
        if own_ends[accn]:
            primary_end = max(own_ends[accn])
        else:
            top = max(ends.values())
            primary_end = max(end for end, n in ends.items() if n == top)
        periods[accn] = (date.fromisoformat(primary_end), *label_by_accession[accn])
    return periods


def place_period_end(calendar: list[CalendarEntry], end: date) -> tuple[int, int] | None:
    """(fiscal_year, quarter) for a period end, or None if it can't be placed.

    An end within a few days of a calendar entry takes its label. Otherwise it is placed a whole
    number of years before or after the closest entry with a matching day of year.
    """
    best = None
    for entry in calendar:
        delta = (entry.end - end).days
        if abs(delta) <= SAME_END_TOLERANCE_DAYS:
            return entry.fiscal_year, entry.quarter
        years = round(delta / 365.25)
        drift = abs(delta - years * 365.25)
        if years != 0 and drift <= YEAR_DRIFT_TOLERANCE_DAYS:
            if best is None or (drift, abs(years)) < best[0]:
                best = ((drift, abs(years)), (entry.fiscal_year - years, entry.quarter))
    return best[1] if best else None


def is_opening_balance(calendar: list[CalendarEntry], end: date) -> bool:
    """A balance dated the first of a month whose day before is one of the company's own period
    ends that falls on a month's last day (backlog #462).

    That is an opening balance, not a period end: the day a new standard took effect (ASC 842
    leases on 2019-01-01, ASC 606 revenue on 2018-01-01, ASC 326 credit losses on 2020-01-01),
    which a 10-Q shows beside the year end it follows. Placed by the tolerance below it would sit
    under the year that ended the day before, a balance that year's balance sheet never had.

    Both dates must match the calendar exactly, not within the tolerance. A date that is itself
    in the calendar is a period end, whatever its day (J&J's FY2011 ended 2012-01-01, Apple's Q2
    FY2017 on 2017-04-01). A 52/53-week filer that adopts a standard the day after an end that
    is not a month's last day (J&J on 2018-12-31, Apple on 2019-09-29) is not caught; no mapped
    tag has such a balance today (backlog #462, design doc).
    """
    if end.day != 1 or any(entry.end == end for entry in calendar):
        return False
    day_before = end - timedelta(days=1)
    return any(entry.end == day_before for entry in calendar)


@dataclass(frozen=True)
class CrowdedOpening:
    """A date read as an opening date that looks like a whole balance sheet (#671, #675)."""

    end: date
    concepts: int
    day_before: int  # mapped tags on the period end the day before

    def __str__(self) -> str:
        return (
            f"{self.end} holds {self.concepts} mapped balances read as opening balances, but the "
            f"day before, a period end in the filing calendar, holds only {self.day_before}: "
            f"is {self.end} a period end recorded a day early?"
        )


def crowded_openings(
    result: IngestResult,
    limit: int = CROWDED_OPENING_CONCEPTS,
    share: float = CROWDED_OPENING_SHARE,
) -> list[CrowdedOpening]:
    """Opening dates that look like a whole balance sheet, oldest first (#671, #675).

    `is_opening_balance` trusts the filing calendar: a balance dated the first of a month whose
    day before is an own end is left unlabelled. If a filer's first-of-month period end X were
    recorded in the calendar a day early (X-1, the filing's own end voted wrong) while X itself
    is missing, that period's whole balance sheet would be left unlabelled this way.

    A date is named when it holds more than `limit` mapped tags and the day before holds fewer
    than `share` times as many. On a real adoption day the day before is a year end holding the
    whole balance sheet, and the transition table restates part of it (CAT's ASC 606 day: 13
    us-gaap tags, 160 the day before), so it stays quiet however many lines it tags. In the
    failure the day before is a date no filing reports on (0 mapped tags on each of the 21
    first-of-month ends moved a day early). A warning, not a failure: the rows are stored
    either way."""
    crowded = []
    for end, tags in sorted(result.opening_concepts.items()):
        before = (date.fromisoformat(end) - timedelta(days=1)).isoformat()
        day_before = len(result.instant_concepts.get(before, ()))
        if len(tags) > limit and day_before < share * len(tags):
            crowded.append(CrowdedOpening(date.fromisoformat(end), len(tags), day_before))
    return crowded


def label_fact(
    calendar: list[CalendarEntry], start: str | None, end: str
) -> tuple[int | None, str | None, str | None]:
    """(fiscal_year, fiscal_period, skip_reason). skip_reason is set when the fact isn't stored.

    An opening balance (`is_opening_balance`) is stored without a label, so no read takes it for
    the period that ended the day before."""
    placed = place_period_end(calendar, date.fromisoformat(end))
    if start is None:
        if is_opening_balance(calendar, date.fromisoformat(end)):
            return None, None, None
        if placed is None:
            return None, None, None
        fy, quarter = placed
        return fy, ("FY" if quarter == 4 else f"Q{quarter}"), None

    days = (date.fromisoformat(end) - date.fromisoformat(start)).days
    months = next((m for span, m in MONTHS_BY_DAYS if days in span), None)
    if months is None:
        return None, None, "odd_duration"
    if placed is None:
        return None, None, None
    fy, quarter = placed
    if months == 3:
        return fy, f"Q{quarter}", None
    label = DURATION_LABELS.get((months, quarter))
    if label is None:
        return None, None, "non_ytd_duration"  # e.g. trailing twelve months ending in Q2
    return fy, label, None


def label_cover_fact(
    filing_period: tuple[int, int] | None,
) -> tuple[int | None, str | None, str | None]:
    """Label a cover-page fact with its filing's own (fiscal_year, quarter)."""
    if filing_period is None:
        return None, None, None
    fy, quarter = filing_period
    return fy, ("FY" if quarter == 4 else f"Q{quarter}"), None


# -- ingestion -------------------------------------------------------------------------------

UPSERT_COMPANY = """
INSERT INTO companies (cik, ticker, name, sic, fiscal_year_end, aliases_json)
VALUES (:cik, :ticker, :name, :sic, :fiscal_year_end, :aliases_json)
ON CONFLICT (cik) DO UPDATE SET
    ticker = excluded.ticker, name = excluded.name, sic = excluded.sic,
    fiscal_year_end = excluded.fiscal_year_end, aliases_json = excluded.aliases_json,
    updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
"""

# Stored values never change on re-ingest; only labels can (if the filing calendar improved).
UPSERT_FACT = """
INSERT INTO financial_facts
    (cik, xbrl_concept, period_start, period_end, fiscal_year, fiscal_period,
     value, unit, form, accession_no, filed_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (cik, xbrl_concept, unit, COALESCE(period_start, ''), period_end, accession_no)
DO UPDATE SET fiscal_year = excluded.fiscal_year, fiscal_period = excluded.fiscal_period
"""


INSERT_FILING_LABEL = """
INSERT INTO filing_labels (cik, accession_no, form, filed_at, period_end, filed_fiscal_year,
                           filed_fiscal_period, fiscal_year, fiscal_period)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

INSERT_RUN = """
INSERT INTO ingest_runs (cik, companyfacts_sha256, companyfacts_fetched_at, concept_map_sha256,
                         facts_kept, facts_new)
VALUES (?, ?, ?, ?, ?, ?)
"""


def extract_facts(
    cik: str, facts_json: dict[str, Any], concepts: list[ConceptRow], result: IngestResult
) -> list[tuple]:
    """Rows for financial_facts: mapped concepts only, every filing's version, labelled."""
    by_tag = {(c.taxonomy, c.tag): c for c in concepts}
    calendar = build_filing_calendar(facts_json)
    own_period = filing_periods(facts_json, calendar)
    result.calendar_entries = len(calendar)
    result.renumbered = renumbered_entries(facts_json)
    result.filing_labels = filing_labels(facts_json, calendar)
    result.year_breaks = year_breaks(calendar)

    rows: dict[tuple, tuple] = {}
    for taxonomy, tag, unit, fact in _iter_facts(facts_json):
        concept = by_tag.get((taxonomy, tag))
        if concept is None:
            continue
        result.facts_seen += 1
        if not concept.applies_to(result.ticker):
            result.skipped["company_scope"] += 1  # a tag mapped for other companies only (#341)
            continue
        if fact.get("form") not in FORMS:
            result.skipped["form"] += 1
            continue
        if unit != concept.unit:
            result.skipped["unit"] += 1
            continue
        if fact["end"] > fact["filed"]:
            result.skipped["future_period"] += 1  # a period can't end after its filing: data error
            continue
        start = fact.get("start")
        if (start is None) != (concept.period_type == "instant"):
            result.skipped["period_type"] += 1
            continue
        if taxonomy == "dei":
            # cover-page facts are dated near the filing date, not at a period end: they take the
            # fiscal period of the filing they appear in
            fy, fp, reason = label_cover_fact(own_period.get(fact["accn"]))
        else:
            fy, fp, reason = label_fact(calendar, start, fact["end"])
            if start is None:
                result.instant_concepts.setdefault(fact["end"], set()).add(concept.xbrl_concept)
            if start is None and is_opening_balance(calendar, date.fromisoformat(fact["end"])):
                result.opening_balances += 1
                result.opening_concepts.setdefault(fact["end"], set()).add(concept.xbrl_concept)
        if reason:
            result.skipped[reason] += 1
            continue
        if fy is None:
            result.unlabelled += 1  # still stored, e.g. a mid-quarter date
        key = (concept.xbrl_concept, unit, start or "", fact["end"], fact["accn"])
        row = (
            cik, concept.xbrl_concept, start, fact["end"], fy, fp,
            float(fact["val"]), unit, fact["form"], fact["accn"], fact["filed"],
        )  # fmt: skip
        if key in rows and rows[key][6] != row[6]:
            result.skipped["conflicting_duplicate"] += 1  # same filing, two values: keep the first
            continue
        rows.setdefault(key, row)
    result.label_collisions = label_collisions(list(rows.values()))
    return list(rows.values())


def merge_company_facts(
    predecessor: dict[str, Any], successor: dict[str, Any], since: date, result: IngestResult
) -> dict[str, Any]:
    """One companyfacts document for a company whose filings moved to a successor CIK (backlog
    #573): the predecessor's facts filed before `since` (its `history_ends`), then the
    successor's 10-Q and 10-K facts filed on or after it. From `since` on only the successor
    speaks, so a later filing of the predecessor's own (it may keep filing for its registered
    debt, Rule 12g-3) can't put a second value on a period; such facts are counted in
    `result.skipped["predecessor_after_cut"]`. A filing in both (a joint one) is the same
    accession, kept once by `extract_facts`. The documents are not changed."""
    cut = since.isoformat()
    merged: dict[str, Any] = {k: v for k, v in predecessor.items() if k != "facts"}
    facts: dict[str, dict[str, Any]] = {}

    def add(taxonomy: str, tag: str, unit: str, row: dict[str, Any]) -> None:
        concept = facts.setdefault(taxonomy, {}).setdefault(tag, {"units": {}})
        concept["units"].setdefault(unit, []).append(row)

    for taxonomy, tag, unit, row in _iter_facts(predecessor):
        if row.get("form") in FORMS and row["filed"] >= cut:
            result.skipped["predecessor_after_cut"] += 1
            continue
        add(taxonomy, tag, unit, row)
    for taxonomy, tag, unit, row in _iter_facts(successor):
        if row.get("form") in FORMS and row["filed"] >= cut:
            add(taxonomy, tag, unit, row)
    merged["facts"] = facts
    return merged


def ingest_company(
    conn: sqlite3.Connection,
    ticker: str,
    client: EdgarClient | None = None,
    cik: str | None = None,
    refresh: bool = False,
    allow_financial: bool = False,
    successor_cik: str | None = None,
    successor_since: date | None = None,
) -> IngestResult:
    """Load one company's facts. Re-running adds nothing new unless EDGAR has new filings.

    With `successor_cik` (and `successor_since`, the predecessor's `history_ends`), the
    successor's 10-Q and 10-K facts are read into this CIK's history (backlog #573): one filing
    calendar, every fact with its own accession and filing date, so queries stay point-in-time."""
    if (successor_cik is None) != (successor_since is None):
        raise ValueError("successor_cik and successor_since go together")
    client = client or EdgarClient()
    cik = cik or client.lookup_cik(ticker, refresh=refresh)
    company = parse_company(client.get_submissions(cik, refresh=refresh), ticker)
    if is_financial_sic(company["sic"]) and not allow_financial:
        raise EdgarError(
            f"{ticker} has SIC {company['sic']} (finance, insurance or real estate), which is "
            "outside the Phase 1 universe."
        )
    facts_json = client.get_company_facts(cik, refresh=refresh)
    fetched_at = client.company_facts_fetched_at(cik)

    concepts = load_concept_map()
    sync_concepts(conn, concepts)
    result = IngestResult(ticker=company["ticker"], cik=company["cik"])
    if successor_cik is not None and successor_since is not None:
        successor_json = client.get_company_facts(successor_cik, refresh=refresh)
        facts_json = merge_company_facts(facts_json, successor_json, successor_since, result)
        # the older download, so a stale copy of either document shows (backlog #573)
        times = [fetched_at, client.company_facts_fetched_at(successor_cik)]
        fetched_at = min((t for t in times if t is not None), default=None)
    rows = extract_facts(company["cik"], facts_json, concepts, result)
    result.facts_kept = len(rows)

    with conn:
        conn.execute(UPSERT_COMPANY, {**company, "aliases_json": json.dumps(company["aliases"])})
        before = conn.execute("SELECT COUNT(*) FROM financial_facts").fetchone()[0]
        conn.executemany(UPSERT_FACT, rows)
        after = conn.execute("SELECT COUNT(*) FROM financial_facts").fetchone()[0]
        result.facts_new = after - before
        conn.execute("DELETE FROM filing_labels WHERE cik = ?", (company["cik"],))
        conn.executemany(
            INSERT_FILING_LABEL,
            [
                (
                    company["cik"],
                    f.accession_no,
                    f.form,
                    f.filed_at,
                    f.period_end.isoformat() if f.period_end else None,
                    f.filed_fiscal_year,
                    f.filed_fiscal_period,
                    f.fiscal_year,
                    f.fiscal_period,
                )  # fmt: skip
                for f in result.filing_labels
            ],
        )
        result.filings_without_label = filings_without_label(
            conn, company["cik"], cut=successor_since
        )
        conn.execute(
            INSERT_RUN,
            (
                company["cik"],
                content_sha256(facts_json),
                fetched_at,
                concept_map_sha256(),
                result.facts_kept,
                result.facts_new,
            ),
        )
    return result


def content_sha256(document: dict[str, Any]) -> str:
    """Fingerprint of a JSON document's content, independent of key order and whitespace."""
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()
