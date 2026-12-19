"""Command line for the DCF engine.

    python -m domains.analysis dcf --ticker AAPL [--as-of 2024-03-31 --as-of 2026-09-30 ...]
    python -m domains.analysis dcf --all [--as-of 2024-03-31]
    python -m domains.analysis reproduce --run-id AAPL_2024-03-31_1
    python -m domains.analysis reproduce --all [--rebuild]
    python -m domains.analysis fallbacks [--as-of 2026-10-26]
    python -m domains.analysis debt-checks [--ticker XOM] [--as-of 2026-11-15] [--near-misses]
    python -m domains.analysis misdated-scan [--ticker KO] [--as-of 2026-11-27]
    python -m domains.analysis tax-screen [--ticker PG] [--as-of 2026-12-19]
    python -m domains.analysis tax-reconciliation [--ticker AAPL] [--as-of 2026-12-19]
    python -m domains.analysis simulate --run-id AAPL_2024-03-31_1 --shocks FILE [--n] [--seed]
    python -m domains.analysis reproduce-sim --sim-id AAPL_2024-03-31_1_sim1
    python -m domains.analysis reported --ticker AAPL --period latest-quarter [--as-of 2026-11-02]
        [--period FY2024 ...] [--json]
    python -m domains.analysis series --ticker XOM --period FY2015 --period FY2016 ... [--json]

Without `--as-of`, `dcf` and `reported` use the last day that has ended in New York (backlog #128)
and say so, with the date of the company's last EDGAR download and a warning when that download
is older than the end of the day (filings after it may be missing).

`dcf` stores each run and writes data/reports/dcf/<TICKER>_<as_of>.md; it exits 1 if any run
fails. `reproduce` values stored runs again from their assumptions and exits 1 on any mismatch; with
`--rebuild` it also builds each run's assumptions again from the data it used and compares them
(a run made by older code may differ in method text only; that is listed apart).
`fallbacks` compares every fallback with its primary item across the universe.
`simulate` runs a stored baseline under hand-entered shocks (M4), stores the simulation and writes
data/reports/sim/<sim_id>.md; `reproduce-sim` runs it again from its seed and compares to the cent.
`reported` prints a fiscal period's reported lines, with their filings, and the named ratios, as
known on the as-of date (backlog #140); `--json` prints the same for the app. Nothing is stored.
`series` prints several years or quarters together, with a note where their revenue carries
different meanings of a tag that changed meaning (backlog #297).
`notes` prints a stored run's warnings as codes with parameters (backlog #172); `--backfill` gives
runs stored before them their codes, only where the rebuilt text matches the stored text exactly.
`misdated-scan` lists annual figures a filing may have put under the wrong year and compares them
with `misdated_facts.csv` (backlog #613): it exits 1 when a candidate is not listed or a listed
row is no longer found, and never writes the file.
`tax-screen` lists, per company, the fiscal years the tax rate's year screen leaves out, the years
within 5 points of its bounds that stay in, each year's distance from the company's other years'
median rate, and what each window keeping a near-bound year would read without it (backlog #405).
Nothing is stored and no rule changes.
`tax-reconciliation` shows, per profitable fiscal year, whether the tax footnote's reconciliation
as tagged in EDGAR's company facts adds up to the year's tax, the untagged rest, and the tagged
one-off lines (backlog #939). Nothing is stored and no rule changes.
"""

import argparse
import dataclasses
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

from domains.analysis import sim_report
from domains.analysis.inputs import DEFAULT_YEARS, InputsError, inputs_behind
from domains.analysis.math_engine import EngineError, fallback_backtest
from domains.analysis.montecarlo import (
    DEFAULT_SAMPLES,
    RATES_CLEAN,
    SimulationError,
    load_shocks,
    reproduce_simulation,
    save_simulation,
)
from domains.analysis.reading_rules import READING_RULES_VERSION
from domains.analysis.report import write_report
from domains.analysis.reported import (
    ReportedError,
    ReportedPeriod,
    ReportedSeries,
    reported_period,
    reported_series,
)
from domains.analysis.runs import (
    RunNotes,
    backfill_notes,
    note_group,
    rebuild,
    reproduce,
    run_baseline,
    run_notes,
)
from domains.analysis.schemas import SINGLE
from domains.analysis.sensitivity import Block, Grid, GridError, grid
from domains.analysis.sources import SourceError, backfill, run_sources
from domains.analysis.text import WARNING_GROUPS
from domains.analysis.whatif import Change, WhatIf, WhatIfError, revalue
from domains.fundamentals.universe import PHASE1_UNIVERSE, get_universe_company
from domains.market.store import MarketDataError
from shared_kernel.calendar import known_by, last_ended_day
from shared_kernel.cli import day
from shared_kernel.config import PROJECT_ROOT
from shared_kernel.database import apply_migrations, get_db_connection, one_row


def _code(e: Exception) -> str:
    """The refusal's code in brackets, or nothing (backlog #376): the CLI shows what the app keys
    on."""
    code = getattr(e, "code", None)
    return f" [{code}]" if code else ""


def now() -> datetime:
    """The clock; tests replace it."""
    return datetime.now(UTC)


def chosen_day_notes(conn, tickers: list[str], as_of: date) -> list[str]:
    """What a user should know when the date was chosen for them (backlog #128): the day, and
    each company's last EDGAR download, with a warning when it is older than the day's end."""
    notes = [f"as of {as_of} (the latest day that has ended in New York)"]
    for ticker in tickers:
        row = conn.execute(
            "SELECT i.companyfacts_fetched_at AS fetched, i.ingested_at AS ingested "
            "FROM ingest_runs i JOIN companies c USING (cik) WHERE c.ticker = ? "
            "ORDER BY i.run_id DESC LIMIT 1",
            (ticker.upper(),),
        ).fetchone()
        stamp = row and (row["fetched"] or row["ingested"])
        if not stamp:
            notes.append(f"WARNING: {ticker}: no EDGAR download is stored")
            continue
        fetched = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        fetched = fetched if fetched.tzinfo else fetched.replace(tzinfo=UTC)
        notes.append(f"{ticker}: filings as downloaded from EDGAR on {stamp[:10]}")
        if fetched < known_by(as_of):
            notes.append(
                f"WARNING: {ticker}: filings after {stamp[:10]} may be missing: run "
                f"python -m domains.fundamentals ingest --ticker {ticker}"
            )
    return notes


