"""The pipeline's nodes (M7): each one calls the M1–M6 library and returns the state it changed.

A node is `node(state, deps) -> dict`. `deps` holds what can't be checkpointed (the connection, the
LLM client, the downloaders, the clock); tests pass fakes. No node adds a query of its own on
financial data: every read goes through a domain function that takes the as-of date. Every node is
safe to run twice (a resume re-runs a node from the top): the domain functions are idempotent, a
baseline or simulation is reused only when it was built from the same inputs, and the review
writes nothing before its answers are in.

Data freshness has one rule: a stored download is used when it was made on or after the as-of
date (for filings, after the as-of day ended in New York), else it is downloaded again, or refused
with `offline`. `refresh` downloads again once per pipeline: what was fetched after the pipeline
started counts as fresh.
"""

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from langgraph.types import interrupt

from domains.analysis import montecarlo, shocks
from domains.analysis.math_engine import load_user_assumptions
from domains.analysis.reading_rules import READING_RULES_VERSION
from domains.analysis.runs import load_assumptions, run_baseline, stored_choices
from domains.analysis.schemas import SINGLE
from domains.fundamentals.concepts import concept_map_sha256
from domains.fundamentals.edgar_client import EdgarClient
from domains.fundamentals.ingest import ingest_company
from domains.fundamentals.universe import get_universe_company
from domains.llm import extract, propose, review
from domains.llm.client import LLMClient
from domains.market.coverage import RUN_SERIES
from domains.market.prices import MARKET_INDEX, MARKET_INDEX_HISTORY_START, load_prices
from domains.market.store import MarketDataError, require_coverage, selected_fetch
from domains.market.yields import RISK_FREE_SERIES, load_yields
from domains.news import cluster, gdelt, store
from domains.news.matching import (
    HEADLINE_RULE_2_FROM,
    HEADLINE_RULE_VERSION,
    HEADLINE_RULE_VERSIONS,
    AliasSet,
    HeadlineRule,
    RuleNotFound,
    load_aliases,
    load_headline_rule,
    run_rule,
)
from domains.orchestration.state import PipelineError, PipelineState, SimSummary, filled
from domains.orchestration.telemetry import batch_id
from shared_kernel.calendar import case_today, known_by
from shared_kernel.database import MissingRow, one_row

NEWS_DAYS = 7  # the case window: the 7 New York days ending on the as-of date (M5)


@dataclass
class Deps:
    """What the nodes need that is not state. Defaults are the real sources."""

    conn: sqlite3.Connection
    llm: Callable[[], LLMClient] | None = None  # built on first use, so a key is read only then
    edgar: Callable[[], EdgarClient] | None = None
    prices_download: Callable | None = None
    yields_download: Callable | None = None
    gdelt_master: Callable[[], dict] | None = None
    gdelt_download: Callable[[str], bytes] | None = None
    now: Callable[[], datetime] = lambda: datetime.now(UTC)
    _client: LLMClient | None = field(default=None, repr=False)

    def client(self) -> LLMClient:
        if self._client is None:
            if self.llm is None:
                raise PipelineError("no LLM client configured")
            self._client = self.llm()
        return self._client

    def today(self) -> date:
        """The date in New York now, not the UTC date (backlog #163)."""
        return case_today(self.now())


def _iso(ts: datetime) -> str:
    return store.iso(ts)


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    return _parse_ts(ts)


def _parse_ts(ts: str) -> datetime:
    """A stored UTC time stamp (a `NOT NULL` column), aware."""
    parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def check_closed(as_of: date, now: datetime) -> None:
    """The as-of day must have ended in New York, so news and prices never cover part of it."""
    if known_by(as_of) > now:
        raise PipelineError(
            f"{as_of} has not ended in New York yet; run it after midnight New York time"
        )


# -- data -----------------------------------------------------------------------------------------


def _latest_ingest(conn: sqlite3.Connection, ticker: str) -> tuple[sqlite3.Row, sqlite3.Row] | None:
    """The company's row and its newest filings download, or None if either is missing."""
    company = conn.execute("SELECT * FROM companies WHERE ticker = ?", (ticker.upper(),)).fetchone()
    if company is None:
        return None
    ingest = conn.execute(
        "SELECT * FROM ingest_runs WHERE cik = ? ORDER BY run_id DESC LIMIT 1", (company["cik"],)
    ).fetchone()
    return None if ingest is None else (company, ingest)


