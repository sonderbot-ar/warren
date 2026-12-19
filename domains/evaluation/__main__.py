"""Command line for the evaluation harness.

    python -m domains.evaluation run [--case AAPL_2020-02-17 ...] [--cases-file PATH]
        [--guidance PATH]
    python -m domains.evaluation report --batch eval_2026-10-30_1
    python -m domains.evaluation backtest [--guidance PATH] [--case ID ...] [--actuals-as-of D]
    python -m domains.evaluation reproduce --batch BATCH [--guidance PATH]

`run` scores every case in the case file (or the ones named) and writes
data/reports/eval/<batch_id>.md. Cases that can't be scored are listed with their reason; it exits
1 only when no case could be scored. With `--guidance`, the cases it covers are also simulated
under the shocks their company guidance implies and scored as `with_shocks` (M4). `report`
writes a stored batch's report again.

`backtest` (M8) scores every case in five variants on the run the AI's shocks were sized on:
baseline, naive, guidance shocks (with --guidance) and the AI's named and masked shocks, and
writes the M3 report and data/reports/eval/<batch_id>_backtest.md. Actuals are those public by the
last ended day, or by `--actuals-as-of` (M10's pre-registered date), which must have ended.
`reproduce` scores a stored
backtest batch again from stored data and checks every row to the cent; it exits 1 on any
difference.

    python -m domains.evaluation ranges origins [--ticker T ...] [--from D] [--to D]
    python -m domains.evaluation ranges test [--batch EVAL_BATCH] [--guidance PATH]
    python -m domains.evaluation ranges reproduce --build B [--guidance PATH]
    python -m domains.evaluation ranges run --run-id R [--sim-id S] [--scaled] [--json]
    python -m domains.evaluation ranges scaled-test [--build B]
    python -m domains.evaluation ranges streak-test [--out FILE] [--write]
    python -m domains.evaluation ranges streak-why [--out FILE]
    python -m domains.evaluation ranges bias-check [--out FILE]
    python -m domains.evaluation ranges coverage-tests [--build B] [--out FILE]

M9 (honest ranges): `origins` runs the baseline on the 1st of every month for every company and
stores each forecast quarter's miss; `test` builds every range from the misses public on its
date, scores the rolling test and (with --batch) the backtest's cases, and writes
data/reports/eval/<build_id>_ranges.md; `reproduce` checks a stored build to the cent. `run`
(backlog #144) gives any stored run its range and the range's track record, as of the run's date;
`--json` prints it for the app. It writes nothing.

    python -m domains.evaluation track-record --ticker T [--as-of D] [--scaled] [--json]

`track-record` (backlog #145) shows how well Warren has forecast one company: every past
monthly forecast quarter beside its first-reported actual, the benchmark's miss and whether the
range held, with summaries. Without --as-of it uses the last day ended in New York. It writes
nothing.

    python -m domains.evaluation past-events --ticker T --event-type E [--as-of D] [--json]

`past-events` (backlog #146) answers a question about an event: the case library's past cases of
that type, chosen by rule, each with the forecast made the day before, what was reported after
and that miss beside the company's usual miss, plus n, the thin-evidence flag and the metrics to
watch. Without --as-of it uses the last day ended in New York. It writes nothing.

    python -m domains.evaluation rescore [--ticker T ...] [--actuals-as-of D]

`rescore` (backlog #633) scores every M9 monthly origin's run of the time and its fresh run
under today's reading rules (v0.10.60) against the same first-reported actuals, and writes
data/reports/eval/rescore_hindsight.md, labelled "Scored with today's rules (hindsight)". It is
not the forecast record and stores nothing.
"""

import argparse
import sys
from datetime import UTC, date, datetime
from pathlib import Path

