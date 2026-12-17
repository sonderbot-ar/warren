"""The M8 backtest batch: every case, five variants, on the run the AI's shocks were sized on.

For each case the batch takes the current proposal sets (`propose.current_set`, named and
masked), checks they sit on one stored run, and scores that run's baseline, the naive forecast,
the guidance shocks where they exist (M4) and both sets of the AI's shocks (M6). The batch's
notes record what is needed to score it again: the guidance file's hash, the actuals' as-of date
and the set ids per case. `reproduce_batch` re-scores a stored batch from stored data only and
checks every row to the cent. Design: docs/designs/m8-backtest.md.

One news reading per batch (backlog #890): every scored case's AI shocks come from event runs
made under one headline rule, one alias set and one set of clustering parameters, recorded in
the notes; a mix is refused, or the cases on other rules are stored as failures when a rule
version is chosen. Design: docs/designs/backlog-890-one-rule-per-batch.md.
"""

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from domains.analysis.montecarlo import DEFAULT_SAMPLES, reproduce_simulation
from domains.analysis.runs import code_version
from domains.cases.library import Case
from domains.evaluation.guidance import Guide
from domains.evaluation.harness import (
    COLUMNS,
    SHOCKED,
    EvaluationError,
    case_seed,
    evaluate_case,
    insert_rows,
    new_batch,
    record_failure,
    scoring_errors,
)
from domains.llm import propose, review
from domains.news.matching import AliasError, headline_rules, load_aliases
from shared_kernel.calendar import case_today, last_ended_day
from shared_kernel.database import one_row

LLM_VARIANTS = {"named": "llm_named", "masked": "llm_masked"}
MONEY = 0.005  # forecasts and bands, in currency units: to the cent
RATIO = 1e-9  # errors, which are ratios
MONEY_COLUMNS = ("forecast", "actual", "actual_revenue", "comparative", "prior_year_known",
                 "p10", "p50", "p90")  # fmt: skip


def _nothing_to_propose(conn: sqlite3.Connection, case_id: str, variant: str) -> bool:
    """The case was classified in this variant, but no event about the company is left, so the
    pipeline made no proposal call (`nodes.propose_shocks`): the AI's answer is "no shock"."""
    if propose.latest_event_run(conn, case_id, variant) is None:
        return False  # never classified: a missing set is a gap, not an answer
    keys = propose.current_keys()
    return not propose.case_events(conn, case_id, variant, keys[2], keys[3])


def _pipeline_run(conn: sqlite3.Connection, case: Case) -> str | None:
    row = conn.execute(
        "SELECT run_id FROM pipeline_runs WHERE ticker = ? AND as_of = ? AND status = 'done' "
        "AND run_id IS NOT NULL ORDER BY started_at DESC, pipeline_id DESC LIMIT 1",
        (case.ticker, case.event_date.isoformat()),
    ).fetchone()
    return row["run_id"] if row else None


def current_sets(conn: sqlite3.Connection, case: Case) -> tuple[str, dict[str, int]]:
    """The run and the current set id per variant for a case; refused when a set is missing or
    the two sit on different runs.

    A variant with nothing to propose from (no events in the week, or none about the company;
    common on grid dates, M10) has no set and no shocks: it is left out of the dict, so it
    writes no rows and the all-cases view gives it the baseline (the M4/M8 rule). Its run is
    the other variant's set's run, or the run of the case's finished pipeline."""
    sets = {v: propose.current_set(conn, case.case_id, v) for v in LLM_VARIANTS}
    quiet = {v for v, s in sets.items() if s is None and _nothing_to_propose(conn, case.case_id, v)}
    missing = [v for v, s in sets.items() if s is None and v not in quiet]
    if missing:
        raise EvaluationError(f"{case.case_id}: no current {' or '.join(missing)} proposal set")
    runs = {s["run_id"] for s in sets.values() if s is not None}
    if not runs:
        run = _pipeline_run(conn, case)
        if run is None:
            raise EvaluationError(f"{case.case_id}: no proposal set and no finished pipeline run")
        runs = {run}
    if len(runs) != 1:
        raise EvaluationError(
            f"{case.case_id}: the named and masked sets sit on runs {sorted(runs)}"
        )
    return runs.pop(), {v: s["set_id"] for v, s in sets.items() if s is not None}