def cmd_dcf(args: argparse.Namespace) -> int:
    tickers = (
        [c.ticker for c in PHASE1_UNIVERSE]
        if args.all
        else [get_universe_company(args.ticker).ticker]
    )
    failed = 0
    with get_db_connection() as conn:
        apply_migrations(conn)
        days = list(args.as_of or [])  # dates, parsed by `day`
        if not days:
            days = [last_ended_day(now())]
            print("\n".join(chosen_day_notes(conn, tickers, days[0])))
        for as_of in days:
            for ticker in tickers:
                try:
                    run_id = run_baseline(conn, ticker, as_of)
                except (EngineError, MarketDataError, ValueError) as e:
                    failed += 1
                    print(f"{ticker:5} {as_of}  FAILED{_code(e)}: {e}")
                    continue
                path = write_report(conn, run_id)
                row = conn.execute(
                    "SELECT value FROM run_outputs WHERE run_id = ? AND name = 'value_per_share'",
                    (run_id,),
                ).fetchone()
                shown = (
                    path.relative_to(PROJECT_ROOT) if path.is_relative_to(PROJECT_ROOT) else path
                )
                print(
                    f"{ticker:5} {as_of}  value per share {row['value']:10,.2f}  "
                    f"{run_id:22} {shown}"
                )
    return 1 if failed else 0


def cmd_reproduce(args: argparse.Namespace) -> int:
    with get_db_connection() as conn:
        apply_migrations(conn)
        run_ids = (
            [r["run_id"] for r in conn.execute("SELECT run_id FROM runs ORDER BY run_id")]
            if args.all
            else [args.run_id]
        )
        bad = unbuilt = text_only = whatifs = 0
        for run_id in run_ids:
            result = reproduce(conn, run_id)
            status = "OK      " if result.ok else "MISMATCH"
            print(f"{status} {run_id:22} {result.outputs_checked} outputs")
            for name, period, stored, now in result.mismatches:
                print(f"         {name} {period}: stored {stored}, now {now}")
            for name, period, reason, now_reason in result.gap_mismatches:
                print(
                    f"         {name} {period}: no value because {reason}, "
                    f"now {now_reason or 'a value'}"
                )
            if result.stored_code_version != result.current_code_version:
                print(f"         code {result.stored_code_version} → {result.current_code_version}")
            bad += not result.ok
            parent = one_row(
                conn.execute("SELECT parent_run_id FROM runs WHERE run_id = ?", (run_id,)),
                f"run {run_id}",
            )["parent_run_id"]
            if args.rebuild and parent is not None:
                print(f"         rebuild skipped: a what-if of {parent} (rebuild the parent)")
                whatifs += 1
            elif args.rebuild:
                try:
                    rebuilt = rebuild(conn, run_id)
                except (EngineError, MarketDataError, ValueError) as e:
                    print(f"         rebuild FAILED{_code(e)}: {e}")
                    unbuilt += 1
                    continue
                if rebuilt.ok:
                    status = "OK"
                elif rebuilt.values_ok:
                    status = f"values OK, method text differs in {len(rebuilt.mismatches)} rows"
                else:
                    status = "MISMATCH"
                under = " under the run's own concept map" if rebuilt.archived_map else ""
                if rebuilt.rules_version is None:
                    under += "; reading rules not recorded"
                elif rebuilt.older_rules:
                    under += (
                        f"; made under older reading rules (v{rebuilt.rules_version}, "
                        f"today v{READING_RULES_VERSION})"
                    )
                print(f"         rebuild {status}, {rebuilt.rows_checked} rows{under}")
                if not rebuilt.values_ok:
                    for name, period, what in rebuilt.mismatches:
                        print(f"         {name} {period}: {what} differs")
                unbuilt += not rebuilt.ok
                text_only += rebuilt.values_ok and not rebuilt.ok
    print(f"{len(run_ids) - bad} of {len(run_ids)} runs reproduced to the cent")
    if args.rebuild:
        print(
            f"{len(run_ids) - unbuilt - whatifs} of {len(run_ids) - whatifs} runs rebuilt to "
            "identical rows; "
            f"{text_only} more with identical values (method text from older code)"
            + (f"; {whatifs} what-ifs not rebuilt (their parents are)" if whatifs else "")
        )
    return 1 if bad or unbuilt else 0


def cmd_fallbacks(args: argparse.Namespace) -> int:
    as_of = args.as_of if args.as_of is not None else last_ended_day(datetime.now(UTC))
    with get_db_connection() as conn:
        for check in fallback_backtest(conn, as_of):
            worst = check.worst
            detail = (
                f"median {check.median:.2%}, worst {worst[2]:+.1%} ({worst[0]} FY{worst[1]})"
                if worst
                else "no period reports both"
            )
            flag = "  FLAG" if check.flagged else ""
            print(
                f"{check.chain:8} {check.fallback:45} vs {check.primary:26} "
                f"{len(check.gaps):3} years, {detail}{flag}"
            )
    return 0


def cmd_debt_checks(args: argparse.Namespace) -> int:
    from domains.analysis.debt_checks import all_debt_checks, line

    as_of = args.as_of if args.as_of is not None else last_ended_day(datetime.now(UTC))
    with get_db_connection() as conn:
        for check in all_debt_checks(conn, as_of, args.ticker):
            if check.near_miss or not args.near_misses:
                print(line(check))
    return 0