from domains.cases.library import CASES_PATH, cases_sha256, load_cases
from domains.evaluation import backtest_report
from domains.evaluation.backtest_batch import reproduce_batch, run_backtest
from domains.evaluation.guidance import guidance_sha256, load_guides
from domains.evaluation.harness import run_batch
from domains.evaluation.report import load_rows, summary, write_report
from shared_kernel.calendar import last_ended_day
from shared_kernel.cli import day, year
from shared_kernel.config import PROJECT_ROOT
from shared_kernel.database import apply_migrations, get_db_connection


def _shown(path: Path) -> Path:
    return path.relative_to(PROJECT_ROOT) if path.is_relative_to(PROJECT_ROOT) else path


def cmd_run(args: argparse.Namespace) -> int:
    path = Path(args.cases_file)
    cases = load_cases(path)
    if args.case:
        unknown = set(args.case) - {c.case_id for c in cases}
        if unknown:
            print(f"Unknown case ids: {sorted(unknown)}")
            return 2
        cases = [c for c in cases if c.case_id in args.case]
    with get_db_connection() as conn:
        apply_migrations(conn)
        guides = sha = None
        if args.guidance:
            guides, sha = load_guides(Path(args.guidance)), guidance_sha256(Path(args.guidance))
        batch_id = run_batch(conn, cases, cases_sha256(path), guides=guides, guidance_sha256=sha)
        report = write_report(conn, batch_id)
        failed = conn.execute(
            "SELECT case_id, reason FROM eval_failures WHERE batch_id = ?", (batch_id,)
        ).fetchall()
        stats = summary(load_rows(conn, batch_id))
    for f in failed:
        print(f"{f['case_id']:18} FAILED: {f['reason']}")
    for item in ("revenue", "ebit"):
        s = stats.get((item, None))
        if s:
            print(
                f"{item:8} median error baseline {s['baseline']:.4f}  naive {s['naive']:.4f}  "
                f"baseline beat naive {s['beat']:.0%}  (n={s['n']})"
            )
    print(f"{batch_id}  {len(cases) - len(failed)}/{len(cases)} cases scored  {_shown(report)}")
    return 1 if len(failed) == len(cases) else 0


def cmd_report(args: argparse.Namespace) -> int:
    with get_db_connection() as conn:
        apply_migrations(conn)
        print(_shown(write_report(conn, args.batch)))
    return 0


def _cases(args: argparse.Namespace):
    cases = load_cases(Path(args.cases_file))
    if getattr(args, "case", None):
        unknown = set(args.case) - {c.case_id for c in cases}
        if unknown:
            raise SystemExit(f"Unknown case ids: {sorted(unknown)}")
        cases = [c for c in cases if c.case_id in args.case]
    return cases


def _guides(args: argparse.Namespace):
    if not args.guidance:
        return None, None
    return load_guides(Path(args.guidance)), guidance_sha256(Path(args.guidance))


def _actuals_as_of(chosen: date | None, now: datetime | None = None) -> date | None:
    """A fixed actuals date, refused until it has ended (nothing filed later can count).

    The parser has already read it with `day`, so a mistyped date never gets here.
    """
    if chosen is None:
        return None
    last = last_ended_day(now or datetime.now(UTC))
    if chosen > last:
        raise SystemExit(f"--actuals-as-of {chosen} has not ended yet (last ended day: {last})")
    return chosen


def cmd_backtest(args: argparse.Namespace) -> int:
    cases = _cases(args)
    guides, sha = _guides(args)
    actuals_as_of = _actuals_as_of(args.actuals_as_of)
    with get_db_connection() as conn:
        apply_migrations(conn)
        from domains.evaluation.harness import EvaluationError

        try:
            batch_id = run_backtest(
                conn, cases, cases_sha256(Path(args.cases_file)), guides, sha,
                actuals_as_of=actuals_as_of, headline_rule_version=args.headline_rule,
            )  # fmt: skip
        except EvaluationError as e:  # a mix of news readings: nothing stored (backlog #890)
            raise SystemExit(f"backtest refused: {e}") from None
        m3 = write_report(conn, batch_id)
        m8 = backtest_report.write_report(conn, batch_id)
        failed = conn.execute(
            "SELECT case_id, reason FROM eval_failures WHERE batch_id = ?", (batch_id,)
        ).fetchall()
    for f in failed:
        print(f"{f['case_id']:18} FAILED: {f['reason']}")
    print(f"{batch_id}  {len(cases) - len(failed)}/{len(cases)} cases scored")
    print(f"  {_shown(m3)}\n  {_shown(m8)}")
    return 1 if len(failed) == len(cases) else 0


