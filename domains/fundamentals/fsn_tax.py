"""The income tax rate reconciliation as the 10-K presents it, from the SEC's Financial Statement
and Notes data sets (backlog #943).

#939 read the reconciliation from EDGAR's company facts and hit three limits of that source: a
line a company tags with its own (custom) tag is dropped (Apple FY2024's EU State Aid charge),
a credit line's sign cannot be told apart (some filers enter the printed sign), and a fact
tagged in a sentence looks like a table line (J&J FY2023). The FSN data sets keep every fact of
a filing, custom tags and XBRL axes included, and the filing's presentation (`pre.tsv`): which
facts sit in which report, in what order, with the filer's label and whether the label prints
the value negated (`negating`, the SEC renderer's reading when the data set was published).

This adapter (Decision 11: sources behind adapters) keeps, for the universe's 10-K and 10-K/A
filings, every report that presents a statutory line, its calculation arcs and its full-year
values, and builds the tables: the lines between the statutory line and the total, as the
filing presents them. It stores only a filtered cache under data/raw/edgar/fsn/tax/ and changes
no reading rule. The SEC's `filed` date on each filing makes the tables point in time.

All HTTP goes through `fsn_client.Downloader`, so tests pass a fake one.
"""

import gzip
import io
import json
import os
import tempfile
import zipfile
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from domains.fundamentals.fsn_client import (
    FILE_URL,
    FSN_DIR,
    Downloader,
    FsnError,
    _sha256,
    file_period,
)

TAX_DIR = FSN_DIR / "tax"
FORMS = frozenset({"10-K", "10-K/A"})  # a 10-Q has no annual reconciliation
STATUTORY_AMOUNT = "IncomeTaxReconciliationIncomeTaxExpenseBenefitAtFederalStatutoryIncomeTaxRate"
STATUTORY_PERCENT = "EffectiveIncomeTaxRateReconciliationAtFederalStatutoryIncomeTaxRate"
STATUTORY = {STATUTORY_AMOUNT: "amount", STATUTORY_PERCENT: "percent"}
TOTAL = {
    "amount": "IncomeTaxExpenseBenefit",
    "percent": "EffectiveIncomeTaxRateContinuingOperations",
}
UNITS = {"amount": ("USD",), "percent": ("pure", "Rate")}  # PG files some percents as Rate
NO_AXIS = "0x00000000"
# The smallest rounding a table is checked to: a million dollars, or a tenth of a point.
FLOOR = {"amount": 1e6, "percent": 0.001}
# The last quarterly file; monthly files follow (fsn_client.file_names reads both).
LAST_QUARTERLY = "2025-09"

SUB_COLUMNS = ("adsh", "cik", "form", "period", "fy", "fp", "filed")
REN_COLUMNS = ("adsh", "report", "shortname")
PRE_COLUMNS = ("adsh", "report", "line", "tag", "version", "plabel", "negating")
CAL_COLUMNS = ("adsh", "ptag", "pversion", "ctag", "cversion", "negative")
NUM_COLUMNS = ("adsh", "tag", "version", "ddate", "qtrs", "uom", "dimh", "dimn", "value", "dcml")
DIM_COLUMNS = ("dimhash", "segments")


@dataclass(frozen=True)
class TaxFiltered:
    """What one FSN zip gave for the universe's tax notes, and where it came from."""

    name: str
    url: str
    sha256: str
    size: int
    fetched_at: str
    ciks: list[int]
    subs: list[dict]
    rens: list[dict]
    pres: list[dict]
    cals: list[dict]
    nums: list[dict]
    dims: list[dict]

    def rows(self) -> dict[str, int]:
        return {k: len(getattr(self, k)) for k in ("subs", "rens", "pres", "cals", "nums", "dims")}


