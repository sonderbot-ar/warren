"""Revenue by product, segment and region, point in time (backlog #472).

The rows come from the SEC's Financial Statement and Notes data sets (`fsn_client`), stored as
filed in `revenue_part_facts`. Reading them (design: docs/designs/backlog-472-segment-revenue.md):

1. Three axes are shown, each with a kind: segment, product, region. A two-axis row counts on
   the other axis only when one of its axes is ConsolidationItems=OperatingSegments (how most
   filers tag segment revenue since ASU 2023-07) or OperatingSegmentsExcludingIntersegment-
   Elimination (sales to outside customers, Caterpillar); a member filed in several forms is
   read one-axis first, then outside sales, then OperatingSegments (#680 item 6). Every other
   axis or pair is left out, and listed. A segment filed only as two pairs with the regions
   US and NonUs, which split the world in two, is read as their sum (Exxon, #708 item 1), and
   so is a segment filed only as two one-axis members named for it and those halves
   (Exxon's 10-Qs of 2018-2022: UpstreamNonUs and UpstreamUnitedStates, #722 item 4).
2. For each axis and period, the newest filing as of `as_of` that reports any member on it wins,
   and all its members and its total come from that one filing (a recast replaces the split).
3. In that filing, the split's tag is the revenue tag with the most members on the axis (ties:
   the concept map's priority); the axis total is that tag's plain figure in the same filing,
   shown beside the revenue Warren reads for the period.
4. A period's label is Warren's own: the revenue fact of the same length whose period end is
   within 7 days of the FSN date (the SEC rounds it to a month end).
5. Q4, when no filing gives it, is FY − Q1 − Q2 − Q3 per member, from one presentation (#680).
   After a reorganisation a company restates each period the next time it shows it
   (ASC 280-10-50-34): Q1 in next year's first 10-Q, Q2 in the second, the year in the next
   10-K. So a part's change is a new recast unless it is that part's first filing since the
   latest recast (the recast reaching it). A cut-off date is one presentation when every part's
   newest filing on or before it is on or after the latest recast on or before it. The newest
   such cut-off whose four splits share their members (and their tag, or each total is Warren's
   revenue) wins; when it is not the newest filing date, a note names the parts filed again
   after it with another split. Its limit: a second reorganisation first shown in a part's
   first filing since the first one (10-Q or 10-K) is taken as the first reaching that part,
   so those bases can mix; a member below zero is noted, and #685's nine-month check is the
   stronger guard. A part never restated (impracticable, ASC 280-10-50-35) keeps
   the first presentation. When no cut-off works the axis is not derived and a note says why.
   A derived member lists the four values it came from, each with the filing whose figure is
   subtracted (the newest as of the cut-off) and the filing that first gave that split (#682).
   Names that differ only in letter case or a trailing "Member" (`spelling_key`) are one member
   wherever two filings are compared, under the newest filing's spelling, unless a filing gives
   two of them side by side (#727: Exxon's 10-Ks and 10-Qs spell its corporate line three
   ways); a series gives each such member one `series_member` name across its periods.
6. The split: the largest set of members that adds up to the total within rounding.
7. A member equal to the sum of others is a subtotal only when the same sum holds in another
   period the company filed and fails in none (#680 item 3): one period's match can be chance.
8. Each axis and member is compared with the same fiscal period a year earlier, read by these same
   rules as of the same date (#683): the change, growth, contribution to the total's growth and
   share of its change, computed by `financial_math`; a code where a number would mislead.
9. A segment axis that does not add up is checked against the filing's own reconciling items
   (ASC 280-10-50-30; #680 item 6): its one-axis `ConsolidationItems` rows on the split's tag.
   An item repeating the segments' sum or other items' sum, or eliminations already netted out
   of outside-sales members (rule 1), is not matched; the largest set of the rest equal to the
   gap reconciles it. Every axis that does not add up gets `split_reconciled` or
   `split_not_reconciled` with a reason. A derived quarter's match allows four roundings per
   figure, as its total check does, while the roles keep one, so an item is not called a sum by
   chance (#703). Over 20 members or 12 items, no match is tried and the reason says so.
   Each item is compared with the same item a year earlier, by name, as an amount only, and a
   code says when the items close the gap in one of the two years only (#703 item 9).

The arithmetic here is adding and subtracting filed figures, as the facts layer derives its own
Q4 (`facts._derive`); no model or valuation number is computed.
"""

import sqlite3
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from itertools import combinations
from pathlib import Path
from typing import NamedTuple

from domains.analysis import financial_math as fm
from domains.fundamentals.facts import get_facts
from domains.fundamentals.filing_order import Filing, later_same_day
from domains.fundamentals.fsn_client import FSN_DIR, Filtered, read_cached
from domains.fundamentals.period_lengths import LENGTH_NOTE_DAYS
from domains.fundamentals.universe import PHASE1_UNIVERSE, get_universe_company
from shared_kernel.calendar import last_ended_day

EDGAR_ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/"

# FSN short axis name -> (kind, qualified name). FSN trims prefixes and "Statement", "Axis".
AXES = {
    "BusinessSegments": ("segment", "us-gaap:StatementBusinessSegmentsAxis"),
    "ProductOrService": ("product", "srt:ProductOrServiceAxis"),
    "Geographical": ("region", "srt:StatementGeographicalAxis"),
}
OPERATING_SEGMENTS = ("ConsolidationItems", "OperatingSegments")
# a segment's sales to outside customers, the figure that adds up to revenue (#680 item 6)
OUTSIDE_SALES = ("ConsolidationItems", "OperatingSegmentsExcludingIntersegmentElimination")
SEGMENT_SUMS = {OPERATING_SEGMENTS[1], OUTSIDE_SALES[1]}  # not reconciling items
# two region members that together are the whole world by their definitions: srt:NonUsMember
# is every country but the United States (#708 item 1)
REGION_HALVES = ("NonUs", "US")
# the endings a one-axis segment member names a half with, as Exxon's 10-Qs of 2018-2022 file
# them (`UpstreamNonUs`, `ChemicalNonUS`, `UpstreamUnitedStates`); NonUs is checked first,
# since "NonUS" also ends in "US" (#722 item 4)
FLAT_HALF_ENDINGS = (("NonUs", ("NonUs", "NonUS")), ("US", ("UnitedStates", "US")))
LABEL_DAYS = 7  # FSN dates are rounded to the nearest month end
MAX_MEMBERS = 20  # the split search tries every subset: 2^20 sums at most
MAX_ITEMS = 12  # item roles try every subset per item: 12 x 2^11 sums at most (#703 item 5)
DERIVED_PER_FIGURE = 4  # a derived Q4 figure is FY - Q1 - Q2 - Q3: four roundings (#680, #703)
TAG_PRIORITY = {  # concept_map.csv, canonical_name revenue
    "us-gaap:Revenues": 1,
    "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax": 2,
    "us-gaap:SalesRevenueNet": 3,
    "us-gaap:SalesRevenueGoodsNet": 4,
}
PLAIN_HASH = "0x00000000"


class RevenuePartsError(ValueError):
    """A request Warren cannot answer, with a code and params for the app."""

    def __init__(self, code: str, text: str, **params) -> None:
        super().__init__(text)
        self.code = code
        self.params = params


# -- loading ------------------------------------------------------------------------------------


def _iso(yyyymmdd: str) -> str:
    return f"{yyyymmdd[:4]}-{yyyymmdd[4:6]}-{yyyymmdd[6:8]}"


def _decimals(dcml: str) -> int | None:
    return None if dcml in ("", "INF", "32767") else int(dcml)