def cmd_tax_screen(args: argparse.Namespace) -> int:
    from domains.analysis.tax_screen import (
        NEAR_BOUND,
        all_tax_years,
        closest_to_bound,
        largest_gaps,
        lines,
    )

    as_of = args.as_of if args.as_of is not None else last_ended_day(datetime.now(UTC))
    ticker = args.ticker.upper() if args.ticker else None
    with get_db_connection() as conn:
        companies = list(all_tax_years(conn, as_of, ticker))
    print(
        f"Tax rate year screen as known on {as_of.isoformat()} "
        f"(near a bound: inside the bounds, within {NEAR_BOUND * 100:.0f} points of one)"
    )
    for company in companies:
        print("\n".join(lines(company)))
    print("Inside years furthest from their company's other years' median:")
    for name, year, gap in largest_gaps(companies):
        print(f"      {name:5} FY{year.fiscal_year} {year.rate:7.1%}  {gap * 100:+.1f} pts")
    print("Inside years furthest from their company's earlier years' median:")
    for name, year, gap in largest_gaps(companies, prior=True):
        print(f"      {name:5} FY{year.fiscal_year} {year.rate:7.1%}  {gap * 100:+.1f} pts")
    print("Inside years closest to a bound:")
    for name, year, away in closest_to_bound(companies):
        print(f"      {name:5} FY{year.fiscal_year} {year.rate:7.1%}  {away * 100:.1f} pts away")
    return 0


def cmd_tax_reconciliation(args: argparse.Namespace) -> int:
    from domains.analysis.tax_reconciliation import (
        CLOSES,
        LIST_FROM,
        all_recon,
        largest_rests,
        lines,
        tagged_one_offs,
    )

    as_of = args.as_of if args.as_of is not None else last_ended_day(datetime.now(UTC))
    ticker = args.ticker.upper() if args.ticker else None
    if args.source == "fsn":
        return _tax_reconciliation_fsn(as_of, ticker)
    with get_db_connection() as conn:
        companies = list(all_recon(conn, as_of, ticker))
    print(
        f"Tax reconciliation as tagged, known on {as_of.isoformat()} (a table closes when its "
        f"tagged lines come within {CLOSES * 100:.1f} pts of the year's rate)"
    )
    for company in companies:
        print("\n".join(lines(company)))
    years = [y for c in companies for y in c.years]
    closes = sum(1 for y in years if y.status == "closes")
    other = sum(1 for y in years if y.status_other_reading == "closes")
    print(
        f"All companies: {closes} of {len(years)} profitable years close "
        f"({other} with ambiguous signs read as filed)"
    )
    print(f"Largest untagged rests (from {LIST_FROM * 100:.0f} pt):")
    for name, year in largest_rests(companies):
        rest = year.residual_points or 0.0
        print(f"      {name:5} FY{year.fiscal_year} {year.rate:7.1%}  {rest * 100:+.1f} pts")
    print(f"Tagged one-off lines (from {LIST_FROM * 100:.0f} pt):")
    for name, year, line in tagged_one_offs(companies):
        share = line.amount / year.pretax
        print(
            f"      {name:5} FY{year.fiscal_year} {year.rate:7.1%}  {line.one_off} "
            f"{share * 100:+.1f} pts ({line.tag}); less its tax line {year.rate - share:.1%}"
        )
    return 0


def _tax_reconciliation_fsn(as_of: date, ticker: str | None) -> int:
    from domains.analysis.tax_reconciliation import (
        CLOSES,
        LIST_FROM,
        READINGS,
        all_fsn,
        fsn_lines,
    )
    from domains.fundamentals.fsn_tax import load_cached

    files = load_cached()
    if not files:
        print("no tax tables fetched: run python -m domains.fundamentals tax-tables fetch")
        return 1
    with get_db_connection() as conn:
        companies = list(all_fsn(conn, as_of, ticker, files))
    print(
        f"Tax reconciliation as the 10-K presents it (SEC notes data sets, {len(files)} files), "
        f"known on {as_of.isoformat()}; a year closes within {CLOSES * 100:.1f} pts of the "
        "engine's tax"
    )
    for company in companies:
        print("\n".join(fsn_lines(company)))
    years = [y for c in companies for y in c.years]

    def closing(group: list, reading: str = "presented") -> str:
        return f"{sum(1 for y in group if y.status(reading) == 'closes')} of {len(group)}"

    print(
        f"All companies, {len(years)} profitable years, close: "
        + ", ".join(f"{r} {closing(years, r)}" for r in READINGS)
        + f"; {sum(1 for y in years if y.adds_up)} add up to their own total as printed; "
        f"{sum(1 for y in years if y.table is None)} without a table; "
        f"{sum(1 for y in years if y.table is not None and not y.same_filing)} read from "
        f"another filing's table; "
        f"{sum(1 for y in years if y.table is not None and y.table.ambiguous)} ambiguous; "
        f"{sum(len(y.table.two_axis) for y in years if y.table is not None)} two-axis values"
    )
    both = [y for y in years if y.status("presented") == "closes" and y.adds_up]
    print(f"Close as printed on both checks (own total and the engine's tax): {len(both)}")
    new = [y for y in years if y.asu_2023_09]
    old = [y for y in years if not y.asu_2023_09]
    print(
        f"Under ASU 2023-09 (years from 2024-12-16): {closing(new)} close as printed, "
        f"{sum(1 for y in new if y.adds_up)} add up to their own total; before it: "
        f"{closing(old)}, {sum(1 for y in old if y.adds_up)}"
    )
    recent = [y for c in companies for y in c.years[-3:]]
    good = sum(1 for y in recent if y.status("presented") == "closes" and y.adds_up)
    print(
        f"Today's windows (each company's last three profitable years): {good} of "
        f"{len(recent)} close as printed on both checks"
    )
    print(f"Candidate lines (custom tags or one-off roles, from {LIST_FROM * 100:.0f} pt):")
    for company in companies:
        for year in company.years:
            for line, share, why in year.candidates():
                print(
                    f"      {company.ticker:5} FY{year.fiscal_year} {year.rate:7.1%}  {why} "
                    f"{share * 100:+.1f} pts  {line.label} ({line.tag})"
                )
    return 0


def cmd_misdated_scan(args: argparse.Namespace) -> int:
    from domains.analysis.misdated_facts import scan, scan_lines

    as_of = args.as_of if args.as_of is not None else last_ended_day(datetime.now(UTC))
    tickers = [args.ticker.upper()] if args.ticker else None
    with get_db_connection() as conn:
        try:
            results = scan(conn, as_of, tickers)
        except ValueError as error:
            print(f"misdated-scan: {error}", file=sys.stderr)
            return 2
    print(f"Misdated-figure scan as known on {as_of.isoformat()}")
    for result in results:
        for line in scan_lines(result) or [f"none        {result.ticker}"]:
            print(line)
    return 1 if any(r.needs_a_person for r in results) else 0