def load_fundamentals(state: PipelineState, deps: Deps) -> dict:
    check_closed(state.as_of, deps.now())  # before any price or filing is read
    conn = deps.conn
    universe = get_universe_company(state.ticker)
    found = _latest_ingest(conn, state.ticker)
    fetched = _parse(found[1]["companyfacts_fetched_at"]) if found else None
    fresh = (
        fetched is not None
        and fetched >= known_by(state.as_of)
        and (not state.refresh or fetched >= state.started_at)
    )
    if found is None or not fresh:  # found is None only when not fresh
        if state.offline:
            raise PipelineError(
                f"{state.ticker}: no EDGAR download from after {state.as_of} is stored, and the "
                "run is offline"
            )
        client = deps.edgar() if deps.edgar else None
        ingest_company(conn, state.ticker, client=client, cik=universe.cik, refresh=True)
        found = _latest_ingest(conn, state.ticker)
        if found is None:
            raise MissingRow(f"no company row or ingest run for {state.ticker.upper()} after "
                             "its ingest")  # fmt: skip
    company, ingest = found
    return {"cik": company["cik"], "company": company["name"], "ingest_run_id": ingest["run_id"]}


MARKET_SERIES = RUN_SERIES  # the series a run reads, listed once (backlog #381)


def load_market(state: PipelineState, deps: Deps) -> dict:
    conn = deps.conn
    ids = {}
    for source, symbol in MARKET_SERIES:
        symbol = symbol or state.ticker.upper()
        fetch: sqlite3.Row | None
        try:
            fetch = require_coverage(conn, source, symbol, state.as_of)
            fetched = _parse_ts(fetch["fetched_at"])
            # require_coverage already refuses a download made before the as-of day ended in
            # New York (backlog #112); only a --refresh run can still find one stale
            stale = state.refresh and fetched < state.started_at
        except MarketDataError:
            fetch, stale = None, True
        if stale or fetch is None:  # fetch is None only when stale
            if state.offline:
                raise PipelineError(
                    f"{symbol}: no {source} download made after {state.as_of} ended is stored, "
                    "and the run is offline"
                )
            kwargs: dict[str, Any]
            if source == "fred":
                kwargs = {"download": deps.yields_download} if deps.yields_download else {}
                load_yields(conn, symbol, refresh=True, now=deps.now, **kwargs)
            else:
                kwargs = {"download": deps.prices_download} if deps.prices_download else {}
                if symbol == MARKET_INDEX:
                    kwargs["start"] = MARKET_INDEX_HISTORY_START
                load_prices(conn, symbol, refresh=True, now=deps.now, **kwargs)
            fetch = require_coverage(conn, source, symbol, state.as_of)
        ids[f"{source}:{symbol}"] = fetch["fetch_id"]
    return {"market_fetch_ids": ids}


# -- baseline -------------------------------------------------------------------------------------


def _same_inputs(conn: sqlite3.Connection, run: sqlite3.Row, ticker: str) -> bool:
    """Was the stored run built from exactly what a new run would read now?"""
    latest = conn.execute(
        "SELECT run_id FROM ingest_runs WHERE cik = ? ORDER BY run_id DESC LIMIT 1",
        (run["cik"],),
    ).fetchone()
    fetches = (
        ("price_fetch_sha256", "yahoo", ticker),
        ("index_fetch_sha256", "yahoo", MARKET_INDEX),
        ("yield_fetch_sha256", "fred", RISK_FREE_SERIES),
    )
    if latest is None or run["ingest_run_id"] != latest["run_id"]:
        return False
    if run["concept_map_sha256"] != concept_map_sha256():
        return False
    if run["reading_rules_version"] != READING_RULES_VERSION:  # read under older rules (#626)
        return False
    for column, source, symbol in fetches:
        fetch = selected_fetch(conn, source, symbol)
        if fetch is None or run[column] != fetch["content_sha256"]:
            return False
    try:
        stored = stored_choices(load_assumptions(conn, run["run_id"]))
    except Exception:  # a choice that can no longer be read back: build a new run
        return False
    today = load_user_assumptions()
    return {k: c.value for k, c in stored.items()} == {k: c.value for k, c in today.items()}


def build_baseline(state: PipelineState, deps: Deps) -> dict:
    conn = deps.conn
    ticker = state.ticker.upper()
    runs = conn.execute(
        "SELECT * FROM runs WHERE ticker = ? AND as_of = ? AND seed IS NULL "
        "AND parent_run_id IS NULL "
        "ORDER BY created_at DESC, run_id DESC",
        (ticker, state.as_of.isoformat()),
    ).fetchall()
    reused = next((r for r in runs if _same_inputs(conn, r, ticker)), None)
    run_id = reused["run_id"] if reused else run_baseline(conn, ticker, state.as_of)
    value = conn.execute(
        "SELECT value FROM run_outputs WHERE run_id = ? AND name = 'value_per_share'", (run_id,)
    ).fetchone()
    with conn:
        conn.execute(
            "UPDATE pipeline_runs SET run_id = ? WHERE pipeline_id = ?",
            (run_id, state.pipeline_id),
        )
    return {
        "run_id": run_id,
        "baseline_value_per_share": value["value"] if value else None,
        "baseline_reused": reused is not None,
    }