def load_file(conn: sqlite3.Connection, filtered: Filtered) -> int:
    """Store one filtered FSN file's rows; returns the rows added. A row repeated with another
    `iprx` keeps the lowest; an accession already stored from another file (a month folded into
    its quarter's zip later) is skipped whole. Loading a file twice adds nothing."""
    subs = {s["adsh"]: s for s in filtered.subs}
    segments = {d["dimhash"]: d["segments"] for d in filtered.dims}
    known = {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT DISTINCT accession_no, source_file FROM revenue_part_facts WHERE accession_no "
            f"IN ({','.join('?' * len(subs))})",
            list(subs),
        )
    }
    best: dict[tuple, dict] = {}
    unknown: set[tuple] = set()  # facts whose hash has no DIM row, deduplicated as stored rows
    for n in filtered.nums:
        sub = subs[n["adsh"]]
        if known.get(n["adsh"], filtered.name) != filtered.name:
            continue
        seg = "" if int(n["dimn"]) == 0 else segments.get(n["dimh"])
        if seg is None:
            # a hash with no DIM row: its axes are unknown, so it is counted, not stored (#680)
            unknown.add((n["adsh"], n["tag"], n["ddate"], int(n["qtrs"]), n["dimh"]))
            continue
        key = (n["adsh"], n["tag"], n["ddate"], int(n["qtrs"]), seg)
        if key not in best or int(n["iprx"] or 0) < int(best[key]["iprx"] or 0):
            best[key] = {**n, "segments": seg, "sub": sub}
    skips: dict[tuple, int] = defaultdict(int)
    for adsh, _tag, ddate, qtrs, _hash in unknown:
        skips[(adsh, ddate, qtrs)] += 1
    rows = [
        (
            str(int(r["sub"]["cik"])).zfill(10),
            r["adsh"],
            r["sub"]["form"],
            _iso(r["sub"]["filed"]),
            f"us-gaap:{r['tag']}",
            _iso(r["ddate"]),
            int(r["qtrs"]),
            r["segments"],
            int(r["dimn"]),
            float(r["value"]),
            _decimals(r["dcml"]),
            filtered.name,
        )
        for r in best.values()
    ]
    conn.execute(
        "INSERT OR REPLACE INTO revenue_part_files (name, url, sha256, size, fetched_at, rows) "
        "VALUES (?, ?, ?, ?, ?, COALESCE((SELECT rows FROM revenue_part_files WHERE name = ?), 0))",
        (
            filtered.name,
            filtered.url,
            filtered.sha256,
            filtered.size,
            filtered.fetched_at,
            filtered.name,
        ),
    )
    before = conn.total_changes
    conn.executemany(
        "INSERT OR IGNORE INTO revenue_part_facts (cik, accession_no, form, filed_at, "
        "xbrl_concept, period_end, quarters, segments, dimensions, value, decimals, source_file) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    added = conn.total_changes - before
    conn.execute("DELETE FROM revenue_part_skips WHERE source_file = ?", (filtered.name,))
    conn.executemany(
        "INSERT INTO revenue_part_skips (source_file, cik, accession_no, filed_at, period_end, "
        "quarters, reason, rows) VALUES (?, ?, ?, ?, ?, ?, 'unknown_dimensions', ?)",
        [
            (
                filtered.name,
                str(int(subs[adsh]["cik"])).zfill(10),
                adsh,
                _iso(subs[adsh]["filed"]),
                _iso(ddate),
                qtrs,
                count,
            )
            for (adsh, ddate, qtrs), count in sorted(skips.items())
        ],
    )
    conn.execute(
        "UPDATE revenue_part_files SET rows = rows + ? WHERE name = ?", (added, filtered.name)
    )
    _store_filings(conn, filtered, known, owned={r["adsh"] for r in best.values()})
    conn.commit()
    return added


def _sub_row(sub: dict, source_file: str) -> tuple | None:
    """A `revenue_part_filings` row from an FSN `sub`, or None when its period is unreadable."""
    period = sub.get("period") or ""
    if not (len(period) == 8 and period.isdigit()):
        return None
    fy = sub.get("fy") or ""
    return (
        sub["adsh"],
        str(int(sub["cik"])).zfill(10),
        sub["form"],
        _iso(sub["filed"]),
        _iso(period),
        int(fy) if fy.isdigit() else None,
        sub.get("fp") or None,
        source_file,
    )


def _store_filings(
    conn: sqlite3.Connection, filtered: Filtered, known: dict[str, str], owned: set[str]
) -> None:
    """Each `sub`'s own period (#719 item 2). A filing whose facts another file holds is left to
    that file; the file that holds a filing's facts writes its row over any other; a filing with
    no facts anywhere keeps the first file's row. The SEC states one `sub` per filing, so every
    copy carries the same fields; the rule only fixes which file is named."""
    replace_rows: list[tuple] = []
    ignore_rows: list[tuple] = []
    for sub in filtered.subs:
        if known.get(sub["adsh"], filtered.name) != filtered.name:
            continue
        row = _sub_row(sub, filtered.name)
        if row is not None:
            (replace_rows if sub["adsh"] in owned else ignore_rows).append(row)
    sql = (
        "INTO revenue_part_filings (accession_no, cik, form, filed_at, period, fy, fp, "
        "source_file) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
    )
    conn.executemany("INSERT OR REPLACE " + sql, replace_rows)
    conn.executemany("INSERT OR IGNORE " + sql, ignore_rows)


def backfill_filings(conn: sqlite3.Connection, cache_dir: Path = FSN_DIR) -> list[str]:
    """Store the filings of every file already loaded, from its cached copy (no download).
    Returns the names of loaded files with no cached copy, which are left as they are."""
    missing = []
    names = [r[0] for r in conn.execute("SELECT name FROM revenue_part_files ORDER BY name")]
    for name in names:
        filtered = read_cached(name, cache_dir)
        if filtered is None:
            missing.append(name)
            continue
        if not filtered.subs:
            continue
        subs = [s["adsh"] for s in filtered.subs]
        known = dict(
            conn.execute(
                "SELECT DISTINCT accession_no, source_file FROM revenue_part_facts "
                f"WHERE accession_no IN ({','.join('?' * len(subs))})",
                subs,
            ).fetchall()
        )
        owned = {a for a, f in known.items() if f == name}
        _store_filings(conn, filtered, known, owned)
    conn.commit()
    return missing


def period_checks(conn: sqlite3.Connection) -> dict[str, list[dict]]:
    """An audit of the stored filings' SEC periods (#719 item 2), never an analysis input: every
    filing whose SEC period differs from the latest `period_end` among its revenue rows
    (`differs`), every filing with rows and no stored period (`missing`), and every stored
    period that is not a month end (`not_month_end`; the facts' `period_end` always is, so one
    would never equal it)."""
    latest = conn.execute(
        "SELECT f.cik, f.accession_no, f.form, f.filed_at, MAX(f.period_end), p.period "
        "FROM revenue_part_facts f LEFT JOIN revenue_part_filings p "
        "ON p.accession_no = f.accession_no "
        "GROUP BY f.cik, f.accession_no ORDER BY f.cik, f.filed_at, f.accession_no"
    ).fetchall()

    def item(r, **more):
        return {"cik": r[0], "accession_no": r[1], "form": r[2], "filed_at": r[3], **more}

    out: dict[str, list[dict]] = {
        "differs": [item(r, period_end=r[4], period=r[5]) for r in latest if r[5] and r[5] != r[4]],
        "missing": [item(r, period_end=r[4]) for r in latest if r[5] is None],
        "not_month_end": [],
    }
    for r in conn.execute(
        "SELECT cik, accession_no, form, filed_at, period FROM revenue_part_filings "
        "ORDER BY cik, filed_at, accession_no"
    ):
        day = date.fromisoformat(r[4])
        if (day + timedelta(days=1)).day != 1:
            out["not_month_end"].append(item(r, period=r[4]))
    return out


# -- the axes of a row --------------------------------------------------------------------------


def parse_segments(text: str) -> list[tuple[str, str]]:
    """'BusinessSegments=Europe;ProductOrService=IPhone;' -> [(axis, member), ...]."""
    return [
        (axis, member)
        for axis, _, member in (p.partition("=") for p in text.split(";") if "=" in p)
    ]


def shown_axis(text: str) -> tuple[str, str] | None:
    """The (axis, member) a row counts for, or None when it is left out (rule 1)."""
    pairs = parse_segments(text)
    if len(pairs) == 1 and pairs[0][0] in AXES:
        return pairs[0]
    if len(pairs) == 2:
        for form in (OPERATING_SEGMENTS, OUTSIDE_SALES):
            if form in pairs:
                other = pairs[1] if pairs[0] == form else pairs[0]
                if other[0] in AXES:
                    return other
    return None


def region_half(text: str) -> tuple[str, str, str] | None:
    """(axis, member, region) for a segment × region row whose region is US or NonUs (#708
    item 1); None for any other row. Such a row can complete its segment with the other half."""
    pairs = parse_segments(text)
    if len(pairs) != 2:
        return None
    regions = [m for a, m in pairs if a == "Geographical" and m in REGION_HALVES]
    others = [(a, m) for a, m in pairs if a != "Geographical"]
    if len(regions) != 1 or len(others) != 1 or AXES.get(others[0][0], ("",))[0] != "segment":
        return None
    return others[0][0], others[0][1], regions[0]


def flat_half(member: str) -> tuple[str, str] | None:
    """(segment, region) for a one-axis member whose name is a segment's name and one of the
    halves' endings (#722 item 4): 'UpstreamNonUs' -> ('Upstream', 'NonUs'); None otherwise.
    A name alone is never read: `_flat_halves` needs both halves of one segment in one filing."""
    for region, endings in FLAT_HALF_ENDINGS:
        for ending in endings:
            if member.endswith(ending) and len(member) > len(ending):
                return member[: -len(ending)], region
    return None


HALF_LIKE_ENDINGS = ("nonus", "unitedstates")  # case-folded: a half `flat_half` may miss (#727)


def unpaired_flat_halves(
    conn: sqlite3.Connection,
    as_of: date | str | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> list[dict]:
    """One-axis segment members, in every filing stored and filed on or before `as_of` (default
    the last day ended in New York, #732 item 5), that look like a half but are never read as
    one (#727 item 3), so a new spelling shows up instead of passing silently:
    `no_partner`, a name `flat_half` reads (`WalmartUS`) that no filing gives beside its other
    half on the same tag and period; `spelling_not_read`, a name ending, case-folded, in "NonUs"
    or "UnitedStates" that `flat_half` does not read (`UpstreamNonus`). A list for the engine
    team; nothing here changes what `revenue_parts` reads. A half is paired only by a filing
    on or before `as_of`, so a partner filed later never hides a lone half."""
    day = _as_of(as_of, now)
    tickers = dict(conn.execute("SELECT cik, ticker FROM companies"))
    seen: dict[tuple, dict] = {}  # (cik, axis, member) -> filings
    regions: dict[tuple, set[str]] = defaultdict(set)  # one filing, tag, period, segment
    for cik, accession, filed, tag, end, quarters, segments in conn.execute(
        "SELECT cik, accession_no, filed_at, xbrl_concept, period_end, quarters, segments "
        "FROM revenue_part_facts WHERE segments != '' AND filed_at <= ?",
        (day.isoformat(),),
    ):
        pairs = parse_segments(segments)
        if len(pairs) != 1 or AXES.get(pairs[0][0], ("",))[0] != "segment":
            continue
        axis, member = pairs[0]
        half = flat_half(member)
        if half is None and not member.casefold().endswith(HALF_LIKE_ENDINGS):
            continue
        seen.setdefault((cik, axis, member), {"filings": set()})["filings"].add((filed, accession))
        if half is not None:
            regions[(cik, accession, tag, end, quarters, axis, half[0])].add(half[1])
    paired = {(k[0], k[5], k[6]) for k, got in regions.items() if got == set(REGION_HALVES)}
    out = []
    for (cik, axis, member), info in sorted(seen.items()):
        half = flat_half(member)
        if half is not None and (cik, axis, half[0]) in paired:
            continue
        filings = sorted(info["filings"])
        out.append(
            {
                "ticker": tickers.get(cik),
                "cik": cik,
                "axis": axis,
                "member": member,
                "reason": "no_partner" if half else "spelling_not_read",
                "segment": half[0] if half else None,
                "region": half[1] if half else None,
                "filings": len(filings),
                "first_filed": filings[0][0],
                "last_filed": filings[-1][0],
            }
        )
    return out


def row_form(text: str) -> int:
    """How a member's row is read when a filing gives it more than once (#680 item 6): 0 the
    one-axis row, 1 the outside-sales pair, 2 the `OperatingSegments` pair (which may include
    sales to other segments)."""
    pairs = parse_segments(text)
    if len(pairs) == 1:
        return 0
    return 1 if OUTSIDE_SALES in pairs else 2


SUMMED_FORM = 3  # a segment read as the sum of its NonUs and US pairs, last of all (#708 item 1)


# -- the split ----------------------------------------------------------------------------------


def _unit(decimals: int | None) -> float:
    """Half the rounding unit a filing states: dcml −6 -> 500,000; exact (None) -> 0.5."""
    return 0.5 * 10.0 ** (-decimals) if decimals is not None else 0.5


def split_tolerance(size: int, decimals: int | None) -> float:
    """The most a split of `size` members may differ from its total and still add up: half a
    rounding unit for each member and one for the total (#680 item 2)."""
    return _unit(decimals) * (size + 1)


def find_split(members: dict[str, float], total: float, decimals: int | None) -> list[str] | None:
    """The largest set of members whose sum is `total` within half a rounding unit per member
    (and for the total); ties go to the set first in name order. None when no set adds up."""
    names = sorted(members)
    for size in range(len(names), 0, -1):
        allowed = split_tolerance(size, decimals)
        for subset in combinations(names, size):
            if abs(sum(members[m] for m in subset) - total) <= allowed:
                return list(subset)
    return None


def subtotal_of(value: float, parts: dict[str, float], decimals: int | None) -> list[str]:
    """The largest set of `parts` that adds up to `value` (Apple's Product line = iPhone + Mac +
    iPad + Wearables), at least two members; [] when none does."""
    found = find_split(parts, value, decimals)
    return found if found and len(found) >= 2 else []


def reconcile(
    gap: float,
    items: dict[str, float],
    counted: int,
    decimals: int | None,
    per_figure: int = 1,
) -> list[str] | None:
    """The largest set of reconciling items whose sum is `gap` (total minus the `counted`
    members), within half a rounding unit per figure: each member, each item and the total
    (#680 item 6), times `per_figure` (4 for a derived quarter, #703 item 1); ties go to the
    set first in name order. None when no set does."""
    names = sorted(items)
    for size in range(len(names), 0, -1):
        allowed = split_tolerance(counted + size, decimals) * per_figure
        for subset in combinations(names, size):
            if abs(sum(items[i] for i in subset) - gap) <= allowed:
                return list(subset)
    return None


ITEM_ROLES = (  # #680 item 6: what a filed ConsolidationItems row is, for one segment axis
    "reconciling",  # a reconciling item (corporate, eliminations): may explain the gap
    "segments_sum",  # equals the segments' own sum (Coca-Cola's MaterialReconcilingItems row)
    "sum_of_items",  # equals the sum of two or more other items (Caterpillar's total row)
    "netted_in_outside_sales",  # the eliminations, already netted out of outside-sales members
)
INTERSEGMENT = "IntersegmentElimination"
ELIMINATION = "Elimination"  # in a filed item or member name: sales between segments (#708)


def item_roles(
    items: dict[str, float],
    members_sum: float,
    counted: int,
    decimals: int | None,
    outside_sales: bool,
) -> dict[str, str]:
    """Each filed item's role. Only `reconciling` items can explain a gap: one that repeats
    the segments' sum, or other items' sum, would count the same money twice."""
    roles = {}
    for name, value in items.items():
        if abs(value - members_sum) <= split_tolerance(counted, decimals):
            roles[name] = "segments_sum"
        elif outside_sales and name == INTERSEGMENT:
            roles[name] = "netted_in_outside_sales"
    for name, value in items.items():
        if name in roles:
            continue
        others = {i: v for i, v in items.items() if i != name and roles.get(i) != "segments_sum"}
        parts = subtotal_of(value, others, decimals)
        # a total is the largest of the figures it adds; a smaller match is chance (Caterpillar
        # Q2 2025: corporate −192M = −1,671M + 1,479M, a mis-signed elimination)
        larger = parts and all(abs(value) >= abs(items[p]) for p in parts)
        roles[name] = "sum_of_items" if larger else "reconciling"
    return roles


# -- reading ------------------------------------------------------------------------------------


def _label(fiscal_year: int, fiscal_period: str) -> str:
    return f"FY{fiscal_year}" if fiscal_period == "FY" else f"FY{fiscal_year}{fiscal_period}"


@dataclass(frozen=True)
class Row:
    cik: str
    accession_no: str
    form: str
    filed_at: date
    xbrl_concept: str
    period_end: date
    quarters: int
    segments: str
    value: float
    decimals: int | None
    # 1: an amendment filed the same day as the one original it amends, so it comes after it
    # that day (#714 item 2, `_tiered`); 0: every other row
    tier: int = 0


def _halves(rows: Iterable[Row], axis: str, accession: str) -> dict[str, dict[str, tuple]]:
    """Per tag, the segments one filing gives as both halves for one period (#708 item 1):
    member -> (NonUs row, US row). A filing repeats last year's halves as comparatives, so the
    halves are paired within a period; when `rows` hold several periods the newest complete one
    is kept. A segment with one half only, or a half filed twice for a period, is not completed."""
    found: dict[tuple, dict[str, list[Row]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if r.accession_no != accession or not r.segments:
            continue
        half = region_half(r.segments)
        if half is not None and half[0] == axis:
            found[(r.xbrl_concept, half[1], r.period_end, r.quarters)][half[2]].append(r)
    out: dict[str, dict[str, tuple]] = defaultdict(dict)
    for (tag, member, _end, _q), got in sorted(found.items(), key=lambda kv: kv[0][2:]):
        if all(len(got.get(region, [])) == 1 for region in REGION_HALVES):
            out[tag][member] = tuple(got[region][0] for region in REGION_HALVES)
    return out


def _flat_halves(forms: dict[str, dict[int, Row]]) -> dict[str, tuple]:
    """In one filing's members on one tag (`_filing_view`), the segments filed only as two
    one-axis members named for their halves (#722 item 4): segment -> (NonUs row, US row).
    Both halves must be one-axis rows of one period, and the segment's own name must not be
    filed on the tag, so a member such as Walmart's `WalmartUS` (no `WalmartNonUs`) stays as
    filed, and a segment filed whole is never summed again."""
    found: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for member, got in forms.items():
        half = flat_half(member)
        if half is not None and set(got) == {0}:
            found[half[0]][half[1]].append(member)
    out = {}
    for segment, regions in sorted(found.items()):
        if segment in forms or any(len(regions.get(r, [])) != 1 for r in REGION_HALVES):
            continue
        rows = tuple(forms[regions[r][0]][0] for r in REGION_HALVES)
        if len({(h.period_end, h.quarters) for h in rows}) == 1:
            out[segment] = rows
    return out


def _sum_of_halves(halves: tuple, axis: str, member: str) -> Row:
    """One row for a segment read as the sum of its two halves, in the halves' filing."""
    known = [h.decimals for h in halves if h.decimals is not None]
    return replace(
        halves[0],
        segments=f"{axis}={member};",
        value=sum(h.value for h in halves),
        decimals=min(known) if known else None,
    )


def _tiered(rows: list[Row], periods: dict[str, date] | None = None) -> list[Row]:
    """The rows, with `tier` 1 on an amendment filed the same day as the original it amends
    (#714 item 2). Warren keeps no filing time, and accession numbers need not follow it, so
    filings on one day are not ordered (#711), except here: an amendment is always filed after
    the filing it amends (Exchange Act Rule 12b-15). A filing date is ordered when it holds,
    across all the company's CIKs, exactly one original (10-K or 10-Q) and every other filing
    that day amends it: the same CIK, the same form, and the same own period. Any other mix
    stays one unordered group; two amendments of one original are both tier 1, unordered
    between them. A filing with no stored row (a 10-K/A adding only Part III) is not seen, and
    does not stop the order. The rule is `filing_order.later_same_day`, shared with the facts
    layer (#719); the own period is this store's.

    The own period is the SEC's `period` from `periods` (accession -> date, the FSN `sub`
    table, #719 item 2) on a filing date where every filing has one; on a date where any filing
    lacks one, every filing that day falls back to the latest `period_end` among its rows (the
    FSN rounds it to a month end, and on all 285 stored filings it equals the SEC's period), so
    one day never compares the two kinds."""
    periods = periods or {}
    latest: dict[str, date] = {}
    days: dict[date, set[str]] = defaultdict(set)
    for r in rows:
        latest[r.accession_no] = max(latest.get(r.accession_no, r.period_end), r.period_end)
        days[r.filed_at].add(r.accession_no)
    stated = {d for d, accessions in days.items() if all(a in periods for a in accessions)}
    later = later_same_day(
        Filing(
            r.accession_no,
            r.cik,
            r.form,
            r.filed_at,
            periods[r.accession_no] if r.filed_at in stated else latest[r.accession_no],
        )
        for r in rows
    )
    return [replace(r, tier=1) if r.accession_no in later else r for r in rows]


def _order(r: Row) -> tuple[date, int, str]:
    """Filing order: by day, then a same-day amendment after its original (`_tiered`); the
    accession number only breaks a tie nothing else orders."""
    return (r.filed_at, r.tier, r.accession_no)


@dataclass(frozen=True)
class Period:
    """A fiscal period Warren reads revenue for, with the figure it reads."""

    fiscal_year: int
    fiscal_period: str
    period_end: date
    revenue: float
    # the first day of the period, from Warren's revenue fact; None when not known (#696)
    period_start: date | None = None

    @property
    def days(self) -> int | None:
        """The period's length in days, both ends counted; None without a start (#696)."""
        if self.period_start is None:
            return None
        return (self.period_end - self.period_start).days + 1

    @property
    def quarters(self) -> int:
        return 4 if self.fiscal_period == "FY" else 1

    @property
    def label(self) -> str:
        return _label(self.fiscal_year, self.fiscal_period)


@dataclass
class AxisView:
    axis: str
    tag: str
    total: float | None
    decimals: int | None
    members: dict[str, float]
    filing: Row
    derived: bool = False
    notes: list[dict] = field(default_factory=list)
    # A derived Q4: the views subtracted, as (fiscal period, view): FY, Q1, Q2, Q3 (#682)
    sources: list[tuple[str, "AxisView"]] = field(default_factory=list)
    # The oldest filing that reports this split (a source of a derived Q4 only, #682)
    first_filing: Row | None = None
    # A derived Q4: the presentation's cut-off date, and the parts a later filing changed (#680)
    cutoff: date | None = None
    changed_later: list[tuple[str, Row]] = field(default_factory=list)
    # A segment axis: the filing's reconciling items on the split's tag (ConsolidationItems
    # alone: corporate, eliminations), and their coarsest stated precision (#680 item 6)
    items: dict[str, float] = field(default_factory=dict)
    items_decimals: int | None = None
    # members of this axis the filing gives only on pairs Warren does not read (Exxon's
    # segment × region rows), and a derived Q4's items missing from one of its parts
    unread_members: list[str] = field(default_factory=list)
    items_dropped: list[str] = field(default_factory=list)
    # some member was read from its outside-sales pair, net of sales to other segments
    outside_sales: bool = False
    # members read as the sum of their two halves: member -> (NonUs row, US row) (#708 item 1)
    summed: dict[str, tuple] = field(default_factory=dict)


def _company_ciks(conn: sqlite3.Connection, ticker: str) -> tuple[str, list[str]]:
    row = conn.execute("SELECT cik FROM companies WHERE ticker = ?", (ticker.upper(),)).fetchone()
    if row is None:
        raise RevenuePartsError(
            "unknown_company", f"{ticker}: not ingested (run fundamentals ingest)", ticker=ticker
        )
    cik = row[0]
    company = get_universe_company(ticker)
    ciks = [cik]
    if company.successor_linked and company.successor_cik:
        ciks.append(company.successor_cik)
    return cik, ciks


def warren_periods(conn: sqlite3.Connection, cik: str, as_of: date) -> list[Period]:
    """Every fiscal quarter and year Warren reads revenue for, as of `as_of` (its own labels)."""
    out = []
    for frequency in ("quarterly", "annual"):
        for f in get_facts(conn, cik, ["revenue"], as_of, frequency=frequency):
            if f.fiscal_year is None or f.fiscal_period not in ("Q1", "Q2", "Q3", "Q4", "FY"):
                continue
            out.append(
                Period(f.fiscal_year, f.fiscal_period, f.period_end, f.value, f.period_start)
            )
    return sorted(out, key=lambda p: (p.period_end, p.quarters))


def _rows(conn: sqlite3.Connection, ciks: list[str], as_of: date) -> list[Row]:
    """The companies' revenue-part rows filed on or before `as_of`, tiered (`_tiered`). All of
    a filing's rows share its date, so a row's tier does not depend on `as_of`."""
    marks = ",".join("?" * len(ciks))
    periods = {
        r[0]: date.fromisoformat(r[1])
        for r in conn.execute(
            "SELECT accession_no, period FROM revenue_part_filings "
            f"WHERE cik IN ({marks}) AND filed_at <= ?",
            [*ciks, as_of.isoformat()],
        )
    }
    return _tiered(
        [
            Row(
                r[0],
                r[1],
                r[2],
                date.fromisoformat(r[3]),
                r[4],
                date.fromisoformat(r[5]),
                r[6],
                r[7],
                r[8],
                r[9],
            )
            for r in conn.execute(
                "SELECT cik, accession_no, form, filed_at, xbrl_concept, period_end, quarters, "
                "segments, value, decimals FROM revenue_part_facts "
                f"WHERE cik IN ({marks}) AND filed_at <= ?",
                [*ciks, as_of.isoformat()],
            )
        ],
        periods,
    )


@dataclass(frozen=True)
class Skip:
    """Facts a filing gave for one period that Warren could not store (#680 item 4)."""

    accession_no: str
    filed_at: date
    period_end: date
    quarters: int
    reason: str
    rows: int


def _skips(conn: sqlite3.Connection, ciks: list[str], as_of: date) -> list[Skip]:
    marks = ",".join("?" * len(ciks))
    return [
        Skip(r[0], date.fromisoformat(r[1]), date.fromisoformat(r[2]), r[3], r[4], r[5])
        for r in conn.execute(
            # a filing all of whose facts were skipped is not known when a second file
            # repeats it, so it may be counted in both: count it once (#689 gatekeeper)
            "SELECT accession_no, filed_at, period_end, quarters, reason, MAX(rows) "
            f"FROM revenue_part_skips WHERE cik IN ({marks}) AND filed_at <= ? "
            "GROUP BY accession_no, filed_at, period_end, quarters, reason",
            [*ciks, as_of.isoformat()],
        )
    ]


def _not_read(mine: list[Row], skips: list[Skip], period: Period) -> dict:
    """Facts with unknown axes in the newest filing that reports the period, the filing
    `left_out` reads (or the newest that gave only such facts). Skipped facts carry no form,
    so a skip-only day keeps the accession-number order (#714 item 2)."""
    window = timedelta(days=LABEL_DAYS)
    own = [
        k
        for k in skips
        if k.quarters == period.quarters and abs(k.period_end - period.period_end) <= window
    ]
    filings = [(r.filed_at, r.tier, r.accession_no) for r in mine] or [
        (k.filed_at, 0, k.accession_no) for k in own
    ]
    newest = max(filings)[2] if filings else None
    return {
        "unknown_dimension_rows": sum(
            k.rows for k in own if k.accession_no == newest and k.reason == "unknown_dimensions"
        )
    }


def _outside(rows: list[Row], periods: list[Period]) -> dict:
    """The stored facts whose period matches no fiscal period Warren reads revenue for."""
    window = timedelta(days=LABEL_DAYS)
    outside: dict[tuple[date, int], list[Row]] = defaultdict(list)
    for r in rows:
        if not any(
            r.quarters == p.quarters and abs(r.period_end - p.period_end) <= window for p in periods
        ):
            outside[(r.period_end, r.quarters)].append(r)
    return {
        "rows": sum(len(v) for v in outside.values()),
        "filings": len({r.accession_no for v in outside.values() for r in v}),
        "periods": [
            {
                "period_end": end.isoformat(),
                "quarters": quarters,
                "rows": len(v),
                "filings": len({r.accession_no for r in v}),
            }
            for (end, quarters), v in sorted(outside.items(), key=lambda kv: kv[0], reverse=True)
        ],
    }


def _in_period(rows: Iterable[Row], period: Period) -> list[Row]:
    window = timedelta(days=LABEL_DAYS)
    return [
        r
        for r in rows
        if r.quarters == period.quarters and abs(r.period_end - period.period_end) <= window
    ]


def _filing_view(rows: list[Row], axis: str, accession: str) -> AxisView:
    """One filing's split on one axis: the tag with the most members, its members and total."""
    forms: dict[str, dict[str, dict[int, Row]]] = defaultdict(lambda: defaultdict(dict))
    totals: dict[str, Row] = {}
    for r in rows:
        if r.accession_no != accession:
            continue
        if r.segments == "":
            totals[r.xbrl_concept] = r
            continue
        shown = shown_axis(r.segments)
        if shown is None or shown[0] != axis:
            continue
        forms[r.xbrl_concept][shown[1]][row_form(r.segments)] = r
    # a segment the filing gives in no other form, only as NonUs plus US (#708 item 1)
    summed: dict[str, dict[str, tuple]] = defaultdict(dict)
    for tag, halves_of in _halves(rows, axis, accession).items():
        for member, halves in halves_of.items():
            if not forms[tag].get(member):
                forms[tag][member][SUMMED_FORM] = _sum_of_halves(halves, axis, member)
                summed[tag][member] = halves
    # a segment filed only as two one-axis members named for its halves (#722 item 4); a
    # segment axis only, as for the pairs: a region named "...ExcludingUS" is no half
    for tag, found in forms.items() if AXES[axis][0] == "segment" else ():
        for segment, halves in _flat_halves(found).items():
            for h in halves:
                del found[parse_segments(h.segments)[0][1]]
            found[segment][SUMMED_FORM] = _sum_of_halves(halves, axis, segment)
            summed[tag][segment] = halves
    eliminated = {  # a member's sales to other segments, filed as its own pair (negative)
        (r.xbrl_concept, m): r.value
        for r in rows
        if r.accession_no == accession
        and ("ConsolidationItems", "IntersegmentElimination") in parse_segments(r.segments)
        and len(parse_segments(r.segments)) == 2
        for a, m in parse_segments(r.segments)
        if a == axis
    }
    # each member read from its best form: one-axis, then outside sales, then OperatingSegments
    by_tag = {
        tag: {member: got[min(got)] for member, got in found.items()}
        for tag, found in forms.items()
    }
    tag = min(by_tag, key=lambda t: (-len(by_tag[t]), TAG_PRIORITY.get(t, 99), t))
    notes = []
    for member, got in sorted(forms[tag].items()):
        # the one-axis and the OperatingSegments forms differ; when the outside-sales pair
        # equals the one-axis row the difference is sales to other segments, as filed
        plain, outside, gross = got.get(0), got.get(1), got.get(2)
        if plain is None or gross is None:
            continue
        if abs(plain.value - gross.value) <= _unit(gross.decimals):
            continue
        if outside is not None and abs(outside.value - plain.value) <= _unit(plain.decimals):
            continue
        less = eliminated.get((tag, member))
        if less is not None and abs(gross.value + less - plain.value) <= 2 * _unit(gross.decimals):
            continue
        notes.append(
            {
                "code": "member_forms_disagree",
                "params": {"member": member, "one_axis": plain.value, "two_axes": gross.value},
            }
        )
    members = by_tag[tag]
    total = totals.get(tag)
    decimals = [m.decimals for m in members.values()] + ([total.decimals] if total else [])
    known = [d for d in decimals if d is not None]
    filing = next(iter(members.values()))
    items = _reconciling_items(rows, axis, accession, tag)
    item_decimals = [r.decimals for r in items.values() if r.decimals is not None]
    return AxisView(
        axis=axis,
        tag=tag,
        total=total.value if total else None,
        decimals=min(known) if known else None,
        members={m: r.value for m, r in members.items()},
        filing=filing,
        notes=notes,
        items={name: r.value for name, r in items.items()},
        items_decimals=min(item_decimals) if item_decimals else None,
        outside_sales=any(min(got) == 1 for got in forms[tag].values()),
        summed=dict(summed[tag]),
        unread_members=sorted(
            {
                m
                for r in rows
                if r.accession_no == accession
                and r.xbrl_concept == tag  # the split's tag only (#703 item 4)
                and r.segments
                and shown_axis(r.segments) is None
                for a, m in parse_segments(r.segments)
                if a == axis
            }
            - set(members)
        ),
    )


def _reconciling_items(rows: list[Row], axis: str, accession: str, tag: str) -> dict[str, Row]:
    """A segment axis's reconciling items in one filing (#680 item 6): the one-axis
    `ConsolidationItems` rows on the split's tag, other than the segments' own sums. ASC 280
    reconciles segments to revenue, so product and region axes have none."""
    if AXES[axis][0] != "segment":
        return {}
    found = {}
    for r in rows:
        if r.accession_no != accession or r.xbrl_concept != tag:
            continue
        pairs = parse_segments(r.segments)
        if len(pairs) == 1 and pairs[0][0] == "ConsolidationItems":
            if pairs[0][1] not in SEGMENT_SUMS:
                found[pairs[0][1]] = r
    return found


def _filings_on_axis(rows: list[Row], axis: str) -> list[Row]:
    """One row per filing that reports a member on `axis`, oldest first (`_order`)."""
    seen: dict[str, Row] = {}
    halves: dict[str, Row] = {}
    for r in rows:
        shown = shown_axis(r.segments) if r.segments else None
        if shown is not None and shown[0] == axis and r.accession_no not in seen:
            seen[r.accession_no] = r
        half = region_half(r.segments) if r.segments else None
        if half is not None and half[0] == axis and r.accession_no not in halves:
            halves[r.accession_no] = r
    # a filing that gives a segment only as both halves reports on the axis too (#708 item 1)
    for accession, r in halves.items():
        if accession not in seen and _halves(rows, axis, accession):
            seen[accession] = r
    return sorted(seen.values(), key=_order)


def _own_period_rows(rows: list[Row], axis: str, accession: str) -> list[Row]:
    """One filing's rows for the newest period it reports on `axis` (#722 item 1). A filing
    repeats earlier periods as comparatives, so a split read from all its rows would mix
    periods: a member filed only for last year would join this year's members."""
    on_axis = [
        (r.period_end, r.quarters)
        for r in rows
        if r.accession_no == accession
        and r.segments
        and (
            (shown_axis(r.segments) or ("",))[0] == axis
            or (region_half(r.segments) or ("",))[0] == axis
        )
    ]
    if not on_axis:
        return []
    end, quarters = max(on_axis)
    return [
        r
        for r in rows
        if r.accession_no == accession and r.period_end == end and r.quarters == quarters
    ]


def axis_view(rows: list[Row], axis: str) -> AxisView | None:
    """The newest filing's split on `axis` among a period's rows (rule 2), or None."""
    filings = _filings_on_axis(rows, axis)
    if not filings:
        return None
    return _filing_view(rows, axis, filings[-1].accession_no)


@dataclass(frozen=True)
class FiledPeriod:
    """One period a company filed on an axis, read as rule 2 reads it: its newest filing's split
    (#680 item 3)."""

    period_end: date
    quarters: int
    view: AxisView


def filed_periods(rows: list[Row], axis: str) -> list[FiledPeriod]:
    """Every period filed on `axis` among `rows`, newest period end first."""
    groups: dict[tuple[date, int], list[Row]] = defaultdict(list)
    for r in rows:
        groups[(r.period_end, r.quarters)].append(r)
    found = []
    for (end, quarters), group in groups.items():
        view = axis_view(group, axis)
        if view is not None:
            found.append(FiledPeriod(end, quarters, view))
    return sorted(found, key=lambda p: (p.period_end, p.quarters), reverse=True)


def subtotal_check(member: str, parts: list[str], others: Iterable[FiledPeriod]) -> dict:
    """Whether `member` = the sum of `parts` in the other filed periods: a period that reports
    the member and every part holds when the sum is within its allowance, else fails. A
    subtotal is confirmed when at least one period holds and none fails (#680 item 3)."""
    held, failed = 0, []
    for p in others:
        values = p.view.members
        if member not in values or any(x not in values for x in parts):
            continue
        allowed = split_tolerance(len(parts), p.view.decimals)
        if abs(values[member] - sum(values[x] for x in parts)) <= allowed:
            held += 1
        else:
            failed.append(p)
    newest = failed[0] if failed else None  # `others` come newest first
    return {
        "confirmed": held >= 1 and not failed,
        "periods_held": held,
        "periods_failed": len(failed),
        "first_failed": (
            {
                "period_end": newest.period_end.isoformat(),
                "quarters": newest.quarters,
                "accession_no": newest.view.filing.accession_no,
            }
            if newest
            else None
        ),
    }


def _same(a: AxisView, b: AxisView) -> bool:
    """Two views give the same split: the same members, each value within rounding."""
    half = max(_unit(a.decimals), _unit(b.decimals))
    return set(a.members) == set(b.members) and all(
        abs(a.members[m] - b.members[m]) <= half for m in a.members
    )


class Step(NamedTuple):
    """One filing's view of a part, in a part's history (#680)."""

    filing: Row
    view: AxisView
    changed: bool  # the split differs from the one that opened the part's current split
    moved: bool  # ... and a member in both moved beyond rounding (a recast, not a relabel)
    before: AxisView | None  # the view that opened the part's split before this filing


def _history(rows: list[Row], axis: str) -> list[Step]:
    """Each filing's view of one part on `axis`, oldest first, and whether it changed the split.
    A filing changes it when its view differs from the view that opened the part's current
    split (the first filing, or the last change), so differences each within rounding cannot
    add up unnoticed. A tag switch with the same members and values is not a change. A change
    that only renames, adds or drops members, each member in both keeping its value, is a
    relabel, not a recast (`moved` false)."""
    out: list[Step] = []
    anchor: AxisView | None = None
    for filing in _filings_on_axis(rows, axis):
        view = _filing_view(rows, axis, filing.accession_no)
        changed = anchor is not None and not _same(anchor, view)
        moved = False
        if anchor is not None and changed:
            both = set(anchor.members) & set(view.members)
            half = max(_unit(anchor.decimals), _unit(view.decimals))
            moved = not both or any(abs(anchor.members[m] - view.members[m]) > half for m in both)
        out.append(Step(filing, view, changed, moved, anchor))
        if anchor is None or changed:
            anchor = view
    return out


def _relabels(histories: list[list[Step]]) -> dict[tuple[date, int], dict[str, set[str]]]:
    """The relabels in the parts' histories, by filing day and tier (`_tiered`: a same-day
    amendment's relabels come after its original's, #714 item 2): old name -> the new names it
    was relabelled to then. A relabel is, in one part, a member dropped and one added with the
    same value within rounding, the only such pair for both, never a zero, and never inside a
    recast (a change that moved a value)."""
    by_day: dict[tuple[date, int], dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for h in histories:
        for step in h:
            if not step.changed or step.moved or step.before is None:
                continue
            old, new = step.before.members, step.view.members
            half = max(_unit(step.before.decimals), _unit(step.view.decimals))
            removed, added = set(old) - set(new), set(new) - set(old)
            key = (step.filing.filed_at, step.filing.tier)
            for r in removed:
                if abs(old[r]) <= half:
                    continue  # a zero is no evidence of a rename
                match = [a for a in added if abs(old[r] - new[a]) <= half]
                if len(match) == 1 and [
                    x for x in removed if abs(old[x] - new[match[0]]) <= half
                ] == [r]:
                    by_day[key][r].add(match[0])
    return by_day


def _day_relabels(day: dict[str, set[str]]) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """One day's relabels split into those `_renames` applies and those it drops (#711): a name
    relabelled two ways, and every relabel touching a name both renamed and a rename target.
    Each relabel is judged against all the day's relabels, the two-ways ones included (#714:
    A -> B and A -> C beside B -> A leave no rename, not B -> A)."""
    targets = {n for ns in day.values() for n in ns}
    pairs = [(r, n) for r, ns in sorted(day.items()) for n in sorted(ns)]
    kept = {r: n for r, n in pairs if len(day[r]) == 1 and r not in targets and n not in day}
    return kept, [(r, n) for r, n in pairs if kept.get(r) != n]


def _renames(histories: list[list[Step]]) -> dict[str, str]:
    """Members renamed in a relabel (`_relabels`; Caterpillar's Machinery, Energy and
    Transportation became Machinery, Power and Energy in 2026). Old name -> newest name.

    Relabels are folded in filing order (#700), so a rename a later filing reverts (A -> B,
    then B -> A) leaves {B: A}: the map never holds a cycle or a chain, and no newest name is
    itself renamed. Relabels filed on one day are one group (#711): Warren stores no filing
    time, and accession numbers need not follow it, so filings on one day are not ordered
    against each other, except that an amendment comes after the same-day original it amends
    (#714 item 2, `_tiered`): its relabels are the next group. Within a group, two parts that
    relabel one name differently are no evidence, and neither is a name both renamed and a
    rename target (X -> Y beside Y -> Z, or a swap A -> B beside B -> A): the result would
    depend on which relabel is read first, so every relabel that touches such a name is
    dropped (`_rename_conflicts` names them).
    The rule is one pass over all the day's relabels, each judged against all of them, the
    ones relabelled two ways included (#714). Two old names relabelled to one new name on one
    day are kept (the result does not depend on order); a view that files both shows them as
    filed, with `rename_clash`."""
    by_day = _relabels(histories)
    newest: dict[str, str] = {}
    for key in sorted(by_day):
        relabels, _ = _day_relabels(by_day[key])
        for r, n in relabels.items():
            for name, now in list(newest.items()):
                if now == r:
                    newest[name] = n
            newest[r] = n
            newest.pop(n, None)  # the newest name is its own
    relabels = {r: n for r, n in newest.items() if r != n}
    return _with_spellings(relabels, _spellings(histories))


def spelling_key(member: str) -> str:
    """A member's name compared across spellings (#727 item 1): case-folded, without a trailing
    "Member" (Exxon's `Corporateandfinancingmember`, `CorporateAndFinancingMember` and
    `CorporateAndFinancing` share the key `corporateandfinancing`)."""
    key = member.casefold()
    return key[: -len("member")] if key.endswith("member") and len(key) > len("member") else key


def _spellings(histories: list[list[Step]]) -> dict[str, str]:
    """Names on one axis that are one member spelled differently (`spelling_key`), each older
    spelling -> the spelling of the newest filing that uses one (#727 item 1). A filing names a
    member however it likes (the SEC checks no spelling), and XBRL compares names exactly, so
    Exxon's corporate line, spelled one way in its 10-Ks and another in its 10-Qs, looked like
    two members and no fourth quarter could be derived. Two spellings that any one filing's view
    gives side by side are two members, and are not folded; nor are spellings that the newest
    filing day using one gives both of (filings on one day are not ordered, #711)."""
    seen: dict[str, dict[str, tuple[date, int]]] = defaultdict(dict)
    together: set[str] = set()
    for h in histories:
        for step in h:
            when = (step.filing.filed_at, step.filing.tier)
            keys = [spelling_key(m) for m in step.view.members]
            together |= {k for k in keys if keys.count(k) > 1}
            for member, key in zip(step.view.members, keys, strict=True):
                seen[key][member] = max(seen[key].get(member, when), when)
    out: dict[str, str] = {}
    for key, names in seen.items():
        if len(names) < 2 or key in together:
            continue
        last = max(names.values())
        newest = [m for m, when in names.items() if when == last]
        if len(newest) == 1:
            out.update({m: newest[0] for m in names if m != newest[0]})
    return out


def _with_spellings(relabels: dict[str, str], spellings: dict[str, str]) -> dict[str, str]:
    """Relabels (`_renames`) and respellings (`_spellings`) as one map, old name -> newest
    name: a name is relabelled as filed or under its newest spelling, then respelled, until
    nothing changes. A name the two maps would send round a loop keeps its own. When the two
    maps contradict each other (respellings X -> Y, relabels Y -> X), the relabel wins: Y -> X,
    and X keeps its own (#732 item 1). A relabel is a filing that gives one period under a new
    name, which says more than the order the spellings were filed in."""
    out = {}
    for name in set(relabels) | set(spellings):
        now, path = name, {name}
        while True:
            nxt = relabels.get(now) or relabels.get(spellings.get(now, now)) or spellings.get(now)
            if nxt is None or nxt == now:
                break
            if nxt in path:
                now = name
                break
            now = nxt
            path.add(now)
        if now != name:
            out[name] = now
    return out


def _rename_note(member: str, filed_as: str) -> dict:
    """`member_renamed`: `respelled` true when the two names differ only in spelling (#727)."""
    respelled = spelling_key(member) == spelling_key(filed_as)
    return {
        "code": "member_renamed",
        "params": {"member": member, "filed_as": filed_as, "respelled": respelled},
    }


def _rename_conflicts(histories: list[list[Step]]) -> list[tuple[date, list[str]]]:
    """The relabels `_renames` drops as contradictory (#714), as groups of the names they
    connect, per filing day and tier (`_relabels`): a swap A <-> B is one group, a chain
    X -> Y -> Z one group, an unrelated swap the same day another. Oldest first, each group's
    names sorted; the date is the filing day."""
    out: list[tuple[date, list[str]]] = []
    by_day = _relabels(histories)
    for key in sorted(by_day):
        _, dropped = _day_relabels(by_day[key])
        groups: list[set[str]] = []
        for pair in dropped:
            touching = [g for g in groups if g & set(pair)]
            merged = set(pair).union(*touching)
            groups = [g for g in groups if g not in touching] + [merged]
        out.extend((key[0], sorted(g)) for g in sorted(groups, key=sorted))
    return out


def _renamed(view: AxisView, renames: dict[str, str]) -> AxisView:
    """The view with members renamed to their newest names, each rename noted on the view."""
    members, notes = {}, list(view.notes)
    for m, value in view.members.items():
        name = renames.get(m, m)
        if name != m and name not in view.members:
            notes.append(_rename_note(name, m))
            members[name] = value
        else:
            members[m] = value
    return (
        replace(view, members=members, notes=notes)
        if members.keys() != view.members.keys()
        else view
    )


def _recasts(histories: list[list[Step]]) -> list[date]:
    """The dates of the recasts behind the parts' changes (rule 5). A change is the latest
    recast reaching that part when it is the part's first filing since that recast (the year's
    restated figure only comes with the next 10-K); otherwise it is a new recast. Relabels are
    not recasts."""
    changes = sorted(
        (h[k].filing.filed_at, h[k - 1].filing.filed_at)
        for h in histories
        for k in range(1, len(h))
        if h[k].moved
    )
    out: list[date] = []
    for day, previous in changes:
        if out and previous < out[-1] <= day:
            continue
        out.append(day)
    return out


def _presentation(
    parts: list[list[Row]], axis: str, cutoff: date, renames: dict[str, str]
) -> list[AxisView] | None:
    """The four views as of `cutoff` when they are one presentation (rule 5), else None, with
    members under their newest names. Each view keeps, as `first_filing`, the filing that first
    gave that split since its last change."""
    histories = [_history([r for r in p if r.filed_at <= cutoff], axis) for p in parts]
    if any(not h for h in histories):
        return None
    recasts = _recasts(histories)
    if recasts and any(h[-1].filing.filed_at < recasts[-1] for h in histories):
        return None
    views = []
    for h in histories:
        k = len(h) - 1
        while k > 0 and not h[k].changed:
            k -= 1
        views.append(_renamed(replace(h[-1].view, first_filing=h[k].filing), renames))
    return views


def _mismatch(views: list[AxisView], revenues: list[float] | None) -> str | None:
    """Why four views cannot be subtracted: their tags, their members, or whether they carry an
    elimination item differ."""
    if len({v.tag for v in views}) != 1 and not (
        revenues is not None
        and all(
            v.total is not None and abs(v.total - rev) <= _unit(v.decimals)
            for v, rev in zip(views, revenues, strict=True)
        )
    ):
        return "q4_tags_differ"
    if any(set(v.members) != set(views[0].members) for v in views):
        return "q4_members_differ"
    # a year gross of sales between segments less quarters net of them mixes two bases (#708
    # analyst): the four must agree on carrying the filing's elimination item
    if len({any(ELIMINATION in i for i in v.items) for v in views}) != 1:
        return "q4_intersegment_differs"
    return None


def derive_q4(
    year: list[Row], quarters: list[list[Row]], axis: str, revenues: list[float] | None = None
) -> tuple[AxisView | None, str | None]:
    """Q4 = FY − Q1 − Q2 − Q3 on one axis from one presentation (rule 5), or (None, code) when
    it cannot be derived. The cut-offs tried run from the newest filing date on the axis back to
    the first date all four parts exist; the newest one presentation that passes wins, and the
    code returned otherwise is the newest cut-off's. The four splits may sit on different revenue
    tags (Apple moved to the ASC 606 tag in FY2019) only when each split's own total is the
    revenue Warren reads for its period (`revenues`: FY, Q1, Q2, Q3), so the parts subtracted
    measure the same thing. The cut-offs are dates, not (date, tier) moments, on purpose (#775):
    Warren keeps no filing time, so no date ever saw a 10-K without its same-day 10-K/A, and an
    amendment restates what it amends (Rule 12b-15); a year moved by a same-day amendment is the
    amendment's, never cut back to the superseded original."""
    parts = [year, *quarters]
    filings = [_filings_on_axis(p, axis) for p in parts]
    if any(not f for f in filings):
        return None, "q4_missing_quarter"
    start = max(f[0].filed_at for f in filings)
    cutoffs = sorted({r.filed_at for f in filings for r in f if r.filed_at >= start}, reverse=True)
    renames = _renames([_history(p, axis) for p in parts])
    first_code = None
    for cutoff in cutoffs:
        views = _presentation(parts, axis, cutoff, renames)
        code = "q4_recast" if views is None else _mismatch(views, revenues)
        if views is not None and code is None:
            return _subtract(views, parts, axis, cutoff), None
        first_code = first_code or code
    return None, first_code


def _subtract(views: list[AxisView], parts: list[list[Row]], axis: str, cutoff: date) -> AxisView:
    fy, *qs = views
    members = {m: fy.members[m] - sum(q.members[m] for q in qs) for m in fy.members}
    # a reconciling item every part's filing gives, derived like a member (#680 item 6)
    items = {
        i: fy.items[i] - sum(q.items[i] for q in qs)
        for i in fy.items
        if all(i in q.items for q in qs)
    }
    item_decimals = [v.items_decimals for v in views if v.items_decimals is not None]
    total = None
    q_totals = [q.total for q in qs if q.total is not None]
    if fy.total is not None and len(q_totals) == len(qs):
        total = fy.total - sum(q_totals)
    known = [v.decimals for v in views if v.decimals is not None]
    changed_later = []
    for fp, rows in zip(("FY", "Q1", "Q2", "Q3"), parts, strict=True):
        later = next(
            (st.filing for st in _history(rows, axis) if st.filing.filed_at > cutoff and st.moved),
            None,
        )
        if later is not None:
            changed_later.append((fp, later))
    # A member below zero from four filed values at or above zero is one sign of bases mixed
    # in a way the recast walk cannot see (a second reorganisation first shown in a part's
    # first filing since the first one, 10-Q or 10-K, the same members with moved values):
    # said, not hidden. It does not catch every such case (#685's nine-month check would).
    unit = _unit(min(known)) if known else 0.0
    below = sorted(
        m for m, v in members.items() if v < -unit and all(x.members[m] >= 0 for x in views)
    )
    notes = []
    if below:
        notes.append({"code": "q4_member_below_zero", "params": {"axis": axis, "members": below}})
    return AxisView(
        axis=axis,
        notes=notes,
        tag=fy.tag if len({v.tag for v in views}) == 1 else " − ".join(v.tag for v in views),
        total=total,
        decimals=min(known) if known else None,
        members=members,
        filing=fy.filing,
        derived=True,
        sources=list(zip(("FY", "Q1", "Q2", "Q3"), views, strict=True)),
        cutoff=cutoff,
        changed_later=changed_later,
        items=items,
        items_decimals=min(item_decimals) if item_decimals and items else None,
        unread_members=sorted({m for v in views for m in v.unread_members}),
        outside_sales=any(v.outside_sales for v in views),
        items_dropped=sorted({i for v in views for i in v.items} - set(items)),
    )


def _filing_dict(row: Row | None, company_cik: str) -> dict:
    if row is None:  # a derived Q4's parts each carry their newest and first filing
        raise ValueError("a derived quarter's part has no filing to name")
    filer = None
    if row.cik != company_cik:
        for company in PHASE1_UNIVERSE:
            if company.successor_cik == row.cik:
                filer = {
                    "cik": company.successor_cik,
                    "name": company.successor_name,
                    "successor": True,
                    "since": company.history_ends.isoformat() if company.history_ends else None,
                }
    return {
        "form": row.form,
        "accession_no": row.accession_no,
        "filed_at": row.filed_at.isoformat(),
        "url": EDGAR_ARCHIVE.format(cik=int(row.cik), accession=row.accession_no.replace("-", "")),
        "filer": filer,
    }


Q4_FORMULA = "q4_year_less_three_quarters"  # Q4 = FY − Q1 − Q2 − Q3, per member and total


def _derived_from(view: AxisView, fiscal_year: int, company_cik: str) -> list[dict]:
    """The four splits a derived Q4 subtracts, each with its tag, total, the filing whose figures
    are subtracted (the newest), the filing that first reported them, and that view's notes."""
    return [
        {
            "fiscal_period": fp,
            "period": _label(fiscal_year, fp),
            "sign": 1 if fp == "FY" else -1,
            "tag": source.tag,
            "total": source.total,
            "filing": _filing_dict(source.filing, company_cik),
            "first_filing": _filing_dict(source.first_filing, company_cik),
            "notes": list(source.notes),
        }
        for fp, source in view.sources
    ]


def _member_parts(view: AxisView, member: str, fiscal_year: int, company_cik: str) -> list[dict]:
    """One derived member's four values (FY, Q1, Q2, Q3), each with its tag, the filing whose
    figure is subtracted and the filing that first reported it; value = FY − Q1 − Q2 − Q3."""
    return [
        {
            "fiscal_period": fp,
            "period": _label(fiscal_year, fp),
            "sign": 1 if fp == "FY" else -1,
            "value": source.members[member],
            "summed_from": _summed_from(source, member),
            "tag": source.tag,
            "filing": _filing_dict(source.filing, company_cik),
            "first_filing": _filing_dict(source.first_filing, company_cik),
        }
        for fp, source in view.sources
    ]


def _summed_from(view: AxisView, member: str) -> list[dict] | None:
    """The two halves a segment was read from, NonUs then US (#708 item 1); None otherwise.
    `member` is the half's region; `filed_as` is the filed member's own name when the half was
    a one-axis member named for it (#722 item 4, `axis` then the segment axis), else None."""
    halves = view.summed.get(member)
    if halves is None:
        return None
    out = []
    for region, h in zip(REGION_HALVES, halves, strict=True):
        pairs = parse_segments(h.segments)
        flat = len(pairs) == 1
        out.append(
            {
                "axis": pairs[0][0] if flat else "Geographical",
                "member": region,
                "filed_as": pairs[0][1] if flat else None,
                "value": h.value,
                "decimals": h.decimals,
            }
        )
    return out


def _item_parts(view: AxisView, item: str, fiscal_year: int, company_cik: str) -> list[dict]:
    """A derived reconciling item's four values, as `_member_parts` gives a member's."""
    return [
        {
            "fiscal_period": fp,
            "period": _label(fiscal_year, fp),
            "sign": 1 if fp == "FY" else -1,
            "value": source.items[item],
            "tag": source.tag,
            "filing": _filing_dict(source.filing, company_cik),
            "first_filing": _filing_dict(source.first_filing, company_cik),
        }
        for fp, source in view.sources
    ]


UNRECONCILED_REASONS = (  # #680 item 6: why an axis's gap is not explained, most specific first
    "too_many_members",  # over MAX_MEMBERS: the split was not searched (#703 item 2)
    "members_not_read",  # the filing gives members of this axis only on pairs Warren skips
    "gap_within_rounding",  # a derived Q4 whose gap is inside its four roundings (#703)
    "q4_item_missing",  # a derived Q4: an item one of its four parts does not give
    "too_many_items",  # over MAX_ITEMS items filed: no match was tried (#703 item 5)
    "items_do_not_match",  # items are filed, and no set of them is the gap
    "no_items_filed",  # the filing states no reconciling item on the split's tag
)


def _unreconciled_reason(view: AxisView, gap: float, counted: int, precision: int | None) -> str:
    if len(view.members) > MAX_MEMBERS:
        return "too_many_members"
    if view.unread_members:
        return "members_not_read"
    # the split search allows one rounding per figure; a derived figure carries four (#703)
    if view.derived and abs(gap) <= split_tolerance(counted, precision) * DERIVED_PER_FIGURE:
        return "gap_within_rounding"
    if view.items_dropped:
        return "q4_item_missing"
    if len(view.items) > MAX_ITEMS:
        return "too_many_items"
    return "items_do_not_match" if view.items else "no_items_filed"


def _cutoff(view: AxisView) -> date:
    """The presentation date of a derived Q4 (`_subtract` sets it on every derived view)."""
    if view.cutoff is None:
        raise ValueError(f"the {view.axis} split was not derived, so it has no cut-off")
    return view.cutoff


def _presentation_dict(
    view: AxisView, fiscal_year: int, company_cik: str, newest_members: set[str] | None
) -> dict:
    """Which presentation a derived Q4 comes from (#680): its cut-off date, the parts a later
    filing changed, and whether its members are the newest filed split's on the axis."""
    return {
        "as_of": _cutoff(view).isoformat(),
        "changed_later": [
            {
                "fiscal_period": fp,
                "period": _label(fiscal_year, fp),
                "filing": _filing_dict(filing, company_cik),
            }
            for fp, filing in view.changed_later
        ],
        "members_match_newest": newest_members is not None and set(view.members) == newest_members,
    }


def _axis_dict(
    view: AxisView,
    revenue: float,
    company_cik: str,
    fiscal_year: int,
    newest_members: set[str] | None = None,
    others: Iterable[FiledPeriod] = (),
) -> dict:
    """One axis of one period. `others`: the axis's other filed periods, the evidence a
    candidate subtotal is checked against."""
    kind, qualified = AXES[view.axis]
    others = list(others)
    notes = list(view.notes)
    if view.changed_later:
        notes.append(
            {
                "code": "q4_earlier_presentation",
                "params": {
                    "axis": view.axis,
                    "as_of": _cutoff(view).isoformat(),
                    "periods": [
                        {
                            "fiscal_period": fp,
                            "period": _label(fiscal_year, fp),
                            "filed_at": filing.filed_at.isoformat(),
                        }
                        for fp, filing in view.changed_later
                    ],
                },
            }
        )
    split = None
    if len(view.members) > MAX_MEMBERS:
        notes.append({"code": "too_many_members", "params": {"members": len(view.members)}})
    elif view.total is None:
        notes.append({"code": "no_total_in_filing", "params": {"tag": view.tag}})
    else:
        split = find_split(view.members, view.total, view.decimals)
    inside = set(split or [])
    # A member that is the sum of others (Apple's Product line) is a subtotal when the same sum
    # holds in another filed period and fails in none (#680 item 3); without a split, the gap
    # leaves it out so it is not counted twice. A one-period match is a coincidence until shown.
    subtotals, checks = {}, {}
    for name, value in view.members.items():
        if name in inside or len(view.members) > MAX_MEMBERS:
            continue
        pool = inside if split else set(view.members) - {name}
        found = subtotal_of(value, {m: view.members[m] for m in pool}, view.decimals)
        if not found:
            continue
        check = subtotal_check(name, found, others)
        checks[name] = check
        if check["confirmed"]:
            subtotals[name] = found
        else:
            notes.append(
                {
                    "code": "subtotal_not_confirmed",
                    "params": {
                        "axis": view.axis,
                        "member": name,
                        "parts": found,
                        "periods_held": check["periods_held"],
                        "periods_failed": check["periods_failed"],
                        "first_failed": check["first_failed"],
                    },
                }
            )
    members = []
    for name in sorted(view.members, key=lambda m: (-view.members[m], m)):
        value = view.members[name]
        subtotal = subtotals.get(name, [])
        members.append(
            {
                "member": name,
                "value": value,
                "derived": view.derived,
                "derived_from": (
                    _member_parts(view, name, fiscal_year, company_cik) if view.sources else None
                ),
                "summed_from": _summed_from(view, name),
                "in_split": name in inside,
                "subtotal_of": subtotal,
                "subtotal_check": (
                    {k: checks[name][k] for k in ("confirmed", "periods_held", "periods_failed")}
                    if name in checks
                    else None
                ),
            }
        )
    gap: float | None = None
    if view.total is not None:
        gap = (
            0.0
            if split
            else view.total - sum(v for m, v in view.members.items() if m not in subtotals)
        )
    reconciled, chosen, roles = None, [], {}
    if view.total is not None and split is None and gap is not None:
        counted = [m for m in view.members if m not in subtotals]
        known = [d for d in (view.decimals, view.items_decimals) if d is not None]
        precision = min(known) if known else None
        per_figure = DERIVED_PER_FIGURE if view.derived else 1
        match: list[str] | None = None
        # no match over the caps: the subset searches grow as 2^n (#703 items 2 and 5)
        if len(view.members) <= MAX_MEMBERS and len(view.items) <= MAX_ITEMS:
            roles = item_roles(
                view.items, view.total - gap, len(counted), precision, view.outside_sales
            )
            usable = {i: v for i, v in view.items.items() if roles[i] == "reconciling"}
            match = reconcile(gap, usable, len(counted), precision, per_figure)
        reconciled, chosen = match is not None, match or []
        params: dict[str, object]
        if reconciled:
            params = {
                "axis": view.axis,
                "gap": gap,
                "members_sum": view.total - gap,
                "allowance": split_tolerance(len(counted) + len(chosen), precision) * per_figure,
                "allowance_per_figure": _unit(precision) * per_figure,
                "items": [{"item": i, "value": view.items[i]} for i in chosen],
            }
            notes.append({"code": "split_reconciled", "params": params})
        else:
            params = {
                "axis": view.axis,
                "reason": _unreconciled_reason(view, gap, len(counted), precision),
                "gap": gap,
                "members_sum": view.total - gap,
                "allowance_per_figure": _unit(precision) * per_figure,
                "total": view.total,
                "gap_share": fm.ratio(gap, view.total) if view.total > 0 else None,
                "items_filed": sorted(view.items),
                "unread_members": view.unread_members,
                "items_dropped": view.items_dropped,
            }
            notes.append({"code": "split_not_reconciled", "params": params})
    # a derived total adds four rounded figures, so it can be off by four half-units (#680)
    within = _unit(view.decimals) * (4 if view.derived else 1)
    if view.total is not None and abs(view.total - revenue) > within:
        notes.append(
            {
                "code": "total_not_warren_revenue",
                "params": {"tag": view.tag, "total": view.total, "revenue": revenue},
            }
        )
    intersegment = _include_intersegment(view, inside, split is not None, chosen, roles)
    return {
        "axis": view.axis,
        "qualified_axis": qualified,
        "kind": kind,
        "tag": view.tag,
        "total": view.total,
        "adds_up": split is not None,
        "tolerance": split_tolerance(len(split), view.decimals) if split else None,
        "split_difference": (
            view.total - sum(view.members[m] for m in split)
            if split and view.total is not None
            else None
        ),
        # a derived quarter's figures each carry four roundings; the split search allows one
        "tolerance_basis": (
            ("derived_one_unit_per_figure" if view.derived else "filed") if split else None
        ),
        "gap": gap,
        "reconciled": reconciled,
        "outside_sales": view.outside_sales,
        "members_include_intersegment": intersegment[0],
        "intersegment_evidence": intersegment[1],
        "intersegment_evidence_name": intersegment[2],
        "reconciling_items": [
            {
                "item": i,
                "value": v,
                "in_reconciliation": i in chosen,
                "role": roles.get(i),
                "derived": view.derived,
                "filing": (
                    _filing_dict(view.filing, company_cik)
                    if view.filing and not view.sources
                    else None
                ),
                "derived_from": (
                    _item_parts(view, i, fiscal_year, company_cik) if view.sources else None
                ),
            }
            # largest first by size, so eliminations are not last (#703 item 3)
            for i, v in sorted(view.items.items(), key=lambda kv: (-abs(kv[1]), kv[0]))
        ],
        "decimals": view.decimals,
        "derived": view.derived,
        "formula_id": Q4_FORMULA if view.sources else None,
        "derived_from": (_derived_from(view, fiscal_year, company_cik) if view.sources else None),
        "presentation": (
            _presentation_dict(view, fiscal_year, company_cik, newest_members)
            if view.sources
            else None
        ),
        "filing": _filing_dict(view.filing, company_cik) if view.filing else None,
        "members": members,
        "notes": notes,
    }


INTERSEGMENT_EVIDENCE = (  # #722 item 2: which test set `members_include_intersegment`
    "outside_sales",  # false: the members are sales to outside customers, as filed
    "no_elimination",  # false: the members add up to the total with no elimination among them
    "intersegment_elimination_member",  # true: they add up with an IntersegmentElimination member
    "elimination_member",  # true: they add up with another "...Elimination..." member
    "intersegment_elimination_item",  # true: an IntersegmentElimination item closes the gap
    "other_elimination_item",  # true: another reconciling item named "...Elimination..." does
)


def _include_intersegment(
    view: AxisView, in_split: Iterable[str], adds_up: bool, chosen: list[str], roles: dict[str, str]
) -> tuple[bool | None, str | None, str | None]:
    """Whether a segment axis's members include sales to other segments (#708 item 1), which
    test said so and the filed name it rests on (#722 item 2, `INTERSEGMENT_EVIDENCE`).

    True when the filing's own elimination closes the gap or sits in the split: a member or
    item named `IntersegmentElimination` first (it names sales between segments), then any
    whose filed name holds "Elimination" (eliminations of any kind, such as Coca-Cola's
    `ConsolidationEliminations` item or `Eliminations` member, or a line mixing corporate items
    and eliminations). Names are compared as filed, without a namespace: the FSN text carries
    none. False when the members are outside sales or add up with no elimination among them;
    (None, None, None) when not known, and for other axes. Only the axis's own members and its
    one-axis `ConsolidationItems` items are looked at, so an elimination filed on another axis
    cannot set it."""
    if AXES[view.axis][0] != "segment":
        return None, None, None
    if view.outside_sales:
        return False, "outside_sales", None
    if adds_up:
        # an elimination filed as a member of the axis nets the others' sales to one another
        # inside the split, so the other members are gross
        named = sorted(m for m in in_split if ELIMINATION in m)
        if INTERSEGMENT in named:
            return True, "intersegment_elimination_member", INTERSEGMENT
        if named:
            return True, "elimination_member", named[0]
        return False, "no_elimination", None
    reconciling = sorted(i for i in chosen if roles.get(i) == "reconciling")
    if INTERSEGMENT in reconciling:
        return True, "intersegment_elimination_item", INTERSEGMENT
    named = [i for i in reconciling if ELIMINATION in i]
    if named:
        return True, "other_elimination_item", named[0]
    return None, None, None


def _left_out(rows: list[Row], used: Collection[tuple[str, str]] = frozenset()) -> list[str]:
    """The axes and pairs not shown, in the newest filing that reports the period. `used`:
    (accession, segments) of the halves a shown segment was summed from (#708 item 1)."""
    if not rows:
        return []
    newest = max(rows, key=_order).accession_no
    return sorted(
        {
            r.segments
            for r in rows
            if r.accession_no == newest
            and r.segments
            and shown_axis(r.segments) is None
            and (r.accession_no, r.segments) not in used
        }
    )


def _others(
    history: dict[str, list[FiledPeriod]], rows: list[Row], axis: str, period: Period
) -> list[FiledPeriod]:
    """The axis's filed periods other than `period`: the evidence a subtotal is checked on."""
    if axis not in history:
        history[axis] = filed_periods(rows, axis)
    window = timedelta(days=LABEL_DAYS)
    return [
        p
        for p in history[axis]
        if not (p.quarters == period.quarters and abs(p.period_end - period.period_end) <= window)
    ]


def _period_dict(
    period: Period,
    periods: list[Period],
    rows: list[Row],
    cik: str,
    ticker: str,
    as_of: date,
    skips: Iterable[Skip] = (),
    history: dict[str, list[FiledPeriod]] | None = None,
) -> dict:
    mine = _in_period(rows, period)
    axes, notes = [], []
    used: set[tuple[str, str]] = set()
    history = {} if history is None else history
    for axis in AXES:
        view = axis_view(mine, axis)
        if view is None and period.fiscal_period == "Q4":
            fy = _find(periods, period.fiscal_year, "FY")
            qs = [_find(periods, period.fiscal_year, q) for q in ("Q1", "Q2", "Q3")]
            if fy is None or not _filings_on_axis(_in_period(rows, fy), axis):
                continue  # the year has no split on this axis: nothing to derive, nothing to say
            found_qs = [q for q in qs if q is not None]
            code: str | None
            if len(found_qs) < len(qs):
                code = "q4_missing_quarter"
            else:
                view, code = derive_q4(
                    _in_period(rows, fy),
                    [_in_period(rows, q) for q in found_qs],
                    axis,
                    [fy.revenue, *(q.revenue for q in found_qs)],
                )
            if view is None:
                notes.append({"code": code, "params": {"axis": axis}})
                continue
        if view is not None:
            used |= {(h.accession_no, h.segments) for hs in view.summed.values() for h in hs}
            newest = None
            if view.derived:
                on_axis = _filings_on_axis(rows, axis)
                accession = on_axis[-1].accession_no
                own = _own_period_rows(rows, axis, accession)
                newest = set(_filing_view(own, axis, accession).members)
            others = _others(history, rows, axis, period)
            axes.append(_axis_dict(view, period.revenue, cik, period.fiscal_year, newest, others))
    return {
        "ticker": ticker.upper(),
        "cik": cik,
        "fiscal_year": period.fiscal_year,
        "fiscal_period": period.fiscal_period,
        "period": period.label,
        "period_start": period.period_start.isoformat() if period.period_start else None,
        "period_end": period.period_end.isoformat(),
        "days": period.days,
        "as_of": as_of.isoformat(),
        "currency": "USD",
        "revenue": period.revenue,
        "axes": axes,
        "left_out": _left_out(mine, used),
        "not_read": _not_read(mine, list(skips), period),
        "notes": notes,
    }


def _find(periods: list[Period], fiscal_year: int, fiscal_period: str) -> Period | None:
    return next(
        (p for p in periods if p.fiscal_year == fiscal_year and p.fiscal_period == fiscal_period),
        None,
    )


def _as_of(as_of: date | str | None, now: Callable[[], datetime]) -> date:
    if as_of is None:
        return last_ended_day(now())
    return as_of if isinstance(as_of, date) else date.fromisoformat(as_of)


def revenue_parts(
    conn: sqlite3.Connection,
    ticker: str,
    fiscal_year: int,
    fiscal_period: str,
    as_of: date | str | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict:
    """Revenue by segment, product and region for one fiscal quarter or year, as known on
    `as_of` (default: the last day ended in New York)."""
    day = _as_of(as_of, now)
    cik, ciks = _company_ciks(conn, ticker)
    periods = warren_periods(conn, cik, day)
    period = _find(periods, fiscal_year, fiscal_period)
    if period is None:
        raise RevenuePartsError(
            "no_revenue_period",
            f"{ticker} has no revenue for FY{fiscal_year} {fiscal_period} as of {day}",
            fiscal_year=fiscal_year,
            fiscal_period=fiscal_period,
            as_of=day.isoformat(),
        )
    rows = _rows(conn, ciks, day)
    skips = _skips(conn, ciks, day)
    history: dict[str, list[FiledPeriod]] = {}
    result = _period_dict(period, periods, rows, cik, ticker, day, skips, history)
    earlier = _find(periods, fiscal_year - 1, fiscal_period)
    previous = (
        _period_dict(earlier, periods, rows, cik, ticker, day, skips, history) if earlier else None
    )
    _with_changes(result, period, previous, earlier, _Context(rows, cik, history))
    _series_names([result])  # one period: every member's `series_member` is its filed name
    return {**result, "rows_outside_fiscal_periods": _outside(rows, periods)}


def _series_names(results: list[dict]) -> None:
    """Set `series_member` on every member of a series: its filed name, or, for a member the
    series' periods spell differently (`spelling_key`), the spelling of the newest period that
    uses one (#727), so one member keeps one name, place and colour across the series. A key
    that any one period gives twice on one axis is two members, each under its own name.
    "Newest" is the series' period order (by period end), not the filing date (#732 item 2):
    where a later filing restates an earlier period, the earlier period's spelling still loses to
    a later period's."""
    for name in {a["axis"] for r in results for a in r["axes"]}:
        newest: dict[str, str] = {}
        twice: set[str] = set()
        for result in results:  # oldest first, so the last spelling seen is the newest
            for axis in (a for a in result["axes"] if a["axis"] == name):
                keys = [spelling_key(m["member"]) for m in axis["members"]]
                twice |= {k for k in keys if keys.count(k) > 1}
                for member, key in zip(axis["members"], keys, strict=True):
                    newest[key] = member["member"]
        for result in results:
            for axis in (a for a in result["axes"] if a["axis"] == name):
                for member in axis["members"]:
                    key = spelling_key(member["member"])
                    member["series_member"] = member["member"] if key in twice else newest[key]


def _member_order(results: list[dict]) -> dict[str, list[str]]:
    """Per axis, every member (`series_member`) in one order across the series: newest period
    first, then by size within a period, so a member keeps its place (and colour) in every
    chart."""
    order: dict[str, list[str]] = {}
    for result in reversed(results):
        for axis in result["axes"]:
            seen = order.setdefault(axis["axis"], [])
            seen.extend(
                m["series_member"] for m in axis["members"] if m["series_member"] not in seen
            )
    return order


def _members_change(results: list[dict]) -> list[dict]:
    """Each axis's first period (quarters and years apart) whose member set (`series_member`,
    so a respelling is no change, #727) differs from the period before it on that axis."""
    notes = []
    for years in (False, True):
        chain = [r for r in results if (r["fiscal_period"] == "FY") == years]
        last: dict[str, tuple[str, set]] = {}
        for result in chain:
            for axis in result["axes"]:
                members = {m["series_member"] for m in axis["members"]}
                before = last.get(axis["axis"])
                if before is not None and before[1] != members:
                    notes.append(
                        {
                            "code": "members_change",
                            "params": {
                                "axis": axis["axis"],
                                "period": result["period"],
                                "previous_period": before[0],
                                "added": sorted(members - before[1]),
                                "removed": sorted(before[1] - members),
                            },
                        }
                    )
                last[axis["axis"]] = (result["period"], members)
    return notes


CHANGE_NOTE_CODES = (  # #683: why a change figure is missing or must be read with care
    "no_previous_period",  # change note: Warren reads no revenue for the period a year earlier
    "no_previous_axis",  # change note: the year-earlier period has no split on this axis
    "previous_basis_differs",  # change note: a recast lies between the two splits: no part changes
    "previous_from_other_filing",  # change note: the year earlier is read from another filing
    "member_renamed",  # change note: a year-earlier member is compared under its newer name
    "no_previous_total",  # change note: a total is missing: no total change, shares
    "previous_total_not_positive",  # change note: no total growth or contributions
    "total_change_within_rounding",  # change note: the total moved within rounding: no shares
    "members_change",  # change note: members added or removed; parts no longer cover the change
    "split_not_in_both",  # change note: one period's parts do not add up to its total
    "offsetting_changes",  # change note: a part moved against the total, or more than all of it
    "previous_not_positive",  # member change note: no growth over a zero or negative base
    "rename_clash",  # change note: two filed names share one newest name: each kept as filed
    "rename_conflict",  # change note: a contradictory relabel was not applied: each kept as filed
    "period_length_differs",  # change note: lengths 3+ days apart (a 14-week quarter, a moved end)
    "reconciled_in_one_year",  # change note: the filing's items close the gap in one year only
    "intersegment_basis_differs",  # change note: one year's segments include intersegment sales
)
# rename_clash params {newest, members (the filed names, sorted), side ("current"|"previous")};
# rename_conflict params {members (the removed and added filed names a contradictory relabel
# connects, sorted; two or more), filed_at (the newest day that relabelled them so, ISO)} (#714)
# period_length_differs is the reported figures' note (`domains.analysis.reported`), same rule
# and params: {days, prior_days} (both ends counted), when they differ by LENGTH_NOTE_DAYS or more
# reconciled_in_one_year params {reconciled, previous_reconciled, reason (the split_not_reconciled
# reason of the side that does not reconcile)}, when neither side adds up (#703 item 9)
# intersegment_basis_differs params {gross ("current"|"previous": the side whose members include
# sales to other segments)}; no part's change is given, as for previous_basis_differs (#708)
# member_renamed sits on the axis change and on the renamed member's change, with params
# {member (the name now), filed_as (the name a year earlier)}


class _Context:
    """What reading a year-earlier split needs, with each axis's recasts and renames read once."""

    def __init__(self, rows: list[Row], cik: str, history: dict[str, list[FiledPeriod]]):
        self.rows, self.cik, self.history = rows, cik, history
        self._axes: dict[str, tuple] = {}

    def _read(self, axis: str) -> tuple:
        if axis not in self._axes:
            groups: dict[tuple[date, int], list[Row]] = defaultdict(list)
            for r in self.rows:
                groups[(r.period_end, r.quarters)].append(r)
            histories = [h for g in groups.values() if (h := _history(g, axis))]
            self._axes[axis] = (
                _recasts(histories),
                _renames(histories),
                _rename_conflicts(histories),
            )
        return self._axes[axis]

    def recasts_and_renames(self, axis: str) -> tuple[list[date], dict[str, str]]:
        recasts, renames, _ = self._read(axis)
        return recasts, renames

    def rename_conflicts(self, axis: str) -> list[tuple[date, list[str]]]:
        return self._read(axis)[2]


def _comparative(axis: dict, period: Period, earlier: Period, ctx: _Context) -> dict | None:
    """The year-earlier split from the newest filing that gives this period's split as shown
    (same members, each value within rounding) and the year earlier beside it, read by the same
    rules: one table, one basis. None when no filing does (a derived Q4 never has one)."""
    if axis["derived"] or axis["filing"] is None:
        return None
    name = axis["axis"]
    shown = {m["member"]: m["value"] for m in axis["members"]}
    mine, theirs = _in_period(ctx.rows, period), _in_period(ctx.rows, earlier)
    previous = {r.accession_no for r in _filings_on_axis(theirs, name)}
    for filing in reversed(_filings_on_axis(mine, name)):
        if filing.accession_no not in previous:
            continue
        view = _filing_view(mine, name, filing.accession_no)
        if view.tag != axis["tag"] or not _same(
            view, replace(view, members=shown, decimals=axis["decimals"])
        ):
            continue
        before = _filing_view(theirs, name, filing.accession_no)
        if before.tag != view.tag:
            continue  # each column picks its own tag; a pair is one tag (gatekeeper)
        others = _others(ctx.history, ctx.rows, name, earlier)
        return _axis_dict(before, earlier.revenue, ctx.cik, earlier.fiscal_year, None, others)
    return None


def _first_items(previous: dict, earlier: Period, ctx: _Context) -> dict[str, float] | None:
    """The reconciling items the year earlier's first filing on the axis gave, on the same tag,
    to check a later filing's comparative column against (#703 item 9, analyst: Caterpillar's
    Q2 2026 10-Q gave Q2 2025's eliminations another sign than its own 10-Q). None when that
    first filing is the comparative's own or reads another tag."""
    theirs = _in_period(ctx.rows, earlier)
    filings = _filings_on_axis(theirs, previous["axis"])
    if not filings or filings[0].accession_no == previous["filing"]["accession_no"]:
        return None
    first = _filing_view(theirs, previous["axis"], filings[0].accession_no)
    return dict(first.items) if first.tag == previous["tag"] else None


def _read_on(axis: dict) -> date:
    """The date a split's basis is fixed: its filing, or a derived Q4's presentation cut-off."""
    if axis["derived"]:
        return date.fromisoformat(axis["presentation"]["as_of"])
    return date.fromisoformat(axis["filing"]["filed_at"])


def _rounding(axis: dict) -> float:
    """The rounding a total may carry: half a unit, four for a derived total (#680)."""
    return _unit(axis["decimals"]) * (4 if axis["derived"] else 1)


def _member_change(value: float, before: float, previous_total, total_change, basis_ok) -> dict:
    notes = []
    amount = growth = contribution = share = None
    if basis_ok:
        amount = fm.difference(value, before)
        if before > 0:
            growth = fm.growth(value, before)
        else:
            notes.append({"code": "previous_not_positive", "params": {"previous_value": before}})
        if previous_total is not None and previous_total > 0:
            contribution = fm.growth_contribution(value, before, previous_total)
        if total_change is not None:
            share = fm.share_of_change(amount, total_change)
    return {
        "previous_value": before,
        "amount": amount,
        "growth": growth,
        "contribution": contribution,
        "share_of_change": share,
        "notes": notes,
    }


def _rename_clashes(names: list[str], renames: dict[str, str]) -> dict[str, list[str]]:
    """Each newest name two or more filed names in one period map to (`_renames`), with those
    names: the renames `_newest_names` cannot apply there, so each keeps its own (#696)."""
    target = {n: renames.get(n, n) for n in names}
    groups: dict[str, list[str]] = defaultdict(list)
    for n, t in target.items():
        groups[t].append(n)
    return {t: sorted(g) for t, g in sorted(groups.items()) if len(g) > 1}


def _newest_names(names: list[str], renames: dict[str, str]) -> dict[str, str]:
    """Each filed name under its newest name (`_renames`), unless that name is filed beside it
    or two names would share it: then it keeps its own."""
    target = {n: renames.get(n, n) for n in names}
    clash = {t for t in target.values() if list(target.values()).count(t) > 1}
    return {n: t if t == n or (t not in names and t not in clash) else n for n, t in target.items()}


def _conflict_notes(
    conflicts: list[tuple[date, list[str]]],
    removed: list[str],
    added: list[str],
    was_key: dict[str, str],
    now_key: dict[str, str],
) -> list[dict]:
    """`rename_conflict` notes (#714): for each group of names a contradictory relabel left
    unrenamed (`_rename_conflicts`), the removed and added names it touches, filed or under
    their newest name (a consistent rename Z -> A before a swap A <-> B leaves Z filed), when it
    touches both sides. One note per set of names, dated by the newest day that holds it: each
    later filing repeats last year's comparatives, so one contradiction recurs on several days."""
    newest: dict[tuple[str, ...], date] = {}
    for day, names in conflicts:
        group = set(names)
        gone = [n for n in removed if n in group or was_key.get(n) in group]
        new = [n for n in added if n in group or now_key.get(n) in group]
        if gone and new:
            key = tuple(sorted(set(gone + new)))
            newest[key] = max(day, newest.get(key, day))
    return [
        {"code": "rename_conflict", "params": {"members": list(k), "filed_at": d.isoformat()}}
        for k, d in sorted(newest.items())
    ]


def add_changes(
    axis: dict,
    previous: dict,
    previous_period: dict,
    ctx: _Context,
    comparative: bool = False,
    first_items: dict[str, float] | None = None,
) -> None:
    """Set `change` on one axis and its members against the same axis a year earlier (#683).

    `previous` is the year-earlier split from a filing that gives `axis`'s split as shown beside
    it (`comparative`), else the year-earlier period's own reading; then a recast between the
    two filings means the parts are on different bases, so no part's change is given (members
    can keep their names across a reorganisation: Microsoft's segments in fiscal 2025)."""
    notes = []
    recasts, renames = ctx.recasts_and_renames(axis["axis"])
    same = None if axis["derived"] or previous["derived"] else comparative
    between = []
    if not same:
        low, high = sorted((_read_on(previous), _read_on(axis)))
        between = [d.isoformat() for d in recasts if low < d <= high]
        code = "previous_basis_differs" if between else "previous_from_other_filing"
        params: dict[str, object] = {"read_on": _read_on(axis).isoformat()}
        params["previous_read_on"] = _read_on(previous).isoformat()
        if between:
            params["recasts"] = between
        notes.append({"code": code, "params": params})
    # one year's segments include sales to other segments and the other's do not (#708 item 1:
    # Exxon's 10-Qs of 2022-23 gave outside sales, its filings since 2025 gross revenue)
    gross = axis.get("members_include_intersegment")
    previous_gross = previous.get("members_include_intersegment")
    mixed = gross is not None and previous_gross is not None and gross != previous_gross
    if mixed:
        notes.append(
            {
                "code": "intersegment_basis_differs",
                "params": {"gross": "current" if gross else "previous"},
            }
        )
    basis_ok = not between and not mixed
    # both sides under their newest names, so a relabel on either side matches (gatekeeper)
    now_key = _newest_names([m["member"] for m in axis["members"]], renames)
    was_key = _newest_names([m["member"] for m in previous["members"]], renames)
    by_key = {was_key[m["member"]]: m for m in previous["members"]}
    matched = {
        m["member"]: by_key[now_key[m["member"]]]
        for m in axis["members"]
        if now_key[m["member"]] in by_key
    }
    seen = {now_key[n] for n in matched}
    added = sorted(set(now_key) - set(matched))
    removed = sorted(n for n, k in was_key.items() if k not in seen)
    filed_as = {n: old["member"] for n, old in matched.items() if old["member"] != n}
    notes.extend(_rename_note(n, old) for n, old in sorted(filed_as.items()))
    for side, members in (("current", axis["members"]), ("previous", previous["members"])):
        clashes = _rename_clashes([m["member"] for m in members], renames)
        notes.extend(
            {"code": "rename_clash", "params": {"newest": t, "members": g, "side": side}}
            for t, g in clashes.items()
        )
    total, previous_total = axis["total"], previous["total"]
    total_change = total_growth = None
    shares_change = None  # the total change shares are taken of; None when they mean nothing
    if total is None or previous_total is None:
        notes.append({"code": "no_previous_total", "params": {}})
    else:
        total_change = fm.difference(total, previous_total)
        if previous_total > 0:
            total_growth = fm.growth(total, previous_total)
        else:
            notes.append({"code": "previous_total_not_positive", "params": {}})
        allowed = _rounding(axis) + _rounding(previous)
        if abs(total_change) <= allowed:
            notes.append(
                {
                    "code": "total_change_within_rounding",
                    "params": {"total_change": total_change, "allowed": allowed},
                }
            )
        else:
            shares_change = total_change
    if added or removed:
        notes.append({"code": "members_change", "params": {"added": added, "removed": removed}})
    notes.extend(
        _conflict_notes(ctx.rename_conflicts(axis["axis"]), removed, added, was_key, now_key)
    )
    if not (axis["adds_up"] and previous["adds_up"]):
        notes.append(
            {
                "code": "split_not_in_both",
                "params": {"adds_up": axis["adds_up"], "previous_adds_up": previous["adds_up"]},
            }
        )
    in_split = {m["member"] for m in axis["members"] if m["in_split"]}
    previous_split = {was_key[m["member"]] for m in previous["members"] if m["in_split"]}
    # the in-split members' contributions add up to the total's growth (and their shares to 1)
    parts_add_up = (
        basis_ok
        and axis["adds_up"]
        and previous["adds_up"]
        and {now_key[n] for n in in_split} == previous_split
    )
    offsetting = []
    for member in axis["members"]:
        name = member["member"]
        if name not in matched:
            member["change"] = None
            continue
        old = matched[name]
        member["change"] = _member_change(
            member["value"], old["value"], previous_total, shares_change, basis_ok
        )
        member["change"]["previous_derived_from"] = old["derived_from"]
        if name in filed_as:
            member["change"]["notes"].append(_rename_note(name, filed_as[name]))
        share = member["change"]["share_of_change"]
        if name in in_split and share is not None and not 0 <= share <= 1:
            offsetting.append(name)
    if offsetting:
        notes.append({"code": "offsetting_changes", "params": {"members": offsetting}})
    removed_items, gap_change = _items_change(
        axis, previous, first_items, basis_ok, not (added or removed), notes
    )
    axis["change"] = {
        "previous_period": previous_period["period"],
        "previous_period_end": previous_period["period_end"],
        "previous_period_start": previous_period["period_start"],
        "previous_days": previous_period["days"],
        "previous_filing": previous["filing"],
        "previous_derived_from": previous["derived_from"],
        "previous_presentation": previous["presentation"],
        "same_filing": same,
        "previous_total": previous_total,
        "total_change": total_change,
        "total_growth": total_growth,
        "parts_add_up": bool(parts_add_up),
        "added": added,
        "removed": removed,
        "removed_members": [
            {"member": m["member"], "previous_value": m["value"]}
            for m in previous["members"]
            if m["member"] in removed
        ],
        "previous_gap": previous["gap"],
        "gap_change": gap_change,
        "previous_reconciled": previous["reconciled"],
        "removed_items": removed_items,
        "notes": notes,
    }


def _unreconciled_reason_of(axis: dict) -> str | None:
    note = next((n for n in axis["notes"] if n["code"] == "split_not_reconciled"), None)
    return note["params"]["reason"] if note else None


ITEM_CHANGE_NOTE_CODES = (  # #703 item 9: why an item's change amount is missing
    "item_not_reconciling",  # item note: a sum or netted item in either year: counted elsewhere
    "previous_item_differs",  # item note: the year earlier's own filing gave another value
)
# item_not_reconciling params {role, previous_role}; previous_item_differs params
# {previous_value (the comparative column's), own_value (the year earlier's own filing's), allowed}


def _item_change(item: dict, old: dict, own: float | None, basis_ok: bool, allowed: float) -> dict:
    """One item against the same item a year earlier (#703 item 9). The amount is given only
    when the item explains the gap in its own right in both years (role `reconciling`: a sum of
    segments or of items, or an elimination already netted out of the members, would count
    money that sits in the members), when no recast lies between, and when the year earlier's
    own filing gives the same value (a later filing's comparative column can differ: a sign
    flipped, analyst)."""
    notes = []
    if item["role"] != "reconciling" or old["role"] != "reconciling":
        notes.append(
            {
                "code": "item_not_reconciling",
                "params": {"role": item["role"], "previous_role": old["role"]},
            }
        )
    if own is not None and abs(own - old["value"]) > allowed:
        notes.append(
            {
                "code": "previous_item_differs",
                "params": {
                    "previous_value": old["value"],
                    "own_value": own,
                    "allowed": allowed,
                },
            }
        )
    return {
        "previous_value": old["value"],
        "amount": (fm.difference(item["value"], old["value"]) if basis_ok and not notes else None),
        "previous_in_reconciliation": old["in_reconciliation"],
        "previous_role": old["role"],
        "notes": notes,
    }


def _items_change(
    axis: dict,
    previous: dict,
    first_items: dict[str, float] | None,
    basis_ok: bool,
    same_members: bool,
    notes: list[dict],
):
    """Each reconciling item against the same item a year earlier, the gap's change, and
    `reconciled_in_one_year` when the filing's items close the gap in one year only (#703 item
    9). Items are matched by name (no rename map: a relabelled item reads as removed and
    added). An amount only, no growth (eliminations are negative) and no share (shares are of
    the split's members). `first_items` are the items the year earlier's first filing gave, when
    `previous` is a later filing's comparative column. The gap's change needs the same members
    on both sides. Returns the removed items and the gap's change."""
    before = {i["item"]: i for i in previous["reconciling_items"]}
    own_items = first_items or {}
    allowed = _rounding(axis) + _rounding(previous)
    for item in axis["reconciling_items"]:
        old = before.get(item["item"])
        item["change"] = (
            None
            if old is None
            else _item_change(item, old, own_items.get(item["item"]), basis_ok, allowed)
        )
    now = {i["item"] for i in axis["reconciling_items"]}
    removed_items = [
        {"item": i["item"], "previous_value": i["value"]}
        for i in previous["reconciling_items"]  # already largest first by size
        if i["item"] not in now
    ]
    gap, previous_gap = axis["gap"], previous["gap"]
    # a member that became an item (or the reverse) moves the gap with no money moving
    gap_change = (
        fm.difference(gap, previous_gap)
        if basis_ok and same_members and gap is not None and previous_gap is not None
        else None
    )
    sides = (axis["reconciled"], previous["reconciled"])
    if None not in sides and sides[0] != sides[1]:
        off = axis if not sides[0] else previous
        notes.append(
            {
                "code": "reconciled_in_one_year",
                "params": {
                    "reconciled": sides[0],
                    "previous_reconciled": sides[1],
                    "reason": _unreconciled_reason_of(off),
                },
            }
        )
    return removed_items, gap_change


def _period_length_note(period: Period, earlier: Period | None) -> dict | None:
    """`period_length_differs` when the two periods' lengths differ by LENGTH_NOTE_DAYS or more
    (a 14-week quarter against 13, a 53-week year against 52, an end moved by half a week,
    #700), with the reported figures' rule and params, so every view of one quarter agrees
    (#696, analyst). The change is still given, as reported. None when a start is unknown."""
    if earlier is None or period.days is None or earlier.days is None:
        return None
    if abs(period.days - earlier.days) < LENGTH_NOTE_DAYS:
        return None
    return {
        "code": "period_length_differs",
        "params": {"days": period.days, "prior_days": earlier.days},
    }


def _with_changes(
    result: dict,
    period: Period,
    previous: dict | None,
    earlier: Period | None,
    ctx: _Context,
) -> dict:
    """`change` on every axis and member of one period's result, against `previous` (the same
    fiscal period a year earlier, `earlier`), or a note on the axis saying why there is none."""
    own = {a["axis"]: a for a in previous["axes"]} if previous else {}
    for axis in result["axes"]:
        before = _comparative(axis, period, earlier, ctx) if earlier else None
        if previous is not None and (before is not None or axis["axis"] in own):
            add_changes(
                axis,
                before or own[axis["axis"]],
                previous,
                ctx,
                before is not None,
                (
                    _first_items(before, earlier, ctx)
                    if before is not None and earlier is not None
                    else None
                ),
            )
            note = _period_length_note(period, earlier)
            if note is not None:
                axis["change"]["notes"].append(note)
            continue
        for member in axis["members"]:
            member["change"] = None
        for item in axis["reconciling_items"]:
            item["change"] = None
        code = "no_previous_axis" if previous else "no_previous_period"
        axis["change"] = {
            "previous_period": previous["period"] if previous else None,
            "previous_period_end": previous["period_end"] if previous else None,
            "previous_period_start": previous["period_start"] if previous else None,
            "previous_days": previous["days"] if previous else None,
            "previous_filing": None,
            "previous_derived_from": None,
            "previous_presentation": None,
            "same_filing": None,
            "previous_total": None,
            "total_change": None,
            "total_growth": None,
            "parts_add_up": False,
            "added": [],
            "removed": [],
            "removed_members": [],
            "previous_gap": None,
            "gap_change": None,
            "previous_reconciled": None,
            "removed_items": [],
            "notes": [{"code": code, "params": {}}],
        }
    return result


def revenue_parts_series(
    conn: sqlite3.Connection,
    ticker: str,
    as_of: date | str | None = None,
    years: int = 5,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict:
    """Every fiscal quarter and year in the last `years` fiscal years Warren reads revenue for,
    each split as `revenue_parts` gives it, with one member order per axis and the periods where
    the members change."""
    day = _as_of(as_of, now)
    cik, ciks = _company_ciks(conn, ticker)
    periods = warren_periods(conn, cik, day)
    if not periods:
        raise RevenuePartsError(
            "no_revenue_period", f"{ticker} has no revenue as of {day}", as_of=day.isoformat()
        )
    last_year = max(p.fiscal_year for p in periods)
    chosen = [p for p in periods if p.fiscal_year > last_year - years]
    rows = _rows(conn, ciks, day)
    skips = _skips(conn, ciks, day)
    history: dict[str, list[FiledPeriod]] = {}  # each axis's filed periods, read once
    read: dict[tuple[int, str], dict] = {}

    def result(p: Period) -> dict:
        key = (p.fiscal_year, p.fiscal_period)
        if key not in read:
            read[key] = _period_dict(p, periods, rows, cik, ticker, day, skips, history)
        return read[key]

    results = [result(p) for p in chosen]
    # each period against the same one a year earlier, read for the comparison only when it is
    # before the first year shown (#683); computed after every period is read, never in place
    earlier = {(p.fiscal_year, p.fiscal_period): _find(periods, p.fiscal_year - 1, p.fiscal_period)
               for p in chosen}  # fmt: skip
    previous = {k: result(e) if e else None for k, e in earlier.items()}
    ctx = _Context(rows, cik, history)
    for p, r in zip(chosen, results, strict=True):
        key = (p.fiscal_year, p.fiscal_period)
        _with_changes(r, p, previous[key], earlier[key], ctx)
    _series_names(results)
    return {
        "ticker": ticker.upper(),
        "cik": cik,
        "as_of": day.isoformat(),
        "years": years,
        "currency": "USD",
        "member_order": _member_order(results),
        "notes": _members_change(results),
        "rows_outside_fiscal_periods": _outside(rows, periods),
        "periods": results,
    }
