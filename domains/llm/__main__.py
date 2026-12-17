"""Command line for the LLM steps (M6).

    python -m domains.llm classify --case MSFT_2022-06-02 | --all-cases [--variant both]
    python -m domains.llm propose --case MSFT_2022-06-02 | --all-cases [--variant both]
    python -m domains.llm review --case MSFT_2022-06-02 [--auto]
    python -m domains.llm check-headlines
    python -m domains.llm stability
    python -m domains.llm report
    python -m domains.llm cluster-sample --seed 20261214
    python -m domains.llm cluster-report
    python -m domains.llm rule-effect --old-version 1 --new-version 2

`classify`, `propose` and `check-headlines` call the model (key in WARREN_ANTHROPIC_API_KEY, or
ANTHROPIC_API_KEY locally) and stop cleanly when the batch has used `--max-tokens-total`. With
`--dry-run` they call nothing: they render every prompt on a throwaway copy of the database and
print calls and estimated tokens per node.
`review --auto` records every proposal as auto-approved (eval cases: a person today knows what
happened next). The report goes to data/reports/llm/. `cluster-sample` draws pairs from the events
the AI reads, to count stories the news grouping merged or split wrongly; `cluster-report` scores
their labels (backlog #859). `rule-effect` shows what moving the stored event runs from one
headline rule version to another would change in the events the AI reads, storing nothing
(backlog #867).
"""

import argparse
import sqlite3
import sys
import tempfile
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from domains.analysis.runs import run_baseline
from domains.cases.library import CASES_PATH, Case, load_cases
from domains.llm import calls, cluster_check, extract, headlines, propose, report, review
from domains.llm.client import AnthropicClient, LLMError, Reply
from domains.news.matching import (
    HEADLINE_RULE_VERSION,
    HEADLINE_RULE_VERSIONS,
    HeadlineRule,
    RuleNotFound,
    load_aliases,
    load_headline_rule,
    run_rule,
)
from domains.news.report import read_sample
from shared_kernel.config import DB_PATH, REPORTS_DIR, ConfigError, anthropic_api_key
from shared_kernel.database import apply_migrations, get_db_connection


