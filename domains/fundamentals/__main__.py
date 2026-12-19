"""Command line for the fundamentals data layer.

    python -m domains.fundamentals ingest --ticker AAPL [--refresh]
    python -m domains.fundamentals ingest --all
    python -m domains.fundamentals report --ticker AAPL [--as-of 2025-12-31]
    python -m domains.fundamentals report --all
    python -m domains.fundamentals revenue-parts fetch [--since 2018-03] [--refresh]
    python -m domains.fundamentals revenue-parts show --ticker AAPL [--period FY2025|FY2025Q3]
        [--as-of D] [--years 5] [--json]
    python -m domains.fundamentals revenue-parts halves [--as-of YYYY-MM-DD] [--json]
    python -m domains.fundamentals revenue-parts filings [--backfill] [--json]

`report` writes data/reports/quality/<TICKER>.md and exits 1 if any gap is unexplained.
"""

import argparse
import json
import re
import sys

from domains.fundamentals import fsn_client
from domains.fundamentals.concepts import load_concept_map
from domains.fundamentals.edgar_client import EdgarClient
from domains.fundamentals.facts import unlabelled_text
from domains.fundamentals.ingest import crowded_openings, ingest_company
from domains.fundamentals.quality import build_report
from domains.fundamentals.revenue_parts import (
    RevenuePartsError,
    backfill_filings,
    load_file,
    period_checks,
    revenue_parts,
    revenue_parts_series,
    unpaired_flat_halves,
)
from domains.fundamentals.universe import PHASE1_UNIVERSE, get_universe_company
from shared_kernel.cli import day, month_from
from shared_kernel.config import REPORTS_DIR
from shared_kernel.database import apply_migrations, get_db_connection


def _companies(args: argparse.Namespace):
    if args.all:
        return PHASE1_UNIVERSE
    return [get_universe_company(args.ticker)]


def cmd_ingest(args: argparse.Namespace) -> int:
    client = EdgarClient()
    label_problems = 0
    with get_db_connection() as conn:
        apply_migrations(conn)
        for company in _companies(args):
            linked = company.successor_linked  # read the successor's filings too (#573)
            cut = company.history_ends if linked else None
            result = ingest_company(
                conn,
                company.ticker,
                client=client,
                cik=company.cik,
                refresh=args.refresh,
                successor_cik=company.successor_cik if linked else None,
                successor_since=company.history_ends if linked else None,
            )
            skipped = ", ".join(f"{k} {v}" for k, v in sorted(result.skipped.items())) or "none"
            print(
                f"{result.ticker:5} CIK {result.cik}: {result.facts_kept} facts kept "
                f"({result.facts_new} new) of {result.facts_seen} mapped; "
                f"{result.calendar_entries} filing periods ({len(result.renumbered)} renumbered); "
                f"{result.unlabelled} without a fiscal "
                f"period ({result.opening_balances} opening balances); skipped: {skipped}"
            )
            # a fiscal label must name one period, and years one apart must be numbered so
            # (backlog #310): said by name, and the command fails, but the rows are kept
            for entry in result.renumbered:
                print(f"      renumbered: {entry}")
            for problem in result.label_collisions:
                print(f"      label names two periods: {problem}")
            for year_break in result.year_breaks:
                print(f"      fiscal years not consecutive: {year_break}")
            # a warning only, the command does not fail on it (backlog #671)
            for crowded in crowded_openings(result):
                print(f"      warning, many opening balances on one date: {crowded}")
            # a warning only (backlog #765 item 2): the same-day order cannot see these filings
            for unlabelled in result.filings_without_label:
                print(f"      warning, {unlabelled_text(unlabelled, cut)}")
            label_problems += len(result.label_collisions) + len(result.year_breaks)
    return 1 if label_problems else 0


def cmd_report(args: argparse.Namespace) -> int:
    out_dir = REPORTS_DIR / "quality"
    out_dir.mkdir(parents=True, exist_ok=True)
    as_of = args.as_of  # a date or None, parsed by `day`
    total_unexplained = 0
    with get_db_connection() as conn:
        for company in _companies(args):
            report = build_report(conn, company.ticker, as_of=as_of)
            path = out_dir / f"{report.ticker}.md"
            path.write_text(report.to_markdown())
            total_unexplained += len(report.unexplained)
            print(
                f"{report.ticker:5} unexplained gaps {len(report.unexplained):4} · explained "
                f"{len(report.explained):4} · {path.relative_to(REPORTS_DIR.parent.parent)}"
            )
    return 1 if total_unexplained else 0


def _fsn_ciks(conn) -> list[str]:
    """The universe's CIKs as ingested, plus each linked successor's (XOM's holding company)."""
    ciks = []
    for company in PHASE1_UNIVERSE:
        row = conn.execute(
            "SELECT cik FROM companies WHERE ticker = ?", (company.ticker,)
        ).fetchone()
        if row is not None:
            ciks.append(row[0])
        if company.successor_linked and company.successor_cik:
            ciks.append(company.successor_cik)
    return ciks