def news_read(conn: sqlite3.Connection, case_id: str, set_ids: dict[str, int]) -> dict[str, dict]:
    """The news reading of each classified variant of a case: the parameters (headline rule hash,
    alias set hash, clustering parameters) of the event run it read. A set's own event run, or,
    for a quiet variant with no set, the case's latest event run (whose events were found empty).
    A variant never classified reads no news and is left out."""
    out = {}
    for variant in LLM_VARIANTS:
        if variant in set_ids:
            row = conn.execute(
                "SELECT event_run_id FROM proposal_sets WHERE set_id = ?", (set_ids[variant],)
            ).fetchone()
            run = row["event_run_id"] if row else None
        else:
            run = propose.latest_event_run(conn, case_id, variant)
            if run is None:
                continue
        params = conn.execute(
            "SELECT params_json FROM event_runs WHERE event_run_id = ?", (run,)
        ).fetchone()
        if params is None:
            raise EvaluationError(f"{case_id}: {variant} read event run {run}, which is missing")
        out[variant] = json.loads(params["params_json"])
    return out


def rule_versions(conn: sqlite3.Connection) -> dict[str, int]:
    """Today's headline rule versions by hash; {} when the aliases can't be loaded here (names
    then fall back to a short hash: the record and the refusal never depend on this)."""
    try:
        return {sha: r.version for sha, r in headline_rules(conn, load_aliases(conn)).items()}
    except AliasError:
        return {}


def rule_name(sha: str | None, versions: dict[str, int]) -> str:
    if sha is None:
        return "no headline rule"
    if sha in versions:
        return f"headline rule version {versions[sha]}"
    return f"headline rule {sha[:12]}"


def _reading_key(params: dict) -> str:
    return json.dumps(params, sort_keys=True)


def _differs_in(readings: list[dict]) -> str:
    every = sorted({k for p in readings for k in p})
    keys = [k for k in every if len({_reading_key({k: q.get(k)}) for q in readings}) > 1]
    if "headlines_sha256" in keys:
        return "the headline rule"
    if "aliases_sha256" in keys:
        return "the alias set"
    return "the clustering parameters " + ", ".join(keys)


def _mix_message(by_case: dict[str, dict[str, dict]], versions: dict[str, int]) -> str:
    groups: dict[str, list[str]] = {}
    for case_id in sorted(by_case):
        for params in by_case[case_id].values():
            ids = groups.setdefault(_reading_key(params), [])
            if case_id not in ids:
                ids.append(case_id)
    readings = [json.loads(k) for k in groups]
    parts = []
    for key, ids in groups.items():
        name = rule_name(json.loads(key).get("headlines_sha256"), versions)
        shown = ", ".join(ids[:5]) + (", …" if len(ids) > 5 else "")
        parts.append(f"{name}: {len(ids)} case{'s' if len(ids) != 1 else ''} ({shown})")
    return (
        f"the cases read news in {len(groups)} ways, differing in {_differs_in(readings)}: "
        + "; ".join(parts)
        + ". Classify the other cases again on one reading, or choose a headline rule version "
        "to score only its cases"
    )


def _one_reading(
    conn: sqlite3.Connection,
    plans: dict[str, tuple[str, dict[str, int]]],
    failures: dict[str, str],
    version: int | None,
) -> tuple[dict | None, dict[str, dict[str, dict]]]:
    """The batch's one news reading and each kept case's (`news_read`). Cases on another rule join
    `failures` when a version is chosen; a mix is refused otherwise. Raises `EvaluationError`
    before anything is stored."""
    versions = rule_versions(conn) if plans else {}
    by_case = {}
    for case_id, (_, set_ids) in plans.items():
        try:
            by_case[case_id] = news_read(conn, case_id, set_ids)
        except EvaluationError as e:
            failures[case_id] = str(e)
    if version is not None:
        wanted = {sha for sha, v in versions.items() if v == version}
        if not wanted:
            raise EvaluationError(f"headline rule version {version} is not known here")
        for case_id, reading in list(by_case.items()):
            other = {p.get("headlines_sha256") for p in reading.values()} - wanted
            if other:
                names = ", ".join(sorted(rule_name(s, versions) for s in other))
                failures[case_id] = (
                    f"read news under {names}, the batch scores headline rule version {version}"
                )
                del by_case[case_id]
    for case_id in failures:
        plans.pop(case_id, None)
        by_case.pop(case_id, None)
    keys = {_reading_key(p) for reading in by_case.values() for p in reading.values()}
    if len(keys) > 1:
        raise EvaluationError(_mix_message(by_case, versions))
    return (json.loads(keys.pop()) if keys else None), by_case