def _lines(archive: zipfile.ZipFile, member: str, keep: Callable[[str], bool]) -> Iterator[dict]:
    """The rows of one TSV whose first column passes `keep`, tested before the row is split (a
    `num.tsv` is over a gigabyte). The SEC's TSVs carry no quoting, one row per line."""
    with archive.open(member) as raw:
        text = io.TextIOWrapper(raw, encoding="utf-8", errors="replace", newline="")
        header = text.readline().rstrip("\r\n").split("\t")
        for line in text:
            if not keep(line[: line.find("\t")]):
                continue
            yield dict(zip(header, line.rstrip("\r\n").split("\t"), strict=False))


def filter_tax_zip(
    path: Path, ciks: Iterable[str | int]
) -> tuple[list[dict], list[dict], list[dict], list[dict], list[dict], list[dict]]:
    """The universe's 10-K and 10-K/A filings in one FSN zip, the reports that present a
    statutory line (their whole presentation and their names), the calculation arcs among
    their tags, the full-year USD and percent values of every tag they present, and those
    values' axes."""
    wanted = {int(c) for c in ciks}
    with zipfile.ZipFile(path) as archive:
        subs = [
            {k: r[k] for k in SUB_COLUMNS}
            for r in _lines(archive, "sub.tsv", lambda _: True)
            if r["form"] in FORMS and r["cik"].isdigit() and int(r["cik"]) in wanted
        ]
        filings = {s["adsh"] for s in subs}
        pres_all = [
            {k: r.get(k, "") for k in PRE_COLUMNS}
            for r in _lines(archive, "pre.tsv", filings.__contains__)
        ]
        reports = {(r["adsh"], r["report"]) for r in pres_all if r["tag"] in STATUTORY}
        pres = [r for r in pres_all if (r["adsh"], r["report"]) in reports]
        tags = {(r["adsh"], r["tag"], r["version"]) for r in pres}
        rens = [
            {k: r.get(k, "") for k in REN_COLUMNS}
            for r in _lines(archive, "ren.tsv", filings.__contains__)
            if (r["adsh"], r["report"]) in reports
        ]
        cals = [
            {k: r.get(k, "") for k in CAL_COLUMNS}
            for r in _lines(archive, "cal.tsv", filings.__contains__)
            if (r["adsh"], r["ptag"], r["pversion"]) in tags
        ]
        units = {u for kind in UNITS.values() for u in kind}
        nums = [
            {k: r.get(k, "") for k in NUM_COLUMNS}
            for r in _lines(archive, "num.tsv", filings.__contains__)
            if (r["adsh"], r["tag"], r["version"]) in tags
            and r.get("qtrs") == "4"
            and r.get("uom") in units
            and r.get("value", "") != ""
            and not r.get("coreg")  # a co-registrant's figure is not the company's own
        ]
        hashes = {n["dimh"] for n in nums}
        dims = [
            {k: r.get(k, "") for k in DIM_COLUMNS}
            for r in _lines(archive, "dim.tsv", hashes.__contains__)
        ]
    return subs, rens, pres, cals, nums, dims


def cached_path(name: str, cache_dir: Path = TAX_DIR) -> Path:
    return Path(cache_dir) / f"{name}.json.gz"


def read_cached(name: str, cache_dir: Path = TAX_DIR) -> TaxFiltered | None:
    path = cached_path(name, cache_dir)
    if not path.exists():
        return None
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return TaxFiltered(**json.load(f))


def _write_cached(filtered: TaxFiltered, cache_dir: Path) -> None:
    path = cached_path(filtered.name, cache_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "wb") as raw, gzip.open(raw, "wt", encoding="utf-8") as f:
        json.dump(filtered.__dict__, f)
    os.replace(tmp, path)