def cmd_revenue_parts_fetch(args: argparse.Namespace) -> int:
    download = fsn_client.http_downloader()
    tags = sorted(
        r.xbrl_concept.removeprefix("us-gaap:")
        for r in load_concept_map()
        if r.canonical_name == "revenue"
    )
    with get_db_connection() as conn:
        apply_migrations(conn)
        ciks = _fsn_ciks(conn)
        if not ciks:
            print("no company ingested: run fundamentals ingest --all first")
            return 1
        names = [
            n for n in fsn_client.list_files(download) if fsn_client.file_period(n) >= args.since
        ]
        for name in names:
            filtered = fsn_client.fetch_file(name, ciks, tags, download, refresh=args.refresh)
            added = load_file(conn, filtered)
            rows = filtered.meta()["rows"]
            print(f"{name}: {rows['sub']} filings, {rows['num']} revenue rows, {added} new")
    return 0


def cmd_tax_tables_fetch(args: argparse.Namespace) -> int:
    """Fetch every notes data set zip that holds a universe 10-K or 10-K/A, keeping its tax
    reconciliation reports (#943)."""
    from domains.fundamentals import fsn_tax
    from domains.fundamentals.tax_reconciliation import company_facts_document

    download = fsn_client.http_downloader()
    with get_db_connection() as conn:
        apply_migrations(conn)
        ciks = _fsn_ciks(conn)
        rows = conn.execute("SELECT cik FROM companies ORDER BY ticker").fetchall()
    if not rows:
        print("no company ingested: run fundamentals ingest --all first")
        return 1
    dates: set = set()
    for (cik,) in rows:
        dates |= fsn_tax.filing_dates(company_facts_document(cik))
    listing = fsn_client.list_files(download)
    found = {n for d in dates if (n := fsn_tax.zip_for(d, listing))}
    names = sorted(found, key=fsn_client.file_period)
    missing = sorted(d for d in dates if fsn_tax.zip_for(d, listing) is None)
    for name in names:
        filtered = fsn_tax.fetch_tax_file(name, ciks, download, refresh=args.refresh)
        print(f"{name}: {filtered.rows()}")
    if missing:
        dated = ", ".join(map(str, missing))
        print(f"no notes data set on the SEC's listing for filings dated {dated}")
    return 0


def _period(text: str) -> tuple[int, str]:
    match = re.fullmatch(r"FY(\d{4})(Q[1-4])?", text.upper())
    if match is None:
        raise SystemExit(f"--period: expected FY2025 or FY2025Q3, got {text!r}")
    return int(match.group(1)), match.group(2) or "FY"


def _print_period(result: dict) -> None:
    print(
        f"{result['ticker']} {result['period']} (ends {result['period_end']}), as of "
        f"{result['as_of']}: revenue {result['revenue'] / 1e6:,.0f}M"
    )
    for axis in result["axes"]:
        state = (
            f"adds up within {axis['tolerance'] / 1e6:,.1f}M, "
            f"off by {axis['split_difference'] / 1e6:+,.1f}M"
            if axis["adds_up"]
            else f"does not add up (gap {axis['gap']})"
        )
        derived = ", derived" if axis["derived"] else ""
        filing = axis["filing"]
        print(
            f"  {axis['kind']} ({axis['axis']}, {axis['tag']}{derived}): total "
            f"{(axis['total'] or 0) / 1e6:,.0f}M, {state}; {filing['form']} "
            f"{filing['accession_no']} filed {filing['filed_at']}"
        )
        for source in axis["derived_from"] or []:
            f = source["filing"]
            sign = "+" if source["sign"] > 0 else "-"
            print(
                f"    {sign} {source['period']}: {f['form']} {f['accession_no']} "
                f"filed {f['filed_at']}"
            )
        for m in axis["members"]:
            mark = "*" if m["in_split"] else " "
            sub = f" = {' + '.join(m['subtotal_of'])}" if m["subtotal_of"] else ""
            print(f"    {mark} {m['member']:40} {m['value'] / 1e6:12,.0f}M{sub}")
        for note in axis["notes"]:
            print(f"    note: {note['code']} {note['params']}")
    for note in result["notes"]:
        print(f"  note: {note['code']} {note['params']}")
    if result["left_out"]:
        print(f"  left out: {len(result['left_out'])} other axes or pairs")
    if result["not_read"]["unknown_dimension_rows"]:
        print(f"  not read: {result['not_read']['unknown_dimension_rows']} rows with unknown axes")


def _print_outside(outside: dict) -> None:
    if outside["rows"]:
        print(
            f"outside Warren's fiscal periods: {outside['rows']} rows in {outside['filings']} "
            f"filings, {len(outside['periods'])} period ends"
        )