# -- news -----------------------------------------------------------------------------------------


def _window_read(conn: sqlite3.Connection, start: datetime, end: datetime, aliases) -> bool:
    """Every 15-minute slot of the window has a file read (or known missing) under these aliases."""
    rows = conn.execute(
        "SELECT file_ts, status, aliases_sha256 FROM news_files WHERE file_ts >= ? AND file_ts < ?",
        (_iso(start), _iso(end)),
    ).fetchall()
    done = {
        r["file_ts"]
        for r in rows
        if r["status"] in ("ok", "missing") and r["aliases_sha256"] == aliases.sha256
    }
    done |= _older_names(conn, start, end, aliases)
    slots, slot = 0, start
    while slot < end:
        slots += 1
        slot += timedelta(minutes=15)
    return len(done) >= slots


def _older_names(conn: sqlite3.Connection, start: datetime, end: datetime, aliases) -> set[str]:
    """Slots whose file was read under an older alias set and is gone from GDELT (backlog #877).

    They count as read with the rows they hold: an article about a company only the current
    alias set names is not seen in them."""
    rows = conn.execute(
        "SELECT f.file_ts FROM news_files f JOIN news_files_gone g "
        "ON g.file_url = f.file_url AND g.aliases_sha256 = ? "
        "WHERE f.file_ts >= ? AND f.file_ts < ? AND f.status = 'ok' AND f.aliases_sha256 != ?",
        (aliases.sha256, _iso(start), _iso(end), aliases.sha256),
    ).fetchall()
    return {r["file_ts"] for r in rows}


def _file_counts(conn: sqlite3.Connection, start: datetime, end: datetime) -> dict[str, int]:
    rows = conn.execute(
        "SELECT status, COUNT(*) AS n, COALESCE(SUM(rows_kept), 0) AS kept FROM news_files "
        "WHERE file_ts >= ? AND file_ts < ? GROUP BY status",
        (_iso(start), _iso(end)),
    ).fetchall()
    return {r["status"]: r["n"] for r in rows}


def fetch_news(state: PipelineState, deps: Deps) -> dict:
    conn = deps.conn
    check_closed(state.as_of, deps.now())
    aliases = load_aliases(conn)
    start, end = gdelt.window_bounds(state.as_of, NEWS_DAYS)
    if not _window_read(conn, start, end, aliases):
        if state.offline:
            raise PipelineError(
                f"the news window {_iso(start)} to {_iso(end)} is not fully read, and the run is "
                "offline"
            )
        master_list = deps.gdelt_master or (
            lambda: gdelt.parse_master_list(gdelt.http_download(gdelt.MASTER_LIST_URL).decode())
        )
        kwargs: dict[str, Any] = {"download": deps.gdelt_download} if deps.gdelt_download else {}
        store.ingest_window(conn, master_list(), start, end, aliases, now=deps.now, **kwargs)
    kept = conn.execute(
        "SELECT COUNT(DISTINCT s.article_id) FROM article_sightings s "
        "JOIN article_companies c ON c.article_id = s.article_id AND c.file_url = s.file_url "
        "WHERE c.cik = ? AND s.seen_at >= ? AND s.seen_at < ?",
        (state.cik, _iso(start), _iso(end)),
    ).fetchone()[0]
    return {
        "news_files": _file_counts(conn, start, end),
        "news_older_names": len(_older_names(conn, start, end, aliases)),
        "articles_kept": kept,
    }


def check_rule_version(version: int | None) -> int:
    """The headline rule version a new pipeline reads: today's by default (backlog #892)."""
    version = HEADLINE_RULE_VERSION if version is None else version
    if version not in HEADLINE_RULE_VERSIONS:
        known = ", ".join(str(v) for v in HEADLINE_RULE_VERSIONS)
        raise PipelineError(f"unknown headline rule version {version} (known: {known})")
    return version