def cmd_reproduce(args: argparse.Namespace) -> int:
    guides, sha = _guides(args)
    with get_db_connection() as conn:
        apply_migrations(conn)
        check = reproduce_batch(conn, args.batch, load_cases(Path(args.cases_file)), guides, sha)
    for m in check.mismatches:
        print(f"MISMATCH {m}")
    print(f"code {check.code_then} → {check.code_now}")
    verdict = "OK" if check.ok else "FAILED"
    print(f"{verdict}  {args.batch}: {check.rows_checked} rows and "
          f"{check.simulations_checked} simulations checked")  # fmt: skip
    return 0 if check.ok else 1


def cmd_ranges_origins(args: argparse.Namespace) -> int:

    from domains.evaluation import ranges

    start = args.start if args.start is not None else ranges.FIRST_ORIGIN
    end = args.end if args.end is not None else ranges.LAST_ORIGIN
    with get_db_connection() as conn:
        apply_migrations(conn)
        counts = ranges.build_origins(conn, args.ticker, start, end)
        failed = conn.execute(
            "SELECT origin_id, reason FROM forecast_origins WHERE status = 'failed'"
        ).fetchall()
    for f in failed:
        print(f"{f['origin_id']:18} FAILED: {f['reason']}")
    print("origins: " + ", ".join(f"{n} {k}" for k, n in sorted(counts.items())))
    return 0


def cmd_ranges_test(args: argparse.Namespace) -> int:
    from datetime import UTC, datetime

    from domains.evaluation import ranges, ranges_report
    from shared_kernel.calendar import last_ended_day

    guides, sha = _guides(args)
    with get_db_connection() as conn:
        apply_migrations(conn)
        build_id = ranges.run_build(
            conn, last_ended_day(datetime.now(UTC)), args.batch, guides, sha,
            scaled=not args.no_scaled,
        )  # fmt: skip
        text = ranges_report.render(conn, build_id)
    path = PROJECT_ROOT / "data" / "reports" / "eval" / f"{build_id}_ranges.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"{build_id}  {_shown(path)}")
    return 0


def cmd_ranges_scaled_test(args: argparse.Namespace) -> int:
    """Backlog #125: the pooled misses scaled to each company, against M9's pooled range on the
    rolling test of a stored build (the newest by default); nothing is stored."""
    from domains.evaluation import ranges, scaled_ranges

    with get_db_connection() as conn:
        apply_migrations(conn)
        try:
            build_id = args.build or scaled_ranges.latest_build(conn)
            rows = scaled_ranges.scaled_rolling_rows(conn, build_id)
            drop, no_basis = scaled_ranges.no_basis_rows(conn, build_id)
        except ranges.RangeError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        text = scaled_ranges.render(conn, build_id, rows, no_basis, drop)
    path = PROJECT_ROOT / "data" / "reports" / "eval" / f"{build_id}_scaled.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"{build_id}  {_shown(path)}")
    return 0