def cmd_revenue_parts_show(args: argparse.Namespace) -> int:
    with get_db_connection() as conn:
        try:
            if args.period:
                year, period = _period(args.period)
                result = revenue_parts(conn, args.ticker, year, period, args.as_of)
            else:
                result = revenue_parts_series(conn, args.ticker, args.as_of, years=args.years)
        except RevenuePartsError as exc:
            print(json.dumps({"error": exc.code, "params": exc.params}) if args.json else exc)
            return 1
    if args.json:
        print(json.dumps(result, indent=2))
    elif args.period:
        _print_period(result)
        _print_outside(result["rows_outside_fiscal_periods"])
    else:
        for item in result["periods"]:
            _print_period(item)
        for note in result["notes"]:
            print(f"note: {note['code']} {note['params']}")
        _print_outside(result["rows_outside_fiscal_periods"])
    return 0


def cmd_revenue_parts_halves(args: argparse.Namespace) -> int:
    """Half-like segment names never read as a half (#727 item 3): a list, never an error."""
    with get_db_connection() as conn:
        found = unpaired_flat_halves(conn, args.as_of)
    if args.json:
        print(json.dumps(found, indent=2))
        return 0
    for f in found:
        print(
            f"{f['ticker'] or f['cik']} {f['axis']}={f['member']}: {f['reason']}, "
            f"{f['filings']} filings {f['first_filed']} to {f['last_filed']}"
        )
    print(f"{len(found)} half-like names not read as a half")
    return 0


def cmd_revenue_parts_filings(args: argparse.Namespace) -> int:
    """Each filing's SEC period against its facts (#719 item 2); `--backfill` first fills the
    periods from the cached files, no download. A list, never an error."""
    with get_db_connection() as conn:
        apply_migrations(conn)
        missing_files = backfill_filings(conn) if args.backfill else []
        stored = conn.execute("SELECT COUNT(*) FROM revenue_part_filings").fetchone()[0]
        checks = period_checks(conn)
    if args.json:
        print(json.dumps({"stored": stored, "uncached_files": missing_files, **checks}, indent=2))
        return 0
    for name in missing_files:
        print(f"no cached copy of {name}: its filings were not filled")
    for key, label in (
        ("differs", "SEC period differs from the latest period_end"),
        ("missing", "no stored SEC period"),
        ("not_month_end", "SEC period not a month end"),
    ):
        for f in checks[key]:
            print(f"{label}: {f['cik']} {f['form']} {f['accession_no']} filed {f['filed_at']}")
    print(
        f"{stored} filings stored; {len(checks['differs'])} differ, "
        f"{len(checks['missing'])} missing, {len(checks['not_month_end'])} not a month end"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    """The whole command line, built without parsing anything (tests read it, #744)."""
    parser = argparse.ArgumentParser(prog="python -m domains.fundamentals")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, func in (("ingest", cmd_ingest), ("report", cmd_report)):
        sub = commands.add_parser(name)
        target = sub.add_mutually_exclusive_group(required=True)
        target.add_argument("--ticker")
        target.add_argument("--all", action="store_true", help="the Phase 1 universe")
        sub.set_defaults(func=func)
    commands.choices["ingest"].add_argument("--refresh", action="store_true")
    commands.choices["report"].add_argument("--as-of", type=day, help="YYYY-MM-DD (default: today)")
    parts = commands.add_parser("revenue-parts", help="revenue by product, segment, region (#472)")
    actions = parts.add_subparsers(dest="action", required=True)
    fetch = actions.add_parser("fetch", help="download and load the SEC's notes data sets")
    fetch.add_argument(
        "--since",
        default="2018-03",
        type=month_from(fsn_client.FIRST_MONTH, "the SEC's notes data sets start in 2009"),
        help="YYYY-MM, the last month a file covers",
    )
    fetch.add_argument("--refresh", action="store_true")
    fetch.set_defaults(func=cmd_revenue_parts_fetch)
    tables = commands.add_parser("tax-tables", help="the 10-K tax reconciliation tables (#943)")
    tax_actions = tables.add_subparsers(dest="action", required=True)
    tax_fetch = tax_actions.add_parser(
        "fetch", help="download the notes data sets that hold a universe 10-K, keep the tax notes"
    )
    tax_fetch.add_argument("--refresh", action="store_true")
    tax_fetch.set_defaults(func=cmd_tax_tables_fetch)
    show = actions.add_parser("show")
    show.add_argument("--ticker", required=True)
    show.add_argument("--period", help="FY2025 or FY2025Q3 (default: the last --years years)")
    show.add_argument(
        "--as-of", type=day, help="YYYY-MM-DD (default: the last day ended in New York)"
    )
    show.add_argument("--years", type=int, default=5)
    show.add_argument("--json", action="store_true")
    show.set_defaults(func=cmd_revenue_parts_show)
    halves = actions.add_parser("halves", help="segment names that look like a half (#727)")
    halves.add_argument(
        "--as-of", type=day, help="YYYY-MM-DD (default: the last day ended in New York)"
    )
    halves.add_argument("--json", action="store_true")
    halves.set_defaults(func=cmd_revenue_parts_halves)
    filings = actions.add_parser("filings", help="each filing's SEC period, checked (#719)")
    filings.add_argument("--backfill", action="store_true", help="fill periods from the cache")
    filings.add_argument("--json", action="store_true")
    filings.set_defaults(func=cmd_revenue_parts_filings)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
