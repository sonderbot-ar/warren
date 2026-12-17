"""Command line for the one-command pipeline (M7). `python main.py ...` is the same command.

    python main.py run --ticker MSFT [--as-of 2022-06-02] [--variant named|masked|both]
                       [--review auto|manual|later] [--seed N] [--n 10000] [--refresh]
                       [--offline] [--max-tokens-total N]
    python main.py resume --pipeline-id ID [--max-tokens-total N]
    python main.py show --pipeline-id ID
    python main.py reproduce --pipeline-id ID
    python main.py report --pipeline-id ID
    python main.py simulations --run-id R [--pipeline-id ID] [--check] [--json]
    python main.py run-grid --max-usd 10 [--ticker T ...] [--from D] [--to D] [--since T]
                            [--dry-run]

`run` goes from filings to report for one company and date (without `--as-of`, the last day that
has ended in New York, backlog #128; a past date's report adds the forecast against what was
reported afterwards): fundamentals (SEC EDGAR, needs
SEC_USER_AGENT), prices and the risk-free rate (Yahoo Finance, FRED), a week of GDELT news, the
two LLM steps (key in WARREN_ANTHROPIC_API_KEY, or ANTHROPIC_API_KEY locally), the review, the
Monte Carlo and the report in data/reports/pipeline/. Every step's state is checkpointed in the
database and every step writes telemetry lines to data/telemetry/<pipeline id>.jsonl.
Review: `auto` (the default for any date more than 7 days old), `manual` (asks here), `later`
(stops; `resume` asks then). Exit codes: 0 done, 1 a step failed (`resume` retries it), 2 bad
arguments or setup, 3 the LLM budget was spent (`resume --max-tokens-total` continues), 4 waiting
for review.
"""

import argparse
import sys

from domains.analysis.montecarlo import reproduce_simulation
from domains.analysis.runs import reproduce
from domains.fundamentals.edgar_client import EdgarClient
from domains.llm import calls
from domains.llm.client import AnthropicClient
from domains.news.matching import HEADLINE_RULE_VERSIONS
from domains.orchestration import graph, nodes, report
from shared_kernel.calendar import last_ended_day
from shared_kernel.cli import day, utc_instant
from shared_kernel.config import DATA_DIR, REPORTS_DIR, ConfigError, anthropic_api_key
from shared_kernel.database import apply_migrations, get_db_connection, one_row

FOLDERS = graph.Folders(reports=REPORTS_DIR / "pipeline", telemetry=DATA_DIR / "telemetry")


def make_deps(conn) -> nodes.Deps:
    """The real sources; each client is built on first use."""
    return nodes.Deps(conn=conn, llm=lambda: AnthropicClient(anthropic_api_key()),
                      edgar=EdgarClient)  # fmt: skip


def _ask(waiting: dict) -> dict:
    """Ask a person approve, edit or reject for every open proposal (the M6 questions)."""
    if waiting.get("problem"):
        print(f"\nThose answers were not used: {waiting['problem']}")
    answers: dict[int, dict] = {}
    for variant, proposals in waiting["proposals"].items():
        for p in proposals:
            print(f"\n[{variant}] {p['driver']}: low {p['low']:.2f}  base {p['base']:.2f}  "
                  f"high {p['high']:.2f}  from Q{p['start_period']}, {p['horizon']} quarters, "
                  f"decay {p['decay']}\n{p['rationale']}")  # fmt: skip
            while True:
                choice = input("[a]pprove, [e]dit or [r]eject? ").strip().lower()
                if choice in ("a", "e", "r"):
                    break
            if choice == "a":
                answers[p["proposal_id"]] = {"action": "approve"}
            elif choice == "r":
                answers[p["proposal_id"]] = {"action": "reject", "reason": input("Why? ")}
            else:
                changes: dict[str, int | float] = {}
                for field in ("low", "base", "high", "start_period", "horizon", "decay"):
                    value = input(f"{field} [{p[field]}]: ").strip()
                    if value:
                        whole = field in ("start_period", "horizon")
                        changes[field] = int(value) if whole else float(value)
                answers[p["proposal_id"]] = {"action": "edit", "changes": changes}
    return answers


def _waiting(out: graph.Outcome) -> dict:
    """What a pipeline paused for review asks; `graph` always sets it with that status."""
    if out.waiting is None:
        raise nodes.PipelineError(f"{out.pipeline_id} is waiting for review with no question")
    return out.waiting