def cmd_fresh_runs(args: argparse.Namespace) -> int:
    from domains.analysis.fresh_runs import refresh, stale_dates

    tickers = [args.ticker] if args.ticker else None
    with get_db_connection() as conn:
        apply_migrations(conn)
        stale = stale_dates(conn, tickers)
        if args.newest:  # only each company's newest stale date
            newest = {}
            for item in stale:
                newest[item.ticker] = item
            stale = list(newest.values())
        print(f"{len(stale)} dates whose newest baseline was read under older rules")
        if args.dry_run:
            for item in stale:
                print(f"stale   {item.ticker:5} {item.as_of}  {item.run_id:22} {item.reason}")
            return 0
        results = refresh(conn, stale)
    failed = 0
    for done in results:
        item = done.stale
        if done.run_id is None:
            failed += 1
            print(f"FAILED  {item.ticker:5} {item.as_of}  {item.run_id:22} {done.error}")
        else:
            print(f"fresh   {item.ticker:5} {item.as_of}  {item.run_id:22} -> {done.run_id}")
    print(f"{len(results) - failed} of {len(results)} fresh runs built; stored runs unchanged")
    return 1 if failed else 0


def cmd_simulate(args: argparse.Namespace) -> int:
    with get_db_connection() as conn:
        apply_migrations(conn)
        try:
            sim_id = save_simulation(
                conn, args.run_id, load_shocks(Path(args.shocks)), args.n, args.seed
            )
        except (SimulationError, ValueError) as e:
            code = getattr(e, "code", None)
            print(f"FAILED ({code}): {e}" if code else f"FAILED: {e}")
            return 1
        path = sim_report.write_report(conn, sim_id)
        vps = conn.execute(
            "SELECT * FROM simulation_outputs WHERE sim_id = ? AND name = 'value_per_share' "
            "AND period = ?",
            (sim_id, SINGLE),
        ).fetchone()
        notes = conn.execute("SELECT notes FROM simulations WHERE sim_id = ?", (sim_id,)).fetchone()
    print(
        f"{sim_id}  value per share baseline {vps['baseline']:,.2f}, shocked p10 {vps['p10']:,.2f}"
        f" p50 {vps['p50']:,.2f} p90 {vps['p90']:,.2f}  {path}"
    )
    for line in (notes["notes"] or "").split("\n")[1:]:
        if line and line != RATES_CLEAN:
            print(f"WARNING: {line}")
    return 0


def cmd_reproduce_sim(args: argparse.Namespace) -> int:
    with get_db_connection() as conn:
        apply_migrations(conn)
        result = reproduce_simulation(conn, args.sim_id)
    print(f"{'OK' if result.ok else 'MISMATCH'} {result.sim_id} {result.outputs_checked} outputs")
    if not result.rates_checked:
        print("         rate check not stored (simulated before v0.5.5): numbers only")
    for line in result.mismatches:
        print(f"         {line}")
    return 0 if result.ok else 1


def _fmt(value: float | None, unit: str) -> str:
    if value is None:
        return "—"
    return f"{value:.1%}" if unit == "fraction" else f"{value:,.0f} {unit}"


def render_reported(r: ReportedPeriod) -> str:
    """A period's lines, ratios and disagreements as plain text, for the terminal."""
    out = [
        f"{r.ticker} {r.company_name} · {r.period} ({r.period_start} to {r.period_end}) · "
        f"as of {r.as_of}"
    ]
    out.append("Lines (latest known; first reported where it differs):")
    for x in r.lines:
        source = x.latest.filing
        where = (
            f"{source.form} {source.accession_no} filed {source.filed_at}"
            if source
            else "derived from " + ", ".join(f"{i.form} {i.accession_no}" for i in x.latest.inputs)
        )
        line = f"  {x.name:32} {_fmt(x.value, x.unit):>26}  {x.latest.xbrl_concept}  {where}"
        if x.changed:
            line += f"  (first reported {_fmt(x.first_reported.value, x.unit)})"
        if x.one_basis and x.plain is not None:  # set together (`reported._line`)
            line += f"  (on one basis; plain derivation {_fmt(x.plain.value, x.unit)})"
        for note in x.sign_notes:
            skipped = note.params["skipped"]
            line += (
                f"  (a version filed with the opposite sign, {_fmt(skipped['value'], x.unit)} in "
                f"{skipped['form']} {skipped['accession_no']} filed {skipped['filed_at']}, "
                "was skipped)"
            )
        for note in x.part_notes:
            skipped = note.params["skipped"]
            line += (
                f"  (a part tagged as the whole, {_fmt(skipped['value'], x.unit)} as "
                f"{skipped['xbrl_concept']} in {skipped['form']} {skipped['accession_no']} filed "
                f"{skipped['filed_at']}, was skipped)"
            )
        out.append(line)
        if x.meaning_note:
            out.append(f"  {'':32} {'':>26}  note: {x.meaning_note.text}")
        if x.tag_note:
            out.append(f"  {'':32} {'':>26}  note: {x.tag_note.text}")
    out.append("Ratios (" + r.as_reported_note.text + "):")
    for ratio in r.ratios:
        out.append(f"  {ratio.name:20} {_fmt(ratio.value, ratio.unit):>22}  {ratio.formula}")
        for coded in [*([ratio.missing] if ratio.missing else []), *ratio.notes]:
            out.append(f"  {'':20} {'':>22}  note: {coded.text}")
    if r.disagreements:
        out.append("Newest filing disagrees with the selected value:")
        for d in r.disagreements:
            out.append(
                f"  {d.name} {d.period_start or ''}–{d.period_end}: "
                f"selected {d.selected.value:,.0f}"
                f" ({d.selected.xbrl_concept}), newest {d.newest.value:,.0f}"
                f" ({d.newest.xbrl_concept})"
            )
    for w in r.warnings:
        out.append(f"WARNING: {w.text}")
    return "\n".join(out)