def cmd_ranges_streak_test(args: argparse.Namespace) -> int:
    """Backlog #785 part 2a: does the scaled range cover worse while a streak of one-way misses
    is on? Writes the report; with --write, the result the run notes carry."""
    from domains.evaluation import ranges, streak

    with get_db_connection() as conn:
        apply_migrations(conn)
        try:
            result = streak.run_test(conn)
        except ranges.RangeError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
    text = streak.render(result)
    path = (
        Path(args.out)
        if args.out
        else (PROJECT_ROOT / "data" / "reports" / "eval" / f"streak_{result.measured_to}.md")
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if args.write:
        streak.write(result)
        print(f"wrote {_shown(streak.TEST_PATH)}")
    print(f"{_shown(path)}")
    return 0


def cmd_ranges_bias_check(args: argparse.Namespace) -> int:
    """Backlog #799 item 1: would correcting the forecast's recent one-way misses have helped?
    A report only; nothing is stored."""
    from domains.evaluation import bias_check, ranges

    with get_db_connection() as conn:
        apply_migrations(conn)
        try:
            result = bias_check.run_check(conn)
        except ranges.RangeError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
    path = (
        Path(args.out)
        if args.out
        else (PROJECT_ROOT / "data" / "reports" / "eval" / f"bias_check_{result.measured_to}.md")
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(bias_check.render(result), encoding="utf-8")
    print(f"{_shown(path)}")
    return 0


def cmd_ranges_coverage_tests(args: argparse.Namespace) -> int:
    """Backlog #862 item 3: do the ranges' misses come at the right rate, and in runs? A report
    only; nothing is stored."""
    from domains.evaluation import coverage_tests, ranges, scaled_ranges

    with get_db_connection() as conn:
        apply_migrations(conn)
        try:
            build_id = args.build or scaled_ranges.latest_build(conn)
            result = coverage_tests.run_tests(conn, build_id)
        except ranges.RangeError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
    if not result.cells:
        print(f"error: build {build_id} has no scored horizon-1 rows", file=sys.stderr)
        return 1
    path = (
        Path(args.out)
        if args.out
        else (PROJECT_ROOT / "data" / "reports" / "eval" / f"coverage_tests_{build_id}.md")
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(coverage_tests.render(result), encoding="utf-8")
    print(f"{_shown(path)}")
    return 0


def cmd_ranges_streak_why(args: argparse.Namespace) -> int:
    """Backlog #799 item 2: why the scaled range covers better during a streak. A report only;
    nothing is stored."""
    from domains.evaluation import ranges, streak_why

    with get_db_connection() as conn:
        apply_migrations(conn)
        try:
            result = streak_why.run_why(conn)
        except (ranges.RangeError, streak_why.PairingError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
    path = (
        Path(args.out)
        if args.out
        else (PROJECT_ROOT / "data" / "reports" / "eval" / f"streak_why_{result.measured_to}.md")
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(streak_why.render(result), encoding="utf-8")
    print(f"{_shown(path)}")
    return 0


def cmd_ranges_basis_flags_check(args: argparse.Namespace) -> int:
    """Backlog #789: the change-of-basis flags read on each year end and each flag's filing day
    (and the day before) against the final flags cut at that day; exit 1 on any difference."""
    from domains.evaluation import ranges, scaled_ranges

    with get_db_connection() as conn:
        apply_migrations(conn)
        try:
            build_id = args.build or scaled_ranges.latest_build(conn)
        except ranges.RangeError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        build = conn.execute(
            "SELECT actuals_as_of FROM range_builds WHERE build_id = ?", (build_id,)
        ).fetchone()
        if build is None:
            print(f"error: no range build {build_id!r}", file=sys.stderr)
            return 1
        final_on = date.fromisoformat(build["actuals_as_of"])
        last = args.to_year if args.to_year is not None else final_on.year
        if last < args.from_year:
            print(f"error: --to-year {last} is before --from-year {args.from_year}",
                  file=sys.stderr)  # fmt: skip
            return 2
        tickers = args.ticker or [r[0] for r in conn.execute(
            "SELECT DISTINCT ticker FROM forecast_origins ORDER BY ticker")]  # fmt: skip
        check = scaled_ranges.basis_flags_check(
            conn, tickers, final_on, range(args.from_year, last + 1)
        )
    print(f"build {build_id}")
    print("\n".join(scaled_ranges.render_check(check)))
    return 1 if check.failures else 0


def cmd_ranges_reproduce(args: argparse.Namespace) -> int:
    import json

    from domains.evaluation import ranges

    guides, sha = _guides(args)
    with get_db_connection() as conn:
        apply_migrations(conn)
        build = conn.execute(
            "SELECT notes FROM range_builds WHERE build_id = ?", (args.build,)
        ).fetchone()
        if build is None:
            print(f"no build {args.build}")
            return 2
        then = json.loads(build["notes"] or "{}").get("guidance_sha256")
        if then != sha:
            print(f"FAILED  guidance file hash {sha}, the build ran {then}")
            return 1
        check = ranges.reproduce_build(conn, args.build, guides)
    for m in check.mismatches[:50]:
        print(f"MISMATCH {m}")
    print(f"code {check.code_then} → {check.code_now}")
    verdict = "OK" if check.ok else f"FAILED ({len(check.mismatches)} mismatches)"
    print(f"{verdict}  {args.build}: {check.errors_checked} errors and {check.rows_checked} "
          "ranges checked")  # fmt: skip
    return 0 if check.ok else 1


def cmd_grid(args) -> int:
    """Write or check the grid file (M10): every company on every rule-picked date."""

    from domains.cases import grid

    end = args.end if args.end is not None else grid.GRID_END
    if args.write:
        cases = grid.write_grid(end=end)
        print(f"wrote {len(cases)} grid cases to {grid.GRID_PATH}")
    else:
        cases = grid.load_grid(end=end)
        print(f"OK  {grid.GRID_PATH.name}: {len(cases)} grid cases match the rule")
    _, left_out = grid.grid_cases(end=end)
    post = sum(grid.is_post_cutoff(c.event_date) for c in cases)
    dates = len({c.event_date for c in cases})
    print(f"{dates} dates; {len(cases) - post} pre-cutoff, {post} post-cutoff cases; "
          f"{len(left_out)} left out by rule")  # fmt: skip
    for case_id, reason in left_out:
        print(f"  left out {case_id}: {reason}")
    shared = grid.shared_with_hand_picked(cases)
    short = [c for c in cases if c.horizon_quarters < grid.HORIZON]
    print(f"{len(short)} with a shorter horizon (coverage guard); {len(shared)} shared with "
          f"hand-picked cases: {', '.join(shared) or 'none'}")  # fmt: skip
    return 0


def cmd_ranges_run(args: argparse.Namespace) -> int:
    import json

    from domains.evaluation import run_ranges
    from domains.evaluation.harness import EvaluationError

    with get_db_connection() as conn:
        apply_migrations(conn)
        try:
            result = run_ranges.run_ranges(
                conn, args.run_id, sim_id=args.sim_id, scaled=args.scaled
            )
        except EvaluationError as e:
            print(f"FAILED: {e}")
            return 1
    if args.json:
        print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(run_ranges.render(result), end="")
    return 0


def cmd_track_record(args: argparse.Namespace) -> int:
    import json

    from domains.evaluation import track_record
    from domains.evaluation.harness import EvaluationError

    as_of = args.as_of  # a date or None, parsed by `day`
    with get_db_connection() as conn:
        apply_migrations(conn)
        try:
            result = track_record.track_record(conn, args.ticker, as_of, scaled=args.scaled)
        except EvaluationError as e:
            print(f"FAILED: {e}")
            return 1
    if args.json:
        print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(track_record.render(result), end="")
    return 0


def cmd_past_events(args: argparse.Namespace) -> int:
    import json

    from domains.evaluation import past_events
    from domains.evaluation.harness import EvaluationError

    as_of = args.as_of  # a date or None, parsed by `day`
    with get_db_connection() as conn:
        apply_migrations(conn)
        try:
            result = past_events.past_events(conn, args.ticker, args.event_type, as_of)
        except EvaluationError as e:
            print(f"FAILED: {e}")
            return 1
    if args.json:
        print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(past_events.render(result), end="")
    return 0


def cmd_rescore(args: argparse.Namespace) -> int:
    from domains.evaluation import rescore

    actuals = args.actuals_as_of  # a date or None, parsed by `day`
    with get_db_connection() as conn:
        result = rescore.hindsight_rescore(conn, args.ticker, actuals)
    path = rescore.write_report(
        result, PROJECT_ROOT / "data" / "reports" / "eval" / "rescore_hindsight.md"
    )
    print(f"{rescore.LABEL}: {result.rescored} of {result.origins} origins re-scored, "
          f"{len(result.pairs)} quarter rows compared, {len(result.failed)} failed")  # fmt: skip
    for x in rescore.summary(result):
        if x.ticker == "All":
            print(f"  {x.item}: mean absolute error {100 * x.old_mae:.2f} -> {100 * x.new_mae:.2f}"
                  f" ({x.moved} moved: {x.better} better, {x.worse} worse)")  # fmt: skip
    print(f"wrote {_shown(path)}")
    if result.failed:  # any origin that could not be scored fails the command (#635 item 1)
        n = len(result.failed)
        unit = "origin" if n == 1 else "origins"
        print(f"error: {n} {unit} could not be scored; see the report's"
              " \"Fresh runs that could not be scored\"", file=sys.stderr)  # fmt: skip
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    """The whole command line, built without parsing anything (tests read it, #744)."""
    parser = argparse.ArgumentParser(prog="python -m domains.evaluation")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="score the baseline on the case library")
    run.add_argument("--case", action="append", help="a case id (repeatable); default: all")
    run.add_argument("--cases-file", default=str(CASES_PATH))
    run.add_argument("--guidance", help="transcribed company guidance (M4); default: none")
    run.set_defaults(func=cmd_run)
    rep = commands.add_parser("report", help="write a stored batch's report again")
    rep.add_argument("--batch", required=True)
    rep.set_defaults(func=cmd_report)
    bt = commands.add_parser("backtest", help="score all five variants (M8)")
    bt.add_argument("--case", action="append", help="a case id (repeatable); default: all")
    bt.add_argument("--cases-file", default=str(CASES_PATH))
    bt.add_argument("--guidance", help="transcribed company guidance (M4); default: none")
    bt.add_argument(
        "--actuals-as-of", type=day, help="score actuals public by this ended day (M10)"
    )
    bt.add_argument(
        "--headline-rule", type=int, help="score only cases whose news read this headline rule "
        "version; the others are stored as failures (default: refuse a mix, backlog #890)",
    )  # fmt: skip
    bt.set_defaults(func=cmd_backtest)
    rp = commands.add_parser("reproduce", help="score a stored backtest batch again")
    rp.add_argument("--batch", required=True)
    rp.add_argument("--cases-file", default=str(CASES_PATH))
    rp.add_argument("--guidance", help="the guidance file the batch ran with, if any")
    rp.set_defaults(func=cmd_reproduce)
    rg = commands.add_parser("ranges", help="honest ranges from past errors (M9)")
    rcmd = rg.add_subparsers(dest="ranges_command", required=True)
    ro = rcmd.add_parser("origins", help="run the baseline monthly and store its misses")
    ro.add_argument("--ticker", action="append", help="a ticker (repeatable); default: all")
    ro.add_argument("--from", dest="start", type=day, help="first origin day, YYYY-MM-DD")
    ro.add_argument("--to", dest="end", type=day, help="last origin day, YYYY-MM-DD")
    ro.set_defaults(func=cmd_ranges_origins)
    rt = rcmd.add_parser("test", help="build every range and write the report")
    rt.add_argument("--batch", help="an M8 backtest batch whose cases to range")
    rt.add_argument("--guidance", help="the guidance file the batch ran with, if any")
    rt.add_argument("--no-scaled", action="store_true",
                    help="store M9's two pools only, not the scaled pool (#785)")  # fmt: skip
    rt.set_defaults(func=cmd_ranges_test)
    rr = rcmd.add_parser("reproduce", help="check a stored build to the cent")
    rr.add_argument("--build", required=True)
    rr.add_argument("--guidance", help="the guidance file the build ran with, if any")
    rr.set_defaults(func=cmd_ranges_reproduce)
    rsc = rcmd.add_parser("scaled-test", help="misses scaled to each company, against pooled")
    rsc.add_argument("--build", help="a stored range build (default: the newest)")
    rsc.set_defaults(func=cmd_ranges_scaled_test)
    rst = rcmd.add_parser("streak-test", help="does a streak of one-way misses hurt coverage")
    rst.add_argument("--out", type=Path, help="where to write the report")
    rst.add_argument("--write", action="store_true", help="store the result the notes carry")
    rst.set_defaults(func=cmd_ranges_streak_test)
    rsw = rcmd.add_parser("streak-why", help="why the scaled range covers better in a streak")
    rsw.add_argument("--out", type=Path, help="where to write the report")
    rsw.set_defaults(func=cmd_ranges_streak_why)
    rbc = rcmd.add_parser("bias-check", help="would a recent-miss correction have helped")
    rbc.add_argument("--out", type=Path, help="where to write the report")
    rbc.set_defaults(func=cmd_ranges_bias_check)
    rct = rcmd.add_parser("coverage-tests", help="miss rate and runs of misses (#862)")
    rct.add_argument("--build", help="a stored range build (default: the newest)")
    rct.add_argument("--out", type=Path, help="where to write the report")
    rct.set_defaults(func=cmd_ranges_coverage_tests)
    rbf = rcmd.add_parser(
        "basis-flags-check", help="are the change-of-basis flags point in time (#789)"
    )
    rbf.add_argument("--build", help="a stored range build (default: the newest)")
    rbf.add_argument("--ticker", action="append", help="a ticker (repeatable); default: all")
    rbf.add_argument("--from-year", type=year, default=2019, help="first year end checked")
    rbf.add_argument("--to-year", type=year, help="last year end checked (default: the build's)")
    rbf.set_defaults(func=cmd_ranges_basis_flags_check)
    gr = commands.add_parser("grid", help="write or check the rule-dated grid cases (M10)")
    gr.add_argument("--write", action="store_true", help="regenerate the file from the rule")
    gr.add_argument(
        "--end", type=day, help="the last grid date, YYYY-MM-DD; default: grid.GRID_END"
    )
    gr.set_defaults(func=cmd_grid)

    rn = rcmd.add_parser("run", help="a stored run's range and the range's track record")
    rn.add_argument("--run-id", required=True)
    rn.add_argument("--sim-id", help="a simulation of the run: the range on its shocked samples")
    rn.add_argument("--json", action="store_true", help="print JSON for the app")
    rn.add_argument(
        "--scaled",
        action="store_true",
        help="add the range resized to the company and its track record (#785)",
    )
    rn.set_defaults(func=cmd_ranges_run)
    tr = commands.add_parser("track-record", help="how well Warren has forecast one company")
    tr.add_argument("--ticker", required=True)
    tr.add_argument("--as-of", type=day, help="YYYY-MM-DD; default: the last day ended in New York")
    tr.add_argument("--json", action="store_true", help="print JSON for the app")
    tr.add_argument(
        "--scaled",
        action="store_true",
        help="add the range resized to the company and its record (#785)",
    )
    tr.set_defaults(func=cmd_track_record)
    pe = commands.add_parser("past-events", help="past cases of an event type, chosen by rule")
    pe.add_argument("--ticker", required=True, help="the company the question is about")
    pe.add_argument("--event-type", required=True, help="e.g. guidance, m_and_a, policy")
    pe.add_argument("--as-of", type=day, help="YYYY-MM-DD; default: the last day ended in New York")
    pe.add_argument("--json", action="store_true", help="print JSON for the app")
    pe.set_defaults(func=cmd_past_events)
    rs = commands.add_parser("rescore", help="hindsight: the M9 origins on the fresh runs")
    rs.add_argument("--ticker", action="append", help="a ticker (repeatable); default: all")
    rs.add_argument("--actuals-as-of", type=day, help="first-reported actuals known by this day")
    rs.set_defaults(func=cmd_rescore)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