def _finish(out: graph.Outcome, deps: nodes.Deps, review: str) -> int:
    while out.status == "waiting_review" and review == "manual":
        out = graph.resume(deps, FOLDERS, out.pipeline_id, answers=_ask(_waiting(out)))
    if out.status == "waiting_review":
        n = sum(len(p) for p in _waiting(out)["proposals"].values())
        print(f"{out.pipeline_id}: waiting for review of {n} proposals. Continue with: "
              f"python main.py resume --pipeline-id {out.pipeline_id}")  # fmt: skip
        return 4
    if out.status == "failed":
        print(f"{out.pipeline_id}: FAILED: {out.error}")
        if isinstance(out.error, calls.BudgetSpent):
            print(f"Continue with: python main.py resume --pipeline-id {out.pipeline_id} "
                  "--max-tokens-total N")  # fmt: skip
            return 3
        if isinstance(out.error, ConfigError):
            return 2
        print(f"Fix the cause, then: python main.py resume --pipeline-id {out.pipeline_id}")
        return 1
    s = out.state
    if s is None:  # `graph` gives a done pipeline its state
        raise nodes.PipelineError(f"{out.pipeline_id} is done with no state")
    shocked = "  ".join(
        f"{v} p10 {x.p10:,.2f} p50 {x.p50:,.2f} p90 {x.p90:,.2f}" if x else f"{v} no shock"
        for v, x in s.sim.items()
    )
    print(f"{s.pipeline_id}  value per share baseline {s.baseline_value_per_share:,.2f}  "
          f"{shocked}\nreport {s.report_path}")  # fmt: skip
    return 0


def cmd_run(args) -> int:
    as_of = args.as_of  # a date or None, parsed by `day`
    if not args.offline:
        try:
            anthropic_api_key()  # before anything runs, so a missing key costs nothing
        except ConfigError as e:
            print(e, file=sys.stderr)
            return 2
    variants = None if args.variant is None else (
        ["named", "masked"] if args.variant == "both" else [args.variant])  # fmt: skip
    with get_db_connection() as conn:
        apply_migrations(conn)
        deps = make_deps(conn)
        if as_of is None:
            as_of = last_ended_day(deps.now())
            print(f"as of {as_of} (the latest day that has ended in New York)")
        try:
            out = graph.start(deps, FOLDERS, args.ticker, as_of, variants=variants,
                              review=args.review, seed=args.seed, n_samples=args.n,
                              budget=args.max_tokens_total, offline=args.offline,
                              refresh=args.refresh,
                              headline_rule=args.headline_rule)  # fmt: skip
        except Exception as e:  # tracing on: refused before anything runs
            print(e, file=sys.stderr)
            return 2
        return _finish(out, deps, out.state.review if out.state else "auto")


def cmd_resume(args) -> int:
    with get_db_connection() as conn:
        apply_migrations(conn)
        deps = make_deps(conn)
        out = graph.resume(deps, FOLDERS, args.pipeline_id, budget=args.max_tokens_total)
        review = out.state.review if out.state else "auto"
        return _finish(out, deps, "manual" if review in ("manual", "later") else review)


def cmd_show(args) -> int:
    with get_db_connection() as conn:
        apply_migrations(conn)
        steps = graph.history(conn, FOLDERS, args.pipeline_id)
    if not steps:
        print(f"No checkpoints for {args.pipeline_id}")
        return 2
    for step, node, changed in steps:
        print(f"{step:3}  {node:18} {', '.join(changed) or '(no change)'}")
    return 0


def cmd_reproduce(args) -> int:
    with get_db_connection() as conn:
        apply_migrations(conn)
        state = graph.final_state(conn, FOLDERS, args.pipeline_id)
        if state is None:
            print(f"{args.pipeline_id} is not done")
            return 2
        bad = 0
        run = reproduce(conn, state.run_id)
        print(f"{'OK' if run.ok else 'MISMATCH'} baseline {state.run_id} "
              f"{run.outputs_checked} outputs")  # fmt: skip
        bad += not run.ok
        for variant, sim in state.sim.items():
            if sim is None:
                continue
            set_id = state.proposal_set[variant]
            sized_on = one_row(conn.execute("SELECT run_id FROM proposal_sets WHERE set_id = ?",
                                            (set_id,)), f"proposal set {set_id}")[0]  # fmt: skip
            r = reproduce_simulation(conn, sim.sim_id)
            ok = r.ok and sized_on == state.run_id
            elsewhere = "" if sized_on == state.run_id else f", sized on {sized_on}"
            print(f"{'OK' if ok else 'MISMATCH'} {variant} {sim.sim_id} {r.outputs_checked} "
                  f"outputs{elsewhere}")  # fmt: skip
            for line in r.mismatches:  # backlog #93: say why
                print(f"         {line}")
            bad += not ok
        if state.range_errors_sha256 is not None:  # backlog #167
            now = graph.range_errors_sha256(conn, state.as_of)
            if now == state.range_errors_sha256:
                print(f"OK range misses {now[:12]}")
            else:
                print(f"MISMATCH range misses: stored {state.range_errors_sha256[:12]}, now "
                      f"{now[:12]}: the past misses were rebuilt or rescored after the report "
                      f"was written; `python main.py report --pipeline-id {state.pipeline_id}` "
                      "writes it again with the misses as they are now (the report line below "
                      "fails for the same reason)")  # fmt: skip
                bad += 1
        path = FOLDERS.reports / f"{state.pipeline_id}.md"
        same = path.exists() and report.body(path) == report.render(conn, state)
        print(f"{'OK' if same else 'MISMATCH'} report {path} (up to the trace)")
        bad += not same
    return 1 if bad else 0