def cmd_reported(args: argparse.Namespace) -> int:
    as_of = args.as_of if args.as_of is not None else last_ended_day(now())
    results = []
    with get_db_connection() as conn:
        apply_migrations(conn)
        if args.as_of is None:  # to standard error, so --json output stays plain JSON
            print("\n".join(chosen_day_notes(conn, [args.ticker], as_of)), file=sys.stderr)
        try:
            results = [reported_period(conn, args.ticker, p, as_of) for p in args.period]
        except ReportedError as e:
            print(f"FAILED: {e}")
            return 1
    if args.json:
        print(json.dumps([r.to_dict() for r in results], indent=2, ensure_ascii=False))
    else:
        print("\n\n".join(render_reported(r) for r in results))
    return 0


def render_series(s: ReportedSeries) -> str:
    """A series' revenue and margins per period, then its notes, as plain text."""
    out = [f"{s.ticker} {s.company_name} · {len(s.periods)} periods · as of {s.as_of}"]
    names = ("operating_margin", "gross_margin", "net_margin")
    out.append(f"  {'period':10} {'revenue':>26}  " + "  ".join(f"{n:>16}" for n in names))
    for r in s.periods:
        line = r.line("revenue")
        if line is None:  # every period of a series is built on its revenue
            raise ValueError(f"{s.ticker} {r.period}: no revenue line")
        ratios = {x.name: x for x in r.ratios}
        cells = "  ".join(
            f"{_fmt(ratios[n].value, ratios[n].unit) if n in ratios else '':>16}" for n in names
        )
        value = _fmt(line.value, line.unit)
        out.append(f"  {r.period:10} {value:>26}  {cells}  {line.latest.xbrl_concept}")
    for note in s.notes:
        out.append(f"NOTE: {note.text}")
    for w in dict.fromkeys(w.text for r in s.periods for w in r.warnings):
        out.append(f"WARNING: {w}")
    return "\n".join(out)