class DryRunClient:
    """Records each request and answers none, so nothing is paid and nothing valid is stored."""

    def __init__(self):
        self.requests: list[tuple[str, int]] = []

    def call(self, model: str, system: str, user: str, schema: dict) -> Reply:
        self.requests.append((model, (len(system) + len(user)) // 4))
        raise LLMError("dry run")


def _cases(args) -> list[Case]:
    cases = load_cases(CASES_PATH)
    if not args.all_cases:
        cases = [c for c in cases if c.case_id in (args.case or [])]
    return cases


def _variants(args) -> tuple[extract.Variant, ...]:
    if args.variant == "both":
        return extract.VARIANTS
    return tuple(v for v in extract.VARIANTS if v == args.variant)


def _batch(command: str) -> str:
    return f"{command}_{datetime.now(UTC):%Y%m%dT%H%M%SZ}"


def _baseline_run(conn: sqlite3.Connection, case: Case) -> str:
    """The latest baseline run as of the case date, or a new one."""
    row = conn.execute(
        "SELECT run_id FROM runs WHERE ticker = ? AND as_of = ? AND seed IS NULL "
        "AND parent_run_id IS NULL "
        "ORDER BY created_at DESC, run_id DESC LIMIT 1",
        (case.ticker, case.event_date.isoformat()),
    ).fetchone()
    return row["run_id"] if row else run_baseline(conn, case.ticker, case.event_date)


class Refused(Exception):
    """A command refused before any AI call; each argument is one line to print."""


def _with_client(args, work) -> int:
    """Run `work(conn, client)` for real, or on a copy of the database with a dry-run client.

    `work` may raise `Refused` before its first call: the command then prints why and exits 2.
    For a real run the database is opened, and `work`'s checks run, only after the key is read;
    a check that must come first goes in the command before `_with_client` (backlog #899)."""
    try:
        return _run_work(args, work)
    except Refused as e:
        for line in e.args:
            print(line, file=sys.stderr)
        return 2


def _run_work(args, work) -> int:
    if not args.dry_run:
        try:
            client = AnthropicClient(anthropic_api_key())
        except ConfigError as e:
            print(e, file=sys.stderr)
            return 2
        with get_db_connection() as conn:
            apply_migrations(conn)
            try:
                work(conn, client)
            except calls.BudgetSpent as e:
                print(f"Stopped: {e}. Run the same command again to continue.")
                return 3
        return 0
    dry = DryRunClient()
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "dry.db"
        if DB_PATH.exists():  # the backup API also copies what is still in the WAL file
            with closing(sqlite3.connect(DB_PATH)) as src, closing(sqlite3.connect(copy)) as dst:
                src.backup(dst)
        with get_db_connection(copy) as conn:
            apply_migrations(conn)
            work(conn, dry)
    first = dry.requests[:: calls.ATTEMPTS]  # each question is asked ATTEMPTS times
    by_model = Counter(m for m, _ in first)
    tokens: Counter[str] = Counter()
    for m, t in first:
        tokens[m] += t
    for model, n in sorted(by_model.items()):
        print(f"dry run: {model}: {n} calls, about {tokens[model]:,} input tokens")
    if not first:
        print("dry run: no calls")
    return 0


def _label(rule: HeadlineRule | None) -> str:
    return f"v{rule.version}" if rule is not None else "none"


def case_rules(conn: sqlite3.Connection, cases: list[Case],
               version: int | None) -> dict[str, HeadlineRule | None]:  # fmt: skip
    """The headline rule `classify` reads for each case (backlog #899): the version asked for;
    else the rule of the case's latest event run in every variant that has one (not only the
    variants selected, so classifying one variant can't leave the other on another rule); else,
    for a case never classified, today's default. Raises `Refused`, before any AI call, for
    every case whose variants read different rules or whose rule no version gives today."""
    aliases = load_aliases(conn)
    if version is not None:
        rule = load_headline_rule(conn, aliases, version=version)
        return {c.case_id: rule for c in cases}
    out: dict[str, HeadlineRule | None] = {}
    problems = []
    for c in cases:
        runs = {v: r for v in extract.VARIANTS
                if (r := propose.latest_event_run(conn, c.case_id, v)) is not None}  # fmt: skip
        if not runs:
            out[c.case_id] = load_headline_rule(conn, aliases)
            continue
        try:
            rules = {v: run_rule(conn, r, aliases) for v, r in runs.items()}
        except RuleNotFound as e:
            problems.append(f"{c.case_id}: {e}")
            continue
        if len({r.sha256 if r else None for r in rules.values()}) > 1:
            read = ", ".join(f"{v} {_label(r)}" for v, r in rules.items())
            problems.append(f"{c.case_id}: its variants read different headline rules ({read})")
            continue
        out[c.case_id] = next(iter(rules.values()))
    if problems:
        raise Refused(*problems, "No case classified: pass --headline-rule to choose a version.")
    return out


def cmd_classify(args) -> int:
    cases = _cases(args)
    if not cases:
        print("No cases selected")
        return 2
    if not args.dry_run:  # a refusal comes before the key is read (#899 analyst)
        with get_db_connection() as conn:
            apply_migrations(conn)
            try:
                case_rules(conn, cases, args.headline_rule)
            except Refused as e:
                for line in e.args:
                    print(line, file=sys.stderr)
                return 2

    def work(conn, client):
        aliases = load_aliases(conn)
        rules = case_rules(conn, cases, args.headline_rule)  # every case before any call
        batch = _batch("classify")
        for c in cases:
            rule = rules[c.case_id]
            out = extract.classify_case(conn, client, c.case_id, c.ticker, c.event_date, aliases,
                                        rule, _variants(args), batch,
                                        args.max_tokens_total)  # fmt: skip
            print(f"{c.case_id}  " + "  ".join(f"{v} {len(ids)}" for v, ids in out.items())
                  + f"  rule {_label(rule)}", flush=True)  # fmt: skip

    return _with_client(args, work)


def cmd_propose(args) -> int:
    cases = _cases(args)
    if not cases:
        print("No cases selected")
        return 2

    def work(conn, client):
        aliases = load_aliases(conn)
        batch = _batch("propose")
        for c in cases:
            co = extract.company(conn, c.ticker)
            run_id = _baseline_run(conn, c)
            for variant in _variants(args):
                set_id = propose.propose_case(conn, client, c.case_id, co, c.event_date, run_id,
                                              aliases, variant, batch,
                                              args.max_tokens_total)  # fmt: skip
                print(f"{c.case_id} {variant}  set {set_id if set_id else 'none (no events)'}",
                      flush=True)  # fmt: skip

    return _with_client(args, work)


def _ask(row, shock):
    print(f"\n{shock.driver} ({shock.basis}): low {shock.low:.2f}  base {shock.base:.2f}  "
          f"high {shock.high:.2f}  from Q{shock.start_period}, {shock.horizon} quarters, "
          f"decay {shock.decay}\n{shock.rationale}")  # fmt: skip
    while True:
        choice = input("[a]pprove, [e]dit or [r]eject? ").strip().lower()
        if choice == "a":
            return "approve", None
        if choice == "r":
            return "reject", input("Why? ")
        if choice == "e":
            changes = {}
            for field in review.EDITABLE:
                value = input(f"{field} [{getattr(shock, field)}]: ").strip()
                if value:
                    changes[field] = float(value) if field in ("low", "base", "high",
                                                               "decay") else int(value)  # fmt: skip
            return "edit", changes


def cmd_review(args) -> int:
    with get_db_connection() as conn:
        apply_migrations(conn)
        sets = [
            x
            for v in extract.VARIANTS  # the current set of each variant only
            if (x := propose.current_set(conn, args.case, v)) is not None and x["status"] == "ok"
        ]
        if not sets:
            print(f"No proposals for {args.case}")
            return 2
        for s in sets:
            counts = review.review_set(conn, s["set_id"], auto=args.auto,
                                       ask=None if args.auto else _ask,
                                       reviewer=args.reviewer)  # fmt: skip
            print(f"{args.case} {s['variant']}  {counts or 'nothing left to review'}")
    return 0


def cmd_check_headlines(args) -> int:
    rows = read_sample()
    if not rows:
        print("No labelled headlines")
        return 2

    def work(conn, client):
        added, failed = headlines.check_headlines(conn, client, rows, _batch("check_headlines"),
                                                  args.max_tokens_total)  # fmt: skip
        print(f"headlines checked: {added}")
        if failed:
            print(f"batches with no valid answer: {failed} (run again to retry them)")

    return _with_client(args, work)


def cmd_stability(args) -> int:
    def work(conn, client):
        aliases = load_aliases(conn)
        rule = load_headline_rule(
            conn, aliases, version=args.headline_rule or HEADLINE_RULE_VERSION
        )
        print(f"headline rule v{rule.version}", flush=True)  # M6 measured stability on v1 (#899)
        rows = extract.stability(conn, client, load_cases(CASES_PATH), aliases, rule,
                                 _batch("stability"), args.max_tokens_total)  # fmt: skip
        for r in rows:
            print(f"{r.case_id}  {r.event_id}  {' / '.join(r.types)}  "
                  f"{'same' if r.same else 'DIFFERENT'}")  # fmt: skip
        same = sum(r.same for r in rows)
        verdict = "pass" if same >= extract.STABILITY_PASS else "FAIL"
        print(f"stability: same type in all {extract.STABILITY_RUNS} runs for {same} of "
              f"{len(rows)} events ({verdict}; the bar is {extract.STABILITY_PASS} of "
              f"{extract.STABILITY_CASES})")  # fmt: skip

    return _with_client(args, work)


def cmd_report(args) -> int:
    path = REPORTS_DIR / "llm" / "llm_report.md"
    with get_db_connection() as conn:
        apply_migrations(conn)
        report.write_report(conn, path)
    print(f"Report: {path}")
    return 0


RULE_EFFECT_COLUMNS = ("runs", "chosen_old", "chosen_new", "articles_old", "articles_dropped",
                       "events_mostly_dropped", "runs_changed", "events_new")  # fmt: skip


def cmd_rule_effect(args) -> int:
    with get_db_connection() as conn:
        apply_migrations(conn)
        aliases = load_aliases(conn)
        old = load_headline_rule(conn, aliases, version=args.old)
        new = load_headline_rule(conn, aliases, version=args.new)
        out = cluster_check.rule_effect(conn, aliases, old, new)
    print("ticker  " + "  ".join(RULE_EFFECT_COLUMNS))
    total: Counter = Counter()
    for ticker, c in sorted(out.items()):
        total += c
        print(f"{ticker:6}  " + "  ".join(str(c[k]) for k in RULE_EFFECT_COLUMNS))
    print("all     " + "  ".join(str(total[k]) for k in RULE_EFFECT_COLUMNS))
    return 0


def cmd_cluster_sample(args) -> int:
    with get_db_connection() as conn:
        apply_migrations(conn)
        aliases = load_aliases(conn)
        rule = load_headline_rule(conn, aliases, version=args.rule_version)
        rows, counts = cluster_check.population(conn, aliases, rule)
    picked, pool = cluster_check.draw(rows, args.seed, skip=cluster_check.drawn())
    cluster_check.append_draw(picked, pool)
    print(", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    print(f"draw {args.seed}: {len(picked)} rows added to {cluster_check.SAMPLE_PATH.name}")
    return 0


def cmd_cluster_report(args) -> int:
    print(cluster_check.write_report(REPORTS_DIR / "llm" / "cluster_check.md"))
    return 0


def build_parser() -> argparse.ArgumentParser:
    """The whole command line, built without parsing anything (tests read it, #744)."""
    parser = argparse.ArgumentParser(prog="python -m domains.llm")
    sub = parser.add_subparsers(dest="command", required=True)

    def calling(p):
        p.add_argument("--dry-run", action="store_true")
        p.add_argument("--max-tokens-total", type=int, default=calls.DEFAULT_BUDGET)

    def with_cases(p):
        group = p.add_mutually_exclusive_group(required=True)
        group.add_argument("--case", action="append")
        group.add_argument("--all-cases", action="store_true")
        p.add_argument("--variant", choices=("named", "masked", "both"), default="both")
        calling(p)
        return p

    def rule_option(p, default_help):
        p.add_argument(
            "--headline-rule",
            type=int,
            choices=HEADLINE_RULE_VERSIONS,
            default=None,
            help=f"the headline rule version to read (default: {default_help})",
        )
        return p

    rule_option(with_cases(sub.add_parser("classify")),
                "the rule of the case's latest event run, or today's for a new case")  # fmt: skip
    with_cases(sub.add_parser("propose"))
    p = sub.add_parser("review")
    p.add_argument("--case", required=True)
    p.add_argument("--auto", action="store_true")
    p.add_argument("--reviewer", default="owner")
    calling(sub.add_parser("check-headlines"))
    stab = sub.add_parser("stability")
    calling(stab)
    rule_option(stab, f"today's, v{HEADLINE_RULE_VERSION}")
    sub.add_parser("report")
    cs = sub.add_parser("cluster-sample")
    cs.add_argument("--seed", type=int, required=True)
    cs.add_argument(
        "--rule-version",
        type=int,
        default=HEADLINE_RULE_VERSION,
        choices=HEADLINE_RULE_VERSIONS,
        help="draw from the stored runs made under this headline rule version",
    )
    sub.add_parser("cluster-report")
    re_ = sub.add_parser("rule-effect")
    re_.add_argument("--old-version", dest="old", type=int, required=True,
                     choices=HEADLINE_RULE_VERSIONS)  # fmt: skip
    re_.add_argument("--new-version", dest="new", type=int, default=HEADLINE_RULE_VERSION,
                     choices=HEADLINE_RULE_VERSIONS)  # fmt: skip
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    commands = {"classify": cmd_classify, "propose": cmd_propose, "review": cmd_review,
                "check-headlines": cmd_check_headlines, "stability": cmd_stability,
                "report": cmd_report, "cluster-sample": cmd_cluster_sample,
                "cluster-report": cmd_cluster_report,
                "rule-effect": cmd_rule_effect}  # fmt: skip
    return commands[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