def cmd_report(args) -> int:
    with get_db_connection() as conn:
        apply_migrations(conn)
        state = graph.final_state(conn, FOLDERS, args.pipeline_id)
        if state is not None and state.range_errors_sha256 is not None:
            state = graph.refresh_range(conn, FOLDERS, args.pipeline_id)  # backlog #167
        if state is None:
            print(f"{args.pipeline_id} is not done")
            return 2
        path = report.write_report(conn, state, FOLDERS.reports,
                                   FOLDERS.telemetry / f"{state.pipeline_id}.jsonl")  # fmt: skip
    print(path)
    return 0


def cmd_simulations(args) -> int:
    """A run's simulations, masked first, with their variant (backlog #201)."""
    import json

    from domains.orchestration.simulations import SimulationListError, run_simulations

    with get_db_connection() as conn:
        apply_migrations(conn)
        try:
            out = run_simulations(conn, args.run_id, check=args.check,
                                  pipeline_id=args.pipeline_id, folders=FOLDERS)  # fmt: skip
        except SimulationListError as e:
            print(e, file=sys.stderr)
            return 2
    if args.json:
        print(json.dumps(out.to_dict(), indent=2, sort_keys=True))
        return 0
    if not out.simulations:
        print(f"No simulation on {out.run_id}")
    for s in out.simulations:
        vps = s.value_per_share or {}
        made = [p.pipeline_id for p in s.pipelines] + s.backtests
        check = "" if s.reproduces is None else "  OK" if s.reproduces else "  MISMATCH"
        print(f"{'*' if s.primary else ' '} {s.variant:6} {s.sim_id}  seed {s.seed}  "
              f"n {s.n_samples:,}  value/share p10 {vps.get('p10', float('nan')):.2f} "
              f"p50 {vps.get('p50', float('nan')):.2f} p90 {vps.get('p90', float('nan')):.2f} "
              f"{s.currency}  by {', '.join(made) or 'hand'}{check}")  # fmt: skip
        for n in s.notes:
            print(f"    {n.code}: {n.text}")
        for m in s.mismatches:
            print(f"    {m}")
    for x in out.proposal_sets:
        if x.latest and not x.sim_ids:
            why = (
                "the model saw no impact" if x.no_impact
                else "the call failed" if x.status == "failed"
                else f"proposals {x.proposals}"
            )  # fmt: skip
            print(f"  {x.variant}: no simulation from set {x.set_id} ({why})")
    return 1 if any(s.reproduces is False for s in out.simulations) else 0