def pipeline_rule(
    conn: sqlite3.Connection, state: PipelineState, aliases: AliasSet
) -> HeadlineRule | None:
    """The headline rule this pipeline reads, the same from start to end (backlog #892).

    Its event run, once it has one, is the record: the rule whose hash the run stored (None for
    a run clustered with no rule, as `cluster.rebuild` reads it). Before that, the version fixed
    at start; a pipeline started before that was recorded read the default of its start time."""
    if state.event_run_id is not None:
        try:
            return run_rule(conn, state.event_run_id, aliases)
        except RuleNotFound as e:
            raise PipelineError(str(e)) from e
    version = state.headline_rule
    if version is None:
        version = 1 if state.started_at < HEADLINE_RULE_2_FROM else 2
    return load_headline_rule(conn, aliases, version=version)


def cluster_events(state: PipelineState, deps: Deps) -> dict:
    conn = deps.conn
    aliases = load_aliases(conn)
    rule = pipeline_rule(conn, state, aliases)
    run = cluster.run_events(conn, filled(state.cik, "cik"), state.as_of, aliases, rule=rule)
    events = cluster.stored_events(conn, run)
    in_window = extract.choose_events(events, extract.window_start(state.as_of))
    # a run with no rule keeps the state's version; the event run itself is the record
    return {"event_run_id": run, "events_total": len(events), "events_chosen": len(in_window),
            "headline_rule": rule.version if rule is not None else state.headline_rule}  # fmt: skip


# -- LLM steps ------------------------------------------------------------------------------------


def extract_events(state: PipelineState, deps: Deps) -> dict:
    conn = deps.conn
    aliases = load_aliases(conn)
    rule = pipeline_rule(conn, state, aliases)
    event_run_id = filled(state.event_run_id, "event_run_id")
    chosen = extract.choose_events(
        cluster.stored_events(conn, event_run_id), extract.window_start(state.as_of)
    )
    out: dict[str, dict[str, int]] = {}
    if not chosen:  # nothing to classify: no call, so no key is needed
        for variant in state.variants:
            conn.execute(
                "INSERT OR REPLACE INTO case_llm_status (case_id, event_run_id, variant, "
                "events_total, events_chosen) VALUES (?, ?, ?, ?, 0)",
                (state.case_id, state.event_run_id, variant, state.events_total or 0),
            )
            out[variant] = {"events": 0, "ok": 0, "failed": 0, "not_about_company": 0}
        conn.commit()
        return {"classified": out}
    ids = extract.classify_case(conn, deps.client(), state.case_id, state.ticker, state.as_of,
                                aliases, rule, tuple(state.variants),
                                batch_id(state.pipeline_id, "extract_events"),
                                state.budget)  # fmt: skip
    latest = {v: propose.latest_event_run(conn, state.case_id, v) for v in state.variants}
    if set(latest.values()) != {event_run_id}:
        raise PipelineError(
            f"the news changed between steps: events {event_run_id[:12]} were clustered, "
            f"but {sorted(v[:12] for v in latest.values() if v)} were classified"
        )
    for classified, rows in ids.items():
        marks = ",".join("?" * len(rows))
        found = conn.execute(
            f"SELECT status, event_type FROM event_classifications "
            f"WHERE classification_id IN ({marks})",
            rows,
        ).fetchall()
        out[classified] = {
            "events": len(rows),
            "ok": sum(r["status"] == "ok" for r in found),
            "failed": sum(r["status"] == "failed" for r in found),
            "not_about_company": sum(r["event_type"] == extract.NOT_ABOUT for r in found),
        }
    return {"classified": out}


def _in_words(row: sqlite3.Row) -> str:
    return (
        f"{row['driver']} {row['direction']} {row['size']} {row['duration']} "
        f"from Q{row['start_quarter']}"
    )


def propose_shocks(state: PipelineState, deps: Deps) -> dict:
    conn = deps.conn
    aliases = load_aliases(conn)
    co = extract.company(conn, state.ticker)
    sets: dict[str, int | None] = {}
    words: dict[str, list[str]] = {}
    for variant in state.variants:
        rows = propose.case_events(conn, state.case_id, variant,
                                   *propose.current_keys()[2:], state.event_run_id)  # fmt: skip
        if not rows:
            sets[variant], words[variant] = None, []
            continue
        run_id = filled(state.run_id, "run_id")  # only when there is something to size
        set_id = propose.propose_case(conn, deps.client(), state.case_id, co, state.as_of,
                                      run_id, aliases, variant,
                                      batch_id(state.pipeline_id, "propose_shocks"),
                                      state.budget, event_run_id=state.event_run_id)  # fmt: skip
        sets[variant] = set_id
        words[variant] = [
            _in_words(r)
            for r in conn.execute(
                "SELECT * FROM shock_proposals WHERE set_id = ? ORDER BY proposal_id", (set_id,)
            )
        ]
    return {"proposal_set": sets, "proposals": words}