def cmd_series(args: argparse.Namespace) -> int:
    as_of = args.as_of if args.as_of is not None else last_ended_day(now())
    with get_db_connection() as conn:
        apply_migrations(conn)
        if args.as_of is None:  # to standard error, so --json output stays plain JSON
            print("\n".join(chosen_day_notes(conn, [args.ticker], as_of)), file=sys.stderr)
        try:
            series = reported_series(conn, args.ticker, args.period, as_of)
        except ReportedError as e:
            print(f"FAILED: {e}")
            return 1
    if args.json:
        print(json.dumps(series.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(render_series(series))
    return 0


def parse_change(text: str, kind: Literal["value", "delta"]) -> Change:
    """NAME=NUMBER or NAME@PERIOD=NUMBER, for --set (kind value) or --add (kind delta)."""
    target, sep, number = text.partition("=")
    if not sep:
        raise argparse.ArgumentTypeError(f"{text!r}: expected NAME[@PERIOD]=NUMBER")
    name, _, period = target.partition("@")
    try:
        amount = float(number)
    except ValueError as e:
        raise argparse.ArgumentTypeError(f"{text!r}: {number!r} is not a number") from e
    if kind == "value":
        return Change(name.strip(), value=amount, period=period.strip() or None)
    return Change(name.strip(), delta=amount, period=period.strip() or None)


def parse_switch(text: str) -> Change:
    """NAME=METHOD, for --switch (the terminal formula on a what-if)."""
    name, sep, method = text.partition("=")
    if not sep or not method.strip():
        raise argparse.ArgumentTypeError(f"{text!r}: expected NAME=METHOD")
    return Change(name.strip(), method=method.strip())


def _fmt_change(value) -> str:
    return value if isinstance(value, str) else f"{value:.6g}"


def _fmt_line(value: float | None, unit: str) -> str:
    if value is None:
        return "—"
    if unit == "fraction":
        return f"{value:.3%}"
    if unit == "per_share":
        return f"{value:,.2f}"
    return f"{value / 1e6:,.1f}m"


def render_whatif(w: WhatIf) -> str:
    """A what-if's changes, its before / after / change lines and its notes, for the terminal."""
    out = [
        f"What-if {w.run_id} on {w.parent_run_id} ({w.ticker} as of {w.as_of}, {w.currency})"
        + (" — already stored" if w.reused else ""),
        "Changed inputs:",
    ]
    for c in w.changes:
        out.append(
            f"  {c.name:22} {c.period:9} {_fmt_change(c.before):>14} → "
            f"{_fmt_change(c.after):<14} ({c.how})"
        )
    out.append(f"Terminal value: {w.terminal_formula.text}")
    out.append(
        f"  {'line':24} {'period':9} {'before':>14} {'after':>14} {'change':>14}  because of"
    )
    for x in w.lines:
        if not x.change and x.period != "-":
            continue  # unchanged per-period lines are left out of the table, not the JSON
        change = "—" if x.change is None else _fmt_line(x.change, x.unit)
        pct = "" if x.change_pct is None or not x.change else f" ({x.change_pct:+.2%})"
        out.append(
            f"  {x.name:24} {x.period:9} {_fmt_line(x.before, x.unit):>14} "
            f"{_fmt_line(x.after, x.unit):>14} {change:>14}{pct}  {', '.join(x.driven_by)}"
        )
    for note in w.notes:
        out.append(f"Note: {note.text}")
    return "\n".join(out)


def cmd_whatif(args: argparse.Namespace) -> int:
    changes = [parse_change(t, "value") for t in args.set or []]
    changes += [parse_change(t, "delta") for t in args.add or []]
    changes += [parse_switch(t) for t in args.switch or []]
    if args.debt_use is not None:  # a debt change says what the money is for (backlog #170)
        if not any(c.name == "debt" for c in changes):  # a usage mistake, not an engine refusal
            print("usage error: --debt-use needs a --set or --add on debt", file=sys.stderr)
            return 2
        changes = [
            dataclasses.replace(c, use=args.debt_use) if c.name == "debt" else c for c in changes
        ]
    with get_db_connection() as conn:
        apply_migrations(conn)
        try:
            result = revalue(conn, args.run_id, changes)
        except WhatIfError as e:
            print(f"REFUSED ({e.code}): {e.text}")
            return 1
    print(json.dumps(result.to_dict(), indent=2) if args.json else render_whatif(result))
    return 0


def parse_steps(text: str) -> list[float]:
    """A comma-separated list of shifts in fractions, e.g. "-0.01,0,0.01" (pass a list that
    starts with a minus as --wacc-steps=-0.01,0.01)."""
    try:
        return [float(x) for x in text.split(",") if x.strip()]
    except ValueError as e:
        raise argparse.ArgumentTypeError(
            f"steps must be numbers separated by commas: {text}"
        ) from e


def _render_block(g: Grid, b: Block, title: str) -> list[str]:
    out = [f"{title}: {b.terminal_formula.text}"]
    corner = "WACC / growth"
    out.append(f"  {corner:>14} " + " ".join(f"{x:>11.2%}" for x in g.growth_values))
    reasons = []
    for i, row in enumerate(b.cells):
        cells = []
        for j, c in enumerate(row):
            if c.value_per_share is None:
                if c.gap and c.gap.text not in reasons:
                    reasons.append(c.gap.text)
                cells.append(f"{'n/a':>11}")
            else:
                mark = "*" if (i, j) == (g.run_point["row"], g.run_point["column"]) else " "
                cells.append(f"{c.value_per_share:>10.2f}{mark}")
        out.append(f"  {g.wacc_values[i]:>14.2%} " + " ".join(cells))
    if reasons:
        out.append(f"  n/a: no value ({'; '.join(reasons)})")
    for s in (b.wacc_spread, b.growth_spread):
        if s.per_point is None:
            out.append(f"  along {s.axis}: no spread ({s.gap})")
        else:
            out.append(
                f"  along {s.axis}: {s.low_value:.2f} to {s.high_value:.2f} "
                f"({s.low_change_pct:+.1%} to {s.high_change_pct:+.1%}), "
                f"{s.per_point:+.2%} of the value per point"
            )
    if b.reinvestment_rate is not None:
        out.append(f"  year-5 reinvestment rate {b.reinvestment_rate:.1%}")
    return out


def render_grid(g: Grid) -> str:
    """The run's table, the contrast table, their spreads and the notes, for the terminal."""
    out = [
        f"Sensitivity of {g.run_id} ({g.ticker} as of {g.as_of}, {g.currency} per share); "
        "* is the run's own point"
    ]
    out += _render_block(g, g.method, f"This run's method ({g.method.terminal_method})")
    out += _render_block(g, g.contrast, f"Contrast ({g.contrast.terminal_method})")
    for note in g.notes:
        out.append(f"Note: {note.text}")
    return "\n".join(out)


def cmd_sensitivity(args: argparse.Namespace) -> int:
    kwargs = {}
    if args.wacc_steps is not None:
        kwargs["wacc_steps"] = args.wacc_steps
    if args.growth_steps is not None:
        kwargs["growth_steps"] = args.growth_steps
    with get_db_connection() as conn:
        apply_migrations(conn)
        try:
            result = grid(conn, args.run_id, **kwargs)
        except GridError as e:
            print(f"REFUSED ({e.code}): {e.text}")
            return 1
    print(json.dumps(result.to_dict(), indent=2) if args.json else render_grid(result))
    return 0


def render_sources(r, name: str | None = None) -> str:
    out = [f"Sources of {r.run_id} ({r.ticker}, as of {r.as_of})"]
    if not r.recorded:
        out.append("Not recorded: this run was stored before sources were (try --backfill).")
    for row in r.rows:
        if name and row["name"] != name:
            continue
        value = "—" if row["value"] is None else f"{row['value']:,.6g}"
        out.append(f"  {row['name']:28} {row['period']:9} {value:>14}")
        for item in row["sources"]:
            out.append(f"      {_describe_source(item)}")
    return "\n".join(out)


def _describe_source(item: dict) -> str:
    kind = item["kind"]
    if kind == "filing":
        filing = item["filing"]
        where = (
            f"{filing['form']} {filing['accession_no']} filed {filing['filed_at']}"
            if filing
            else "derived from " + ", ".join(f["accession_no"] for f in item["input_filings"])
        )
        return f"filing: {item['concept']} {item['period_end']} = {item['value']:,.6g} ({where})"
    if kind == "market":
        span = (
            item["start"] if item["start"] == item["end"] else f"{item['start']} to {item['end']}"
        )
        return f"market: {item['label']} {item['series']} {item['measure']} {span}"
    if kind == "owner_choice":
        who = f"{item['set_by']}, {item['set_on']}"
        return f"owner's choice: {item['choice']} = {item['value']} ({who})"
    if kind == "derived":
        refs = [
            f"{i['name']} {i['period']}" + (f" of {i['run_id']}" if "run_id" in i else "")
            for i in item["inputs"]
        ]
        return "from rows: " + ", ".join(refs)
    if kind == "rule":
        return f"rule: {item['text']}"
    return f"what-if: {item['how']} on {item['parent_run_id']} (was {item['before']:,.6g})"


def cmd_sources(args: argparse.Namespace) -> int:
    with get_db_connection() as conn:
        apply_migrations(conn)
        if args.backfill:
            if not (args.run_id or args.all):
                print("--backfill needs --run-id R or --all")
                return 2
            ids = (
                [args.run_id]
                if args.run_id
                else [r["run_id"] for r in conn.execute("SELECT run_id FROM runs ORDER BY run_id")]
            )
            counts: dict[str, int] = {}
            for run_id in ids:
                status, detail = backfill(conn, run_id)
                counts[status] = counts.get(status, 0) + 1
                if status not in ("filled", "already_recorded"):
                    print(f"{run_id}: {status} {detail}".rstrip())
            print("Backfill: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
            return 0
        if not args.run_id:
            print("--run-id is required")
            return 2
        try:
            result = run_sources(conn, args.run_id)
        except SourceError as e:
            print(f"REFUSED: {e}")
            return 1
    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(render_sources(result, args.name))
    return 0


def render_notes(r: RunNotes) -> str:
    head = f"Notes of {r.run_id}" + ("" if r.recorded else " (stored as text only: no codes)")
    lines = [
        f"- [{WARNING_GROUPS.get(note_group(n.code) or '', 'Not coded')}] [{n.code}] {n.text}"
        for n in r.notes
    ] or ["None."]
    return "\n".join([head, *lines])


def cmd_notes(args: argparse.Namespace) -> int:
    with get_db_connection() as conn:
        apply_migrations(conn)
        if args.backfill:
            if not (args.run_id or args.all):
                print("--backfill needs --run-id R or --all")
                return 2
            ids = (
                [args.run_id]
                if args.run_id
                else [r["run_id"] for r in conn.execute("SELECT run_id FROM runs ORDER BY run_id")]
            )
            counts: dict[str, int] = {}
            for run_id in ids:
                status, detail = backfill_notes(conn, run_id)
                counts[status] = counts.get(status, 0) + 1
                if detail or status not in ("filled", "already_recorded", "no_notes"):
                    print(f"{run_id}: {status} {detail}".rstrip())
            print("Backfill: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
            return 0
        if not args.run_id:
            print("--run-id is required")
            return 2
        try:
            result = run_notes(conn, args.run_id)
        except ValueError as e:
            print(f"REFUSED: {e}")
            return 1
    print(json.dumps(result.to_dict(), indent=2) if args.json else render_notes(result))
    return 0


def render_inputs(r) -> str:
    """The cells behind an answer, one block each, as plain text (the app reads --json)."""

    def num(v):
        return "—" if v is None else f"{v:,.6g}"

    out = [f"Inputs behind {', '.join(o['name'] + ' ' + o['period'] for o in r.outputs)}"]
    out.append(f"Run {r.run_id} ({r.ticker}), as known on {r.as_of}; {r.years} years of history")
    for cell in r.cells:
        rows = ", ".join(f"{x.period} {num(x.value)}" for x in cell.rows[:4])
        more = f" (+{len(cell.rows) - 4} more)" if len(cell.rows) > 4 else ""
        codes = sorted({x.method_code for x in cell.rows})
        out.append(f"\n{cell.name} [{', '.join(codes)}]: {rows}{more}")
        if cell.gap:
            out.append(f"  no history: {cell.gap.code}")
        for note in cell.notes:
            out.append(f"  note: [{note.code}] {note.text}")
        for s in cell.history:
            q = f" Q{s.fiscal_quarter}" if s.fiscal_quarter else ""
            head = (
                f"  {s.measure} by {s.frequency}{q} ({s.basis}{', primary' if s.primary else ''})"
            )
            pts = "; ".join(
                f"{p.period}{'*' if p.used else ''} "
                + (
                    num(p.value)
                    if p.missing is None
                    else p.missing.params.get("reason", p.missing.code)
                )
                for p in s.points
            )
            out.append(f"{head}: {pts}")
    out.append("\n* used by the assumption")
    return "\n".join(out)


def cmd_inputs(args: argparse.Namespace) -> int:
    outputs = []
    for item in args.output:
        name, _, period = item.partition(":")
        outputs.append((name, period or "-"))
    with get_db_connection() as conn:
        apply_migrations(conn)
        try:
            result = inputs_behind(conn, args.run_id, outputs, years=args.years)
        except InputsError as e:
            print(f"REFUSED [{e.code}]: {e}")
            return 1
    print(json.dumps(result.to_dict(), indent=2) if args.json else render_inputs(result))
    return 0


def build_parser() -> argparse.ArgumentParser:
    """The whole command line, built without parsing anything (tests read it, #744)."""
    parser = argparse.ArgumentParser(prog="python -m domains.analysis")
    commands = parser.add_subparsers(dest="command", required=True)

    dcf = commands.add_parser("dcf", help="baseline DCF runs")
    target = dcf.add_mutually_exclusive_group(required=True)
    target.add_argument("--ticker")
    target.add_argument("--all", action="store_true", help="the Phase 1 universe")
    dcf.add_argument(
        "--as-of",
        type=day,
        action="append",
        help="YYYY-MM-DD, repeatable (default: the last day that has ended in New York)",
    )
    dcf.set_defaults(func=cmd_dcf)

    rep = commands.add_parser("reproduce", help="value stored runs again and compare")
    which = rep.add_mutually_exclusive_group(required=True)
    which.add_argument("--run-id")
    which.add_argument("--all", action="store_true", help="every stored run")
    rep.add_argument(
        "--rebuild", action="store_true", help="also rebuild the assumptions from data and compare"
    )
    rep.set_defaults(func=cmd_reproduce)

    fb = commands.add_parser("fallbacks", help="compare each fallback with its primary item")
    fb.add_argument(
        "--as-of", type=day, help="YYYY-MM-DD (default: the last day ended in New York)"
    )
    fb.set_defaults(func=cmd_fallbacks)

    sim = commands.add_parser("simulate", help="Monte Carlo of a stored run under shocks")
    sim.add_argument("--run-id", required=True)
    sim.add_argument("--shocks", required=True, help="CSV of shocks")
    sim.add_argument("--n", type=int, default=DEFAULT_SAMPLES, help="samples")
    sim.add_argument("--seed", type=int, help="default: a fresh seed, stored with the run")
    sim.set_defaults(func=cmd_simulate)

    rsim = commands.add_parser("reproduce-sim", help="run a stored simulation again and compare")
    rsim.add_argument("--sim-id", required=True)
    rsim.set_defaults(func=cmd_reproduce_sim)

    rp = commands.add_parser("reported", help="a period's reported figures and named ratios")
    rp.add_argument("--ticker", required=True)
    rp.add_argument(
        "--period",
        action="append",
        required=True,
        help="FY2025, FY2025Q4, latest-quarter or latest-year; repeatable",
    )
    rp.add_argument(
        "--as-of",
        type=day,
        help="YYYY-MM-DD: only filings public by then (default: the last day ended in New York)",
    )
    rp.add_argument("--json", action="store_true", help="print JSON for the app")
    rp.set_defaults(func=cmd_reported)

    rs = commands.add_parser("series", help="several years or quarters together (backlog #297)")
    rs.add_argument("--ticker", required=True)
    rs.add_argument(
        "--period",
        action="append",
        required=True,
        help="FY2025 or FY2025Q4 (or latest-year, latest-quarter); repeat, all years or all "
        "quarters",
    )
    rs.add_argument(
        "--as-of",
        type=day,
        help="YYYY-MM-DD: only filings public by then (default: the last day ended in New York)",
    )
    rs.add_argument("--json", action="store_true", help="print JSON for the app")
    rs.set_defaults(func=cmd_series)

    wi = commands.add_parser("whatif", help="a stored run valued again with inputs changed")
    wi.add_argument("--run-id", required=True)
    wi.add_argument(
        "--set",
        action="append",
        metavar="NAME[@PERIOD]=VALUE",
        help="set an input (fractions for rates: 0.05 = 5%%); repeatable",
    )
    wi.add_argument(
        "--add",
        action="append",
        metavar="NAME[@PERIOD]=DELTA",
        help="add to an input (0.01 = one point); repeatable",
    )
    wi.add_argument(
        "--switch",
        action="append",
        metavar="terminal_method=METHOD",
        help="value under the other terminal formula (gordon_fcff or value_driver_ronic_wacc)",
    )
    wi.add_argument(
        "--debt-use",
        metavar="USE",
        help="what a debt change is for: buyback (more debt buys shares back at the as-of price, "
        "less debt is repaid with new shares)",
    )
    wi.add_argument("--json", action="store_true", help="print JSON for the app")
    wi.set_defaults(func=cmd_whatif)

    se = commands.add_parser(
        "sensitivity", help="value per share over WACC × terminal growth on a stored run"
    )
    se.add_argument("--run-id", required=True)
    se.add_argument(
        "--wacc-steps",
        type=parse_steps,
        metavar="S,S,...",
        help="shifts from the run's WACC (0.01 = one point; write --wacc-steps=-0.01,0.01)",
    )
    se.add_argument(
        "--growth-steps",
        type=parse_steps,
        metavar="S,S,...",
        help="shifts from the run's terminal growth (write --growth-steps=-0.005,0.005)",
    )
    se.add_argument("--json", action="store_true", help="print JSON for the app")
    se.set_defaults(func=cmd_sensitivity)

    so = commands.add_parser("sources", help="where each assumption of a stored run came from")
    so.add_argument("--run-id", help="the run (with --backfill: only this run)")
    so.add_argument("--name", help="only this assumption, in the table")
    so.add_argument("--json", action="store_true", help="print JSON for the app")
    so.add_argument(
        "--backfill",
        action="store_true",
        help="give older runs their sources, when their rows rebuild exactly",
    )
    so.add_argument("--all", action="store_true", help="with --backfill: every stored run")
    so.set_defaults(func=cmd_sources)

    dc = commands.add_parser(
        "debt-checks", help="where the debt-due-within-a-year rules fire or nearly do (#421)"
    )
    dc.add_argument("--ticker", help="one company (default: every company)")
    dc.add_argument("--as-of", type=day, help="YYYY-MM-DD (default: the last ended New York day)")
    dc.add_argument("--near-misses", action="store_true", help="only the near misses")
    dc.set_defaults(func=cmd_debt_checks)

    ms = commands.add_parser(
        "misdated-scan", help="figures a filing may have put under the wrong year (#613)"
    )
    ms.add_argument("--ticker", help="one company (default: every company)")
    ms.add_argument("--as-of", type=day, help="YYYY-MM-DD (default: the last ended New York day)")
    ms.set_defaults(func=cmd_misdated_scan)

    ts = commands.add_parser(
        "tax-screen", help="where the tax rate's year screen fires or nearly does (#405)"
    )
    ts.add_argument("--ticker", help="one company (default: every company)")
    ts.add_argument("--as-of", type=day, help="YYYY-MM-DD (default: the last ended New York day)")
    ts.set_defaults(func=cmd_tax_screen)

    tr = commands.add_parser(
        "tax-reconciliation",
        help="how much of each year's tax reconciliation the filings tag, and its one-offs (#939)",
    )
    tr.add_argument("--ticker", help="one company (default: every company)")
    tr.add_argument("--as-of", type=day, help="YYYY-MM-DD (default: the last ended New York day)")
    tr.add_argument(
        "--source",
        choices=("companyfacts", "fsn"),
        default="companyfacts",
        help="companyfacts (#939) or fsn: the tables as the 10-K presents them (#943)",
    )
    tr.set_defaults(func=cmd_tax_reconciliation)

    fr = commands.add_parser(
        "fresh-runs",
        help="a new baseline for each date whose newest run was read under older rules (#626)",
    )
    fr.add_argument("--ticker", help="one company (default: every company)")
    fr.add_argument("--newest", action="store_true", help="only each company's newest stale date")
    fr.add_argument("--dry-run", action="store_true", help="list the dates, build nothing")
    fr.set_defaults(func=cmd_fresh_runs)

    no = commands.add_parser("notes", help="a stored run's warnings, as codes (backlog #172)")
    no.add_argument("--run-id", help="the run (with --backfill: only this run)")
    no.add_argument("--json", action="store_true", help="print JSON for the app")
    no.add_argument(
        "--backfill",
        action="store_true",
        help="give older runs their codes, when the rebuilt text matches exactly",
    )
    no.add_argument("--all", action="store_true", help="with --backfill: every stored run")
    no.set_defaults(func=cmd_notes)

    ib = commands.add_parser(
        "inputs", help="each input behind an answer, with its history (backlog #471)"
    )
    ib.add_argument("--run-id", required=True)
    ib.add_argument(
        "--output",
        action="append",
        required=True,
        help="an output the answer shows, NAME:PERIOD (e.g. revenue:FY2026Q4, value_per_share)",
    )
    ib.add_argument("--years", type=int, default=DEFAULT_YEARS, help="fiscal years, 3 to 10")
    ib.add_argument("--json", action="store_true", help="print JSON for the app")
    ib.set_defaults(func=cmd_inputs)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