def cmd_run_grid(args) -> int:
    """Run the grid cases through the pipeline (M10), under one spending cap (moved here from
    evaluation's command line, backlog #751, so evaluation never imports the pipeline)."""

    from domains.cases import grid
    from domains.evaluation import grid_run

    cases = grid.load_grid()
    if args.ticker:
        cases = [c for c in cases if c.ticker in {t.upper() for t in args.ticker}]
    if args.start is not None:
        cases = [c for c in cases if c.event_date >= args.start]
    if args.end is not None:
        cases = [c for c in cases if c.event_date <= args.end]
    with get_db_connection() as conn:
        apply_migrations(conn)
        todo, done = grid_run.pending(conn, cases)
        if args.dry_run:
            dates = len({c.event_date for c in todo})
            print(f"{len(done)} grid cases done, {len(todo)} to run on {dates} dates; about "
                  f"${grid_run.estimate_usd(conn, len(todo)):.2f} of AI calls "
                  f"(${grid_run.ESTIMATE_USD:.2f} a case, the measured M7 date)")  # fmt: skip
            for c in todo[:10]:
                print(f"  next {c.case_id}")
            return 0
        anthropic_api_key()  # before anything runs, so a missing key costs nothing
        deps = make_deps(conn)

        def start(ticker, as_of, seed, budget):
            return graph.start(deps, FOLDERS, ticker, as_of, variants=["named", "masked"],
                               review="auto", seed=seed, budget=budget,
                               headline_rule=args.headline_rule)  # fmt: skip

        def resume(pipeline_id, budget):
            return graph.resume(deps, FOLDERS, pipeline_id, budget=budget)

        summary = grid_run.run_grid(conn, cases, args.max_usd, start, resume, since=args.since)
    print(f"{len(summary.done)} done now, {len(summary.done_before)} before, "
          f"{len(summary.failed)} failed, {len(summary.not_run)} not run; "
          f"${summary.spent_usd:.2f} spent")  # fmt: skip
    if summary.stopped:
        print(f"stopped: {summary.stopped}")
    return 0 if not summary.failed else 1


def build_parser() -> argparse.ArgumentParser:
    """The whole command line, built without parsing anything (tests read it, #744)."""
    parser = argparse.ArgumentParser(prog="python main.py")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="filings to report for one company and date")
    run.add_argument("--ticker", required=True)
    run.add_argument(
        "--as-of", type=day, help="YYYY-MM-DD (default: the last day ended in New York)"
    )
    run.add_argument("--variant", choices=("named", "masked", "both"),
                     help="default: both for an eval case, else named")  # fmt: skip
    run.add_argument("--review", choices=("auto", "manual", "later"),
                     help="default: auto for a date over 7 days old, else manual")  # fmt: skip
    run.add_argument("--seed", type=int, help="default: a fresh seed, stored with the pipeline")
    run.add_argument("--n", type=int, default=graph.DEFAULT_SAMPLES, help="samples")
    run.add_argument("--refresh", action="store_true", help="download every source again")
    run.add_argument("--offline", action="store_true", help="download nothing")
    run.add_argument("--max-tokens-total", type=int, default=calls.DEFAULT_BUDGET)
    run.add_argument("--headline-rule", type=int, choices=HEADLINE_RULE_VERSIONS,
                     help="the news headline rule version (default: today's)")  # fmt: skip
    run.set_defaults(func=cmd_run)
    res = sub.add_parser("resume", help="continue a failed or paused pipeline")
    res.add_argument("--pipeline-id", required=True)
    res.add_argument("--max-tokens-total", type=int, help="a larger LLM budget")
    res.set_defaults(func=cmd_resume)
    by_id = (("show", cmd_show, "every checkpoint, oldest first"),
             ("reproduce", cmd_reproduce, "check a pipeline to the cent"),
             ("report", cmd_report, "write a pipeline's report again"))  # fmt: skip
    for name, func, what in by_id:
        p = sub.add_parser(name, help=what)
        p.add_argument("--pipeline-id", required=True)
        p.set_defaults(func=func)
    sims = sub.add_parser("simulations", help="a run's simulations with their variant")
    sims.add_argument("--run-id", required=True)
    sims.add_argument("--pipeline-id", help="only the simulations this pipeline filed")
    sims.add_argument("--check", action="store_true", help="reproduce each to the cent")
    sims.add_argument("--json", action="store_true")
    sims.set_defaults(func=cmd_simulations)
    rgr = sub.add_parser("run-grid", help="run the grid cases through the pipeline (M10)")
    rgr.add_argument("--max-usd", type=float, required=True, help="the spending cap for AI calls")
    rgr.add_argument("--ticker", action="append", help="a ticker (repeatable); default: all")
    rgr.add_argument("--from", dest="start", type=day, help="first grid date, YYYY-MM-DD")
    rgr.add_argument("--to", dest="end", type=day, help="last grid date, YYYY-MM-DD")
    rgr.add_argument("--dry-run", action="store_true", help="list what would run and its cost")
    rgr.add_argument("--headline-rule", type=int, choices=HEADLINE_RULE_VERSIONS,
                     help="the news headline rule for cases that start fresh (default: today's); "
                     "a resumed case keeps its own")  # fmt: skip
    rgr.add_argument("--since", type=utc_instant, help="count AI spend from this UTC time "
                     "(YYYY-MM-DDTHH:MM:SSZ), so a restarted run stays under the same cap; "
                     "default: now")  # fmt: skip
    rgr.set_defaults(func=cmd_run_grid)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