def _shock_sets(conn: sqlite3.Connection, set_ids: dict[str, int]) -> dict:
    return {LLM_VARIANTS[v]: review.approved_shocks(conn, i) for v, i in set_ids.items()}


def run_backtest(
    conn: sqlite3.Connection,
    cases: list[Case],
    cases_sha256: str,
    guides: list[Guide] | None = None,
    guidance_sha256: str | None = None,
    actuals_as_of: date | None = None,
    today: date | None = None,
    n_samples: int = DEFAULT_SAMPLES,
    headline_rule_version: int | None = None,
) -> str:
    """Score every case in all five variants; the batch id. Failures are stored with a reason.

    The scored cases must share one news reading (`news_read`); a mix raises `EvaluationError`
    and stores nothing. With `headline_rule_version`, the cases on another rule are stored as
    failures instead."""
    now = datetime.now(UTC)
    actuals_as_of = actuals_as_of or today or last_ended_day(now)
    today = today or case_today(now)
    plans, failures = {}, {}
    for case in cases:
        try:
            plans[case.case_id] = current_sets(conn, case)
        except EvaluationError as e:
            failures[case.case_id] = str(e)
    reading, by_case = _one_reading(conn, plans, failures, headline_rule_version)
    notes = {
        "kind": "backtest",
        "guidance_sha256": guidance_sha256,
        "actuals_as_of": actuals_as_of.isoformat(),
        "n_samples": n_samples,
        "sets": {c: s for c, (_, s) in plans.items()},
        "headline_rules": {
            c: {v: p.get("headlines_sha256") for v, p in by_case[c].items()} for c in plans
        },
        "news_params": reading,
    }
    batch_id = new_batch(conn, cases, cases_sha256, json.dumps(notes, sort_keys=True), today)
    for case in cases:
        if case.case_id in failures:
            record_failure(conn, batch_id, case.case_id, failures[case.case_id])
            continue
        run_id, set_ids = plans[case.case_id]
        try:
            _, rows = evaluate_case(
                conn, case, actuals_as_of=actuals_as_of, today=today,
                guides=[g for g in guides or [] if g.case_id == case.case_id],
                n_samples=n_samples, run_id=run_id, shock_sets=_shock_sets(conn, set_ids),
            )  # fmt: skip
        except scoring_errors() as e:
            record_failure(conn, batch_id, case.case_id, str(e))
            continue
        insert_rows(conn, batch_id, rows)
    return batch_id


def batch_notes(conn: sqlite3.Connection, batch_id: str) -> dict:
    row = conn.execute("SELECT notes FROM eval_batches WHERE batch_id = ?", (batch_id,)).fetchone()
    if row is None:
        raise EvaluationError(f"no batch {batch_id}")
    try:
        notes = json.loads(row["notes"] or "")
    except json.JSONDecodeError:
        notes = None
    if not isinstance(notes, dict) or notes.get("kind") != "backtest":
        raise EvaluationError(f"{batch_id} is not a backtest batch")
    return notes


@dataclass
class BatchReproduction:
    batch_id: str
    code_then: str
    code_now: str
    rows_checked: int = 0
    simulations_checked: int = 0
    mismatches: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.mismatches


def _differs(a, b, tolerance: float) -> bool:
    if a is None or b is None:
        return a is not b
    if isinstance(a, str) or isinstance(b, str):
        return a != b
    return abs(a - b) > tolerance