def fetch_tax_file(
    name: str,
    ciks: Iterable[str | int],
    download: Downloader,
    cache_dir: Path = TAX_DIR,
    refresh: bool = False,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> TaxFiltered:
    """One FSN zip, filtered for the tax notes and cached; the cached copy is used unless
    `refresh` or it was filtered for other companies. The zip is deleted once filtered."""
    wanted = sorted({int(c) for c in ciks})
    cached = None if refresh else read_cached(name, cache_dir)
    if cached is not None and cached.ciks == wanted:
        return cached
    url = FILE_URL.format(name=name)
    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=cache_dir, suffix=".zip.tmp")
    os.close(fd)
    zip_path = Path(tmp)
    try:
        fetched_at = now().strftime("%Y-%m-%dT%H:%M:%SZ")
        download(url, zip_path)
        try:
            subs, rens, pres, cals, nums, dims = filter_tax_zip(zip_path, wanted)
        except (zipfile.BadZipFile, KeyError) as exc:
            raise FsnError(f"{name}: not a readable FSN zip ({exc})") from exc
        filtered = TaxFiltered(
            name, url, _sha256(zip_path), zip_path.stat().st_size, fetched_at, wanted,
            subs, rens, pres, cals, nums, dims,
        )  # fmt: skip
    finally:
        zip_path.unlink(missing_ok=True)
    _write_cached(filtered, cache_dir)
    return filtered


def zip_for(filed: date, names: Iterable[str]) -> str | None:
    """The zip on the SEC's listing that holds a filing filed on `filed`: the quarter's file
    through 2025q3, the month's file since. None when the listing has no such file."""
    month = f"{filed.year}-{filed.month:02d}"
    if month <= LAST_QUARTERLY:
        quarter_end = (filed.month - 1) // 3 * 3 + 3
        want = f"{filed.year}-{quarter_end:02d}"
        quarterly = True
    else:
        want, quarterly = month, False
    for name in names:
        if file_period(name) == want and ("q" in name.split("_notes")[0]) == quarterly:
            return name
    return None


# --- The tables ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PresentedLine:
    """One counted line of a presented table: one tag's value for the year, or one member's."""

    tag: str
    version: str
    label: str  # the filer's label (plabel), with the member when the value is one member's
    negating: bool  # the label prints the value negated
    value: float  # as filed (num.tsv, the iXBRL sign applied)
    member: str = ""  # the axis and member, when the value is one member's

    @property
    def custom(self) -> bool:
        """A company's own tag: its version is the filing's accession, not a taxonomy."""
        return "/" not in self.version

    @property
    def presented(self) -> float:
        """The value as the table prints it."""
        return -self.value if self.negating else self.value


@dataclass(frozen=True)
class PresentedTable:
    """One filing's reconciliation for one fiscal year, as the filing presents it."""

    period_end: date
    accession_no: str
    form: str
    filed_at: date
    report: int
    report_name: str
    kind: str  # amount (USD) or percent (a share of pretax income)
    statutory: float
    total: float | None  # the table's own total line for the year
    lines: tuple[PresentedLine, ...]
    tolerance: float  # half a rounding unit per value, in the table's unit, at least FLOOR
    nested: tuple[str, ...] = ()  # sub-lines left out because their subtotal holds them
    unmatched: tuple[str, ...] = ()  # subtotals counted beside sub-lines they do not equal
    two_axis: tuple[str, ...] = ()  # values on two or more axes: not counted
    repeats: tuple[str, ...] = ()  # one fact filed twice with different values
    ambiguous: bool = False  # two reports tie for the year, or a repeat differs

    @property
    def presented_sum(self) -> float:
        return self.statutory + sum(line.presented for line in self.lines)

    @property
    def own_rest(self) -> float | None:
        """The total less the statutory line and the lines as printed, in the table's unit."""
        return None if self.total is None else self.total - self.presented_sum

    @property
    def adds_up(self) -> bool:
        rest = self.own_rest
        return rest is not None and abs(rest) <= self.tolerance


def _unit(dcml: str) -> float:
    """The rounding unit a value was filed to (`dcml` -6: millions; INF: exact)."""
    try:
        return 10.0 ** -int(dcml)
    except ValueError:
        return 0.0


def _ddate(text: str) -> date:
    return date(int(text[:4]), int(text[4:6]), int(text[6:8]))


def _member(segments: str) -> str:
    return segments.rstrip(";")


@dataclass
class _Values:
    """One filing's full-year values: tag, version -> year end -> {dimh: (value, dcml)}."""

    by_tag: dict[tuple[str, str], dict[date, dict[str, tuple[float, str, str]]]]
    repeats: dict[date, set[str]]