# -- review ---------------------------------------------------------------------------------------


def open_proposals(conn: sqlite3.Connection, state: PipelineState) -> dict[str, list[dict]]:
    """Per variant, the proposals with no review status yet, as plain data for the reviewer."""
    out: dict[str, list[dict]] = {}
    for variant in state.variants:
        set_id = state.proposal_set.get(variant)
        if set_id is None:
            continue
        rows = conn.execute(
            "SELECT p.* FROM shock_proposals p JOIN proposal_sets s USING (set_id) "
            "WHERE p.set_id = ? AND p.status = 'proposed' AND s.status = 'ok' "
            "ORDER BY p.proposal_id",
            (set_id,),
        ).fetchall()
        if rows:
            out[variant] = [
                {"proposal_id": r["proposal_id"], "driver": r["driver"], "low": r["low"],
                 "base": r["base"], "high": r["high"], "start_period": r["start_quarter"],
                 "horizon": r["horizon"], "decay": r["decay"],
                 "rationale": review.rationale(r)}
                for r in rows
            ]  # fmt: skip
    return out


def review_shocks(state: PipelineState, deps: Deps) -> dict:
    conn = deps.conn
    pending = open_proposals(conn, state)
    if pending and state.review != "auto":
        # one interrupt for every variant, so a resume replays the same interrupts in order;
        # nothing is written before the answers are in and checked together
        problem = None
        while True:
            given = interrupt({"proposals": pending, "problem": problem})
            try:
                answers = json.loads(given) if isinstance(given, str) else given
            except ValueError:
                answers = None
            problem = review.check_answers(
                conn, [p["proposal_id"] for ps in pending.values() for p in ps], answers
            )
            if problem is None:
                break
    counts: dict[str, dict[str, int]] = {}
    for variant in state.variants:
        set_id = state.proposal_set.get(variant)
        status = (
            conn.execute("SELECT status FROM proposal_sets WHERE set_id = ?", (set_id,)).fetchone()
            if set_id is not None
            else None
        )
        if set_id is None or status is None or status["status"] != "ok":
            counts[variant] = {}
            continue
        if state.review == "auto":
            done = review.review_set(conn, set_id, auto=True, now=deps.now)
        else:
            by_id = {str(k): v for k, v in (answers or {}).items()} if pending else {}
            done = review.review_set(conn, set_id, ask=review.answer_from(by_id),
                                     reviewer="owner", now=deps.now)  # fmt: skip
        stored = conn.execute(
            "SELECT status, COUNT(*) AS n FROM shock_proposals WHERE set_id = ? GROUP BY status",
            (set_id,),
        ).fetchall()
        counts[variant] = {r["status"]: r["n"] for r in stored} | {
            f"new_{k}": v for k, v in done.items()
        }
    return {"reviewed": counts}


# -- simulation -----------------------------------------------------------------------------------


def simulate(state: PipelineState, deps: Deps) -> dict:
    conn = deps.conn
    out: dict[str, SimSummary | None] = {}
    for variant in state.variants:
        set_id = state.proposal_set.get(variant)
        shock_list = review.approved_shocks(conn, set_id) if set_id is not None else []
        if not shock_list:
            out[variant] = None
            continue
        run_id = filled(state.run_id, "run_id")
        sized_on = conn.execute("SELECT run_id FROM proposal_sets WHERE set_id = ?", (set_id,))
        sized_on = one_row(sized_on, f"proposal set {set_id}")["run_id"]
        if sized_on != run_id:
            raise PipelineError(
                f"proposal set {set_id} was sized on {sized_on}, not on this pipeline's "
                f"baseline {run_id}"
            )
        digest = shocks.shocks_sha256(shock_list)
        stored = conn.execute(
            "SELECT sim_id FROM simulations WHERE run_id = ? AND seed = ? AND n_samples = ? "
            "AND shocks_sha256 = ? ORDER BY sim_id LIMIT 1",
            (run_id, state.seed, state.n_samples, digest),
        ).fetchone()
        sim_id = (
            stored["sim_id"]
            if stored
            else montecarlo.save_simulation(
                conn, run_id, shock_list, state.n_samples, state.seed
            )  # fmt: skip
        )
        vps = conn.execute(
            "SELECT p10, p50, p90 FROM simulation_outputs WHERE sim_id = ? AND "
            "name = 'value_per_share' AND period = ?",
            (sim_id, SINGLE),
        ).fetchone()
        out[variant] = SimSummary(sim_id=sim_id, p10=vps["p10"], p50=vps["p50"], p90=vps["p90"])
    return {"sim": out}