def reproduce_batch(
    conn: sqlite3.Connection,
    batch_id: str,
    cases: list[Case],
    guides: list[Guide] | None = None,
    guidance_sha256: str | None = None,
) -> BatchReproduction:
    """Score a stored backtest batch again from stored data and compare every row.

    The runs and simulations are the stored ones; each simulation is also re-run from its
    shocks and seed. The sets must still be each case's current sets, and the guidance file
    must have the hash the batch recorded."""
    notes = batch_notes(conn, batch_id)
    then = conn.execute("SELECT code_version FROM eval_batches WHERE batch_id = ?", (batch_id,))
    out = BatchReproduction(
        batch_id, one_row(then, f"batch {batch_id}")["code_version"], code_version()
    )
    if notes["guidance_sha256"] != guidance_sha256:
        out.mismatches.append(
            f"guidance file hash {guidance_sha256}, batch ran {notes['guidance_sha256']}"
        )
        return out
    stored: dict[tuple, dict] = {}
    for r in conn.execute("SELECT * FROM eval_results WHERE batch_id = ?", (batch_id,)):
        stored[(r["case_id"], r["variant"], r["item"], r["period"])] = dict(r)
    by_case = {c.case_id: c for c in cases}
    actuals_as_of = date.fromisoformat(notes["actuals_as_of"])
    sims: set[str] = set()
    for case_id, set_ids in sorted(notes["sets"].items()):
        case = by_case.get(case_id)
        if case is None:
            out.mismatches.append(f"{case_id}: not in today's case file")
            continue
        if not any(k[0] == case_id for k in stored):
            continue  # the case failed in the batch and has no rows to compare
        try:
            run_now, sets_now = current_sets(conn, case)
        except EvaluationError as e:
            out.mismatches.append(str(e))
            continue
        if sets_now != set_ids:
            out.mismatches.append(f"{case_id}: current sets {sets_now}, batch scored {set_ids}")
            continue
        if "headline_rules" in notes:  # recorded since backlog #890
            then_rules = notes["headline_rules"].get(case_id)
            try:
                read = news_read(conn, case_id, set_ids)
            except EvaluationError as e:
                out.mismatches.append(str(e))
                continue
            now_rules = {v: p.get("headlines_sha256") for v, p in read.items()}
            if now_rules != then_rules:
                out.mismatches.append(
                    f"{case_id}: headline rules now {now_rules}, batch read {then_rules}"
                )
                continue
            if any(p != notes["news_params"] for p in read.values()):
                out.mismatches.append(f"{case_id}: news reading differs from the batch's")
                continue
        try:
            _, rows = evaluate_case(
                conn, case, actuals_as_of=actuals_as_of,
                guides=[g for g in guides or [] if g.case_id == case_id],
                n_samples=notes["n_samples"], run_id=run_now,
                shock_sets=_shock_sets(conn, set_ids), stored_only=True,
            )  # fmt: skip
        except scoring_errors() as e:
            out.mismatches.append(f"{case_id}: {e}")
            continue
        now = {(r["case_id"], r["variant"], r["item"], r["period"]): r for r in rows}
        mine = {k for k in stored if k[0] == case_id}
        if set(now) != mine:
            out.mismatches.append(f"{case_id}: rows {sorted(set(now) ^ mine)} differ")
        for key in sorted(set(now) & mine):
            a, b = stored[key], now[key]
            for col in COLUMNS:
                tol = MONEY if col in MONEY_COLUMNS else RATIO
                if _differs(a[col], b.get(col), tol):
                    out.mismatches.append(
                        f"{' '.join(key)} {col}: stored {a[col]}, now {b.get(col)}"
                    )
            filed = a.get("actual_filed_at")  # stored since migration 0018 (M10)
            if filed is not None and filed != (now_filed := b.get("actual_filed_at")):
                out.mismatches.append(f"{' '.join(key)} actual_filed_at: {filed}, now {now_filed}")
            out.rows_checked += 1
        seed = case_seed(case_id)
        for (sim_id,) in conn.execute(
            "SELECT sim_id FROM simulations WHERE run_id = ? AND seed = ? AND n_samples = ?",
            (run_now, seed, notes["n_samples"]),
        ).fetchall():
            sims.add(sim_id)
    for sim_id in sorted(sims):
        check = reproduce_simulation(conn, sim_id)
        out.mismatches.extend(f"{sim_id}: {m}" for m in check.mismatches)
        out.simulations_checked += 1
    return out


__all__ = ["LLM_VARIANTS", "SHOCKED", "current_sets", "news_read", "reproduce_batch",
           "rule_name", "rule_versions", "run_backtest"]  # fmt: skip