def _values(nums: list[dict], kind: str) -> _Values:
    units = UNITS[kind]
    by_tag: dict[tuple[str, str], dict[date, dict[str, tuple[float, str, str]]]] = {}
    repeats: dict[date, set[str]] = {}
    for n in nums:
        if n["uom"] not in units:
            continue
        year = _ddate(n["ddate"])
        held = by_tag.setdefault((n["tag"], n["version"]), {}).setdefault(year, {})
        value = float(n["value"])
        old = held.get(n["dimh"])
        if old is not None:
            if abs(old[0] - value) > 1e-9 * max(1.0, abs(value)):
                repeats.setdefault(year, set()).add(n["tag"])
            continue  # the same fact filed again (iprx): counted once
        held[n["dimh"]] = (value, n.get("dcml", ""), n.get("dimn", "0"))
    return _Values(by_tag, repeats)


def _line_values(
    tag: str, version: str, label: str, negating: bool,
    held: dict[str, tuple[float, str, str]], dims: dict[str, str], kind: str,
) -> tuple[list[PresentedLine], list[str], float]:  # fmt: skip
    """The counted values of one presented tag for one year (the design's member rule), the
    two-axis values named, and the rounding tolerance they add."""
    plain = held.get(NO_AXIS)
    members = {h: v for h, v in held.items() if h != NO_AXIS and v[2] == "1"}
    two_axis = [
        f"{tag} [{_member(dims.get(h, h))}]" for h, v in held.items() if v[2] not in ("0", "1")
    ]
    units = [_unit(v[1]) for v in held.values()]
    tol = max(0.5 * max(units, default=0.0) * (len(members) + 1), FLOOR[kind] / 2)

    def line(value: float, member: str = "") -> PresentedLine:
        text = f"{label} [{member}]" if member else label
        return PresentedLine(tag, version, text, negating, value, member)

    if not members:
        return ([line(plain[0])] if plain else []), two_axis, tol
    items = sorted((_member(dims.get(h, h)), v[0]) for h, v in members.items())
    total = sum(v for _, v in items)
    collapsed = items
    if len(items) >= 3:
        for name, value in items:
            if abs(value - (total - value)) <= tol and abs(value) > tol:
                collapsed = [(name, value)]  # a member that is the others' total
                break
    collapsed_sum = sum(v for _, v in collapsed)
    if plain is None:
        return [line(v, m) for m, v in collapsed], two_axis, tol
    if abs(plain[0] - collapsed_sum) <= tol or abs(plain[0] - total) <= tol:
        return [line(plain[0])], two_axis, tol  # the value with no axis is the members' total
    return [line(plain[0])] + [line(v, m) for m, v in collapsed], two_axis, tol


def _nest(
    lines: list[PresentedLine], arcs: dict[str, list[tuple[str, int]]], tol: float, runs: bool
) -> tuple[list[PresentedLine], list[str], list[str]]:
    """Subtotals among a table's lines: from the filer's calculation arcs when it filed them,
    and, with `runs`, the run of lines presented right after a line whose sum it equals. A
    subtotal equal to its sub-lines counts alone; one that is not is named and every line
    counts."""
    by_tag: dict[str, list[PresentedLine]] = {}
    for x in lines:
        by_tag.setdefault(x.tag, []).append(x)
    nested: set[str] = set()
    unmatched: list[str] = []
    for parent, children in arcs.items():
        present = [(c, w) for c, w in children if c in by_tag and c != parent]
        if parent not in by_tag or len(present) < 1 or parent in nested:
            continue
        value = sum(x.value for x in by_tag[parent])
        parts = sum(w * x.value for c, w in present for x in by_tag[c])
        # The parent holds its parts when it equals their weighted sum, or minus it: some
        # filers give every part a weight of -1 while the values add (J&J FY2025's credits).
        if min(abs(value - parts), abs(value + parts)) <= tol * (len(present) + 1):
            nested.update(c for c, _ in present)
        else:
            unmatched.append(parent)
    plain = [x for x in lines if x.tag not in nested]
    i = 0
    keep: list[PresentedLine] = []
    while i < len(plain):
        head = plain[i]
        keep.append(head)
        step = 1
        if runs and abs(head.presented) > tol and not head.member and head.tag not in arcs:
            running = 0.0
            for k in range(i + 1, len(plain)):
                running += plain[k].presented
                if k - i >= 2 and abs(head.presented - running) <= tol * (k - i + 1):
                    nested.update(x.tag for x in plain[i + 1 : k + 1])
                    step = k - i + 1
                    break
        i += step
    return keep, sorted(nested), sorted(unmatched)


def _nested(
    table: PresentedTable, arcs: dict[str, list[tuple[str, int]]], runs: bool
) -> PresentedTable:
    kept, nested, unmatched = _nest(list(table.lines), arcs, FLOOR[table.kind] / 2, runs)
    return replace(table, lines=tuple(kept), nested=tuple(nested), unmatched=tuple(unmatched))


def _tables_of(
    adsh: str, sub: dict, rows: list[dict], name: str, values: dict[str, _Values],
    dims: dict[str, str], arcs: dict[str, list[tuple[str, int]]], report: int,
) -> list[PresentedTable]:  # fmt: skip
    rows = sorted(rows, key=lambda r: int(r["line"] or 0))
    kinds: dict[str, int] = {}
    for i, r in enumerate(rows):
        if r["tag"] in STATUTORY:
            kinds.setdefault(STATUTORY[r["tag"]], i)
    kind = "amount" if "amount" in kinds else "percent"
    start = kinds[kind]
    end = next((i for i in range(start + 1, len(rows)) if rows[i]["tag"] == TOTAL[kind]), None)
    if end is None or end == start + 1:
        return []
    vals = values[kind]
    statutory = vals.by_tag.get((rows[start]["tag"], rows[start]["version"]), {})
    total = vals.by_tag.get((rows[end]["tag"], rows[end]["version"]), {})
    skip = set(STATUTORY) | set(TOTAL.values())
    out = []
    for year, held in sorted(statutory.items()):
        if NO_AXIS not in held:
            continue
        lines: list[PresentedLine] = []
        two: list[str] = []
        tol = FLOOR[kind] / 2
        for r in rows[start + 1 : end]:
            if r["tag"] in skip:
                continue
            got = vals.by_tag.get((r["tag"], r["version"]), {}).get(year)
            if not got:
                continue
            found, named, t = _line_values(
                r["tag"], r["version"], r["plabel"], r["negating"] == "1", got, dims, kind
            )
            lines.extend(found)
            two.extend(named)
            tol += t
        if not lines:
            continue
        own = total.get(year, {}).get(NO_AXIS)
        repeats = sorted(vals.repeats.get(year, set()))
        base = PresentedTable(
            year, adsh, sub["form"], _ddate(sub["filed"]), report, name, kind,
            held[NO_AXIS][0], own[0] if own else None, tuple(lines), max(tol, FLOOR[kind]),
            two_axis=tuple(two), repeats=tuple(repeats), ambiguous=bool(repeats),
        )  # fmt: skip
        # A run of lines read as a subtotal's parts only when that is what makes the table add
        # up to its own total: a coincidence of rounded lines must not drop real lines.
        plain = _nested(base, arcs, runs=False)
        with_runs = _nested(base, arcs, runs=True)
        chosen = with_runs if with_runs.adds_up and not plain.adds_up else plain
        if not chosen.adds_up:  # a running subtotal printed mid-table, the same guard
            running = _without_running_totals(chosen)
            chosen = running if running.adds_up else chosen
        out.append(chosen)
    return out


def _without_running_totals(table: PresentedTable) -> PresentedTable:
    """The table less any line that is the statutory line plus every line above it: a running
    subtotal printed mid-table (Caterpillar's "Total of taxes at statutory rate plus increases
    and decreases", FY2008 to FY2014)."""
    tol = FLOOR[table.kind] / 2
    kept: list[PresentedLine] = []
    dropped: list[str] = []
    for line in table.lines:
        above = table.statutory + sum(x.presented for x in kept)
        if kept and abs(line.presented - above) <= tol * (len(kept) + 1):
            dropped.append(line.tag)
            continue
        kept.append(line)
    nested = tuple(sorted({*table.nested, *dropped}))
    return replace(table, lines=tuple(kept), nested=nested)


def nearest_month_end(day: date) -> date:
    """The date the FSN data sets give a period ending on `day`: they round `ddate` to the
    nearest month end (Apple's year ending 2019-09-28 is 20190930; J&J's ending 2017-01-01 is
    20161231)."""
    this = date(day.year + day.month // 12, day.month % 12 + 1, 1) - timedelta(days=1)
    last = date(day.year, day.month, 1) - timedelta(days=1)
    return this if (this - day) <= (day - last) else last


def presented_tables(
    files: Iterable[TaxFiltered], ciks: Iterable[str | int], as_of: date
) -> dict[date, list[PresentedTable]]:
    """Every 10-K's and 10-K/A's reconciliation table for each fiscal year end (rounded to the
    nearest month end, as the SEC gives it: `nearest_month_end`), filed on or
    before `as_of` (point in time), oldest filing first. Per filing and year, the candidate
    report with the most valued lines is the table; a tie is kept and marked ambiguous."""
    wanted = {int(c) for c in ciks}
    out: dict[date, list[PresentedTable]] = {}
    for f in files:
        subs = {
            s["adsh"]: s
            for s in f.subs
            if int(s["cik"]) in wanted and s["form"] in FORMS and _ddate(s["filed"]) <= as_of
        }
        if not subs:
            continue
        names = {(r["adsh"], int(r["report"])): r["shortname"] for r in f.rens}
        dims = {d["dimhash"]: d["segments"] for d in f.dims}
        reports: dict[tuple[str, int], list[dict]] = {}
        for r in f.pres:
            if r["adsh"] in subs:
                reports.setdefault((r["adsh"], int(r["report"])), []).append(r)
        for adsh, sub in subs.items():
            nums = [n for n in f.nums if n["adsh"] == adsh]
            values = {kind: _values(nums, kind) for kind in UNITS}
            arcs: dict[str, list[tuple[str, int]]] = {}
            for c in f.cals:  # an arc filed in two calculation networks is one arc
                if c["adsh"] == adsh and c["ptag"] not in TOTAL.values():
                    arc = (c["ctag"], -1 if c["negative"] == "1" else 1)
                    if arc not in arcs.setdefault(c["ptag"], []):
                        arcs[c["ptag"]].append(arc)
            by_year: dict[date, list[PresentedTable]] = {}
            for (a, number), rows in sorted(reports.items()):
                if a != adsh:
                    continue
                name = names.get((a, number), "")
                for table in _tables_of(adsh, sub, rows, name, values, dims, arcs, number):
                    by_year.setdefault(table.period_end, []).append(table)
            for year, candidates in by_year.items():
                ranked = sorted(candidates, key=lambda t: (-len(t.lines), t.report))
                best = ranked[0]
                if len(ranked) > 1 and len(ranked[1].lines) == len(best.lines):
                    best = replace(best, ambiguous=True)
                out.setdefault(year, []).append(best)
    return {
        year: sorted(tables, key=lambda t: (t.filed_at, t.accession_no))
        for year, tables in sorted(out.items())
    }


def load_cached(cache_dir: Path = TAX_DIR) -> list[TaxFiltered]:
    """Every cached file, oldest first."""
    paths = sorted(Path(cache_dir).glob("*.json.gz"), key=lambda p: file_period(p.name))
    return [f for p in paths if (f := read_cached(p.name.removesuffix(".json.gz"), cache_dir))]


def filing_dates(document: dict[str, Any]) -> set[date]:
    """The filing dates of every 10-K and 10-K/A a company facts document names."""
    out: set[date] = set()
    for taxonomy in document.get("facts", {}).values():
        for concept in taxonomy.values():
            for rows in concept.get("units", {}).values():
                for row in rows:
                    if row.get("form") in FORMS:
                        out.add(date.fromisoformat(row["filed"]))
    return out
