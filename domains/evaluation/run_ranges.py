"""The error range and its track record on any stored run (backlog #144, front-end R3).

M9 (`ranges.py`) gives a forecast quarter a p10–p90 range from the baseline's own past misses,
but only for its stored origins and backtest cases. This gives one to any run, as of the run's
own date D, by M9's method unchanged: the misses whose actual was filed by D, both pools, the
same seeding rule. Beside it, how M9's ranges have done so far: the share of past quarters that
fell inside their range, over all companies and over this company, counting only origins dated
before D whose actual was filed by D. Nothing is written; gaps are coded, never raised.
With a simulation (backlog #167), the misses are applied to its shocked samples instead of the
baseline repeated, as M9 does for its cases ("combined" range).
With `scaled=True` (backlog #785 item 5), a third band per quarter, the pooled misses rescaled to
the run's company (#125), falling back to the pooled band while the company has no scale, with
its track record beside M9's.
Designs: docs/designs/backlog-144-run-ranges.md, docs/designs/backlog-167-shocked-range.md,
docs/designs/backlog-785-scaled-on-runs.md, docs/designs/backlog-785-streak.md (the streak note).
"""

import json
import math
import sqlite3
import threading
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from typing import Any

import numpy as np

from domains.analysis import dcf
from domains.analysis import financial_math as fm
from domains.analysis.dcf import GORDON, YEARS
from domains.analysis.math_engine import USER_CHOICES, EngineError, UserChoice
from domains.analysis.montecarlo import (
    DEFAULT_SAMPLES,
    _currency,
    load_simulation_shocks,
    sample_lines,
)
from domains.analysis.reported import Coded
from domains.analysis.runs import Assumption, load_assumptions, load_outputs
from domains.analysis.text import Lesson
from domains.evaluation import ranges as R
from domains.evaluation import ranges_report as RR
from domains.evaluation import scaled_ranges as S
from domains.evaluation import streak as ST
from domains.evaluation.harness import EvaluationError
from domains.evaluation.ranges_report import cover

BASIS = "baseline"
SHOCKED = "shocked"
METHOD = "resampled_misses"
ITEMS = ("revenue", "ebit")
MAX_HORIZON = max(R.HORIZONS)
MIN_QUARTERS = 12  # distinct target quarters in a coverage cell, else `few_scored` (M9's own min)
SCOPES = ("all", "company")
TARGET = RR.TARGET
ACCEPTABLE = RR.COMPANY_BAND


@dataclass(frozen=True)
class Band:
    pool: str  # pooled (all companies' misses) or own (this company's)
    n_errors: int
    n_quarters: int
    revenue: dict | None  # {p10, p50, p90}, in the run's currency; None when no band
    ebit: dict | None
    revenue_vs_forecast: dict | None  # the band is forecast × (1 + x)
    ebit_vs_forecast: dict | None  # (band − EBIT forecast) / revenue forecast: margin points
    # known misses that are a change of basis, each counted once when its revenue or its EBIT is
    # flagged (coverage cells count per item instead); None when unchecked
    basis_changes: int | None
    method: str = METHOD
    missing: Coded | None = None
    notes: list[Coded] = field(default_factory=list)
    # the same, read from the centre (the samples' median; backlog #167): for a baseline range
    # equal to the two above; for a shocked range, measured from the shocked p50
    revenue_vs_center: dict | None = None  # the band is centre × (1 + x)
    ebit_vs_center: dict | None = None  # (band − EBIT centre) / revenue centre
    # the scaled pool only (backlog #785): `scaled`, or `pooled` when it falls back to the pooled
    # band; None on M9's pools and when no band exists. `scale` per item when `scaled`.
    kind: str | None = None
    scale: dict | None = None


@dataclass(frozen=True)
class Quarter:
    period: str  # the run's label, e.g. FY2026Q3
    horizon: int  # 1 for the run's first forecast quarter
    revenue_forecast: float  # the baseline's
    ebit_forecast: float
    bands: list[Band]
    revenue_center: float  # median of the samples the misses are applied to: the forecast
    ebit_center: float  # for a baseline range, the simulation's p50 for a shocked one


@dataclass(frozen=True)
class Cell:
    """How M9's range has done so far, for one pool, scope and item."""

    pool: str
    scope: str  # all (every company) or company (this run's company)
    item: str
    inside: int
    below: int
    above: int
    n: int  # rows: origin × horizon; one target quarter is scored by several origins
    n_quarters: int  # distinct company and fiscal quarter
    n_clusters: int  # distinct calendar quarters, the bootstrap's clusters
    share: float | None
    interval: list[float] | None  # 90% cluster bootstrap by calendar quarter (M9's)
    target: float
    acceptable: list[float]
    verdict: str | None  # held, too_narrow, too_wide; None with a gap
    target_in_interval: bool | None
    differs_from_all: bool | None  # company cells only
    width: float | None  # median (p90 − p10) / p50; EBIT over the revenue p50
    basis_changes: int | None  # company cells; None when unchecked
    basis_changes_outside: int | None
    origins_from: date
    missing: Coded | None = None
    notes: list[Coded] = field(default_factory=list)
    n_fallback: int | None = None  # scaled cells: rows that are the pooled range (backlog #785)
    # the same counts for each quarter ahead, 1–4, without an interval or verdict (backlog #168):
    # {horizon, inside, below, above, n, n_quarters, share}
    by_horizon: list[dict] | None = None
    # a judged cell whose rows all fell inside or all outside: the exact 90% interval on its
    # calendar quarters (`ranges_report.all_or_none_bound`), since the bootstrap gives [1, 1]
    bound: list[float] | None = None


@dataclass(frozen=True)
class RunRanges:
    run_id: str
    ticker: str
    as_of: date
    currency: str
    basis: str  # baseline or shocked
    sim_id: str | None  # the simulation whose samples a shocked range is built on
    n_samples: int
    errors_sha256: str
    errors_filed_to: date | None
    quarters: list[Quarter]
    coverage: list[Cell]
    notes: list[Coded]

    def to_dict(self) -> dict:
        return _plain(asdict(self))


def _plain(value):
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    if isinstance(value, date):
        return value.isoformat()
    return value


KEYS = ("p10", "p50", "p90")


def _pcts(band: tuple[float, float, float] | None) -> dict | None:
    return None if band is None else dict(zip(KEYS, band, strict=True))


def vs_forecast(
    revenue: dict | None, ebit: dict | None, revenue_forecast: float, ebit_forecast: float
) -> tuple[dict | None, dict | None]:
    """A band as a change from the forecast: revenue as a growth (band = forecast × (1 + x)),
    EBIT in margin points of forecast revenue."""
    if revenue is None or ebit is None:
        return None, None
    return (
        {k: fm.growth(revenue[k], revenue_forecast) for k in KEYS},
        {k: fm.ratio(ebit[k] - ebit_forecast, revenue_forecast) for k in KEYS},
    )


def _no_history(h: int, pool: str, n_errors: int) -> Coded:
    need = R.MIN_ERRORS[pool]
    return Coded(
        "no_history",
        {"horizon": h, "pool": pool, "n_errors": n_errors, "min_errors": need},
        f"quarter {h}: {n_errors} past misses known in the {pool} pool, fewer than the {need} "
        "a range needs",
    )


def _beyond(h: int) -> Coded:
    return Coded(
        "beyond_horizon",
        {"horizon": h, "max_horizon": MAX_HORIZON},
        f"quarter {h}: past misses are measured for the first {MAX_HORIZON} quarters only",
    )


def _unchecked(ticker: str) -> Coded:
    return Coded(
        "basis_unchecked",
        {"checked": ticker},
        f"changes of reporting basis are counted for {ticker} only; other companies' misses may "
        "include some, scored as misses (backlog #162)",
    )


COVERAGE_SKIPPED = Coded(
    "coverage_skipped",
    {},
    "the track record was not computed for this call (it is the baseline range's either way)",
)


def _shocked_note(sim_id: str) -> Coded:
    return Coded(
        "shocked_plus_misses",
        {"sim_id": sim_id},
        "the range adds the baseline's past misses to each shocked sample of the simulation; the "
        "shocks mostly move where the band sits. When a shock captures an event the baseline "
        "would have missed, part of that miss is counted twice, which can widen the band a little",
    )


def _stale(on: date, newest: date) -> Coded:
    return Coded(
        "errors_stale",
        {"as_of": on.isoformat(), "errors_filed_to": newest.isoformat()},
        f"the stored misses end with actuals filed on {newest}; any filed after that and by "
        f"{on} are not in the range yet (they come with the next rebuild of the misses)",
    )


COVERAGE_IS_BASELINE = Coded(
    "coverage_is_baseline",
    {"basis": BASIS},
    "the track record is the baseline range's: past ranges were tested without shocks",
)


BASELINE_ONLY = Coded(
    "baseline_only",
    {"basis": BASIS},
    "the range shows how far the baseline forecast has missed before; it does not include news "
    "or other shocks, so it is not the whole uncertainty",
)
HORIZONS_POOLED = Coded(
    "horizons_pooled",
    {"horizons": list(R.HORIZONS)},
    "the track record counts quarters 1 to 4 together; M9 found it about the same at each",
)


SCALED = S.POOL
SCALED_METHOD = "rescaled_misses"
VERY_WIDE = 0.5  # revenue p10–p90 width over the centre (backlog #785, fixed before results)
TYPICAL_UNIT = {"revenue": "share_of_forecast", "ebit": "margin_fraction"}
UNIT = {"revenue": "log_ratio", "ebit": "margin_fraction"}


RANGE_GROUPS = {"range": "How far to trust the range"}
_RANGE_RULE = "Warren's own rule, fixed before results"
_CHRISTOFFERSEN = (
    "Christoffersen (1998), Evaluating interval forecasts, International Economic Review"
)
# Why each scaled-range code matters, for a student (backlog #796 item 1, #785 part 2a). Each
# rests on a Warren threshold, so `warren_rule` is always set and the app can say "Criterio
# propio de Warren" from data. Floats are fractions, as in the run-warning lessons.
RANGE_LESSONS = {
    "scale_not_yet": Lesson(
        "range",
        "Warren resizes the range to this company only once it has at least {min_own_pairs} "
        "past forecasts of its own, on at least {min_own_quarters} different quarters. Until "
        "then the range uses every company's misses unresized, and may be wider or narrower "
        "than this company needs.",
        {"min_own_pairs": S.MIN_OWN_PAIRS, "min_own_quarters": S.MIN_OWN_QUARTERS},
        None,
        f"{_RANGE_RULE}: the own-pool minimum of M9 and #125 (domains/evaluation/scaled_ranges.py)",
    ),
    "scale_at_floor": Lesson(
        "range",
        "This company's past misses are so small that Warren sizes the range by a minimum: "
        "about {revenue_floor}% of revenue (0.01 log points) and {ebit_floor} margin points of "
        "EBIT. A range with almost no width would look like certainty, and no forecast is "
        "that exact.",
        {"revenue_floor": S.FLOOR["revenue"], "ebit_floor": S.FLOOR["ebit"]},
        None,
        f"{_RANGE_RULE}: the scale floors of #125 (domains/evaluation/scaled_ranges.py)",
    ),
    "range_very_wide": Lesson(
        "range",
        "The range from p10 to p90 is at least {threshold}% of the forecast revenue itself, so the "
        "forecast's single number says little: read the range as a measure of uncertainty. Wide "
        "is not the same as wrong; the company's own track record says how often such ranges "
        "held the reported figure.",
        {"threshold": VERY_WIDE},
        _CHRISTOFFERSEN,
        f"{_RANGE_RULE}: the very-wide line of #785 (domains/evaluation/run_ranges.py)",
    ),
    "forecast_streak": Lesson(
        "range",
        "The forecast Warren made one quarter ahead missed in the same direction for at least "
        "{min_quarters} reported quarters in a row. Misses that keep the same sign suggest the "
        "forecast is biased for this company for now, and a range built from past misses "
        "assumes they are not; whether that made the range fall short is measured, and said "
        "only if it did.",
        {"min_quarters": ST.MIN_QUARTERS},
        "Campbell & Ghysels (1995), Federal budget projections: a nonparametric assessment of "
        f"bias and efficiency, Review of Economics and Statistics; {_CHRISTOFFERSEN}",
        f"{_RANGE_RULE}: four quarters, a fiscal year (domains/evaluation/streak.py)",
    ),
}


def typical(item: str, size: float) -> tuple[float, float]:
    """A size in the misses' own unit as the panel reads it: upward and downward shares of the
    forecast for revenue; margin points (a fraction) both ways for EBIT."""
    return fm.log_ratio_as_shares(size) if item == "revenue" else (size, size)


def scale_fields(target: dict) -> dict:
    out = {}
    for item in ITEMS:
        sc = target[item]
        up, down = typical(item, sc.value)
        out[item] = {"value": sc.value, "raw": sc.raw, "floor": S.FLOOR[item], "unit": UNIT[item],
                     "at_floor": sc.floored, "n_pairs": sc.n_pairs, "n_quarters": sc.n_quarters,
                     "typical_up": up, "typical_down": down,
                     "typical_unit": TYPICAL_UNIT[item]}  # fmt: skip
    return out


def _at_floor(item: str, h: int, sc) -> Coded:
    floor_up, floor_down = typical(item, S.FLOOR[item])
    raw_up, raw_down = typical(item, sc.raw)
    return Coded(
        "scale_at_floor",
        {"item": item, "horizon": h, "floor_up": floor_up, "floor_down": floor_down,
         "raw_up": raw_up, "raw_down": raw_down, "typical_unit": TYPICAL_UNIT[item]},
        f"quarter {h}: the company's typical {item} miss is smaller than Warren's minimum, so the "
        "range is sized by the minimum: a range with almost no width would look like certainty",
    )  # fmt: skip


def fallback_reason(known_h: list[R.ErrorPair], ticker: str) -> str:
    own = [p for p in known_h if p.ticker == ticker]
    if len(own) < S.MIN_OWN_PAIRS:
        return "own_pairs"
    if len({p.period for p in own}) < S.MIN_OWN_QUARTERS:
        return "own_quarters"
    return "pool"


def _not_yet(h: int, known_h: list[R.ErrorPair], ticker: str, n_pool: int) -> Coded:
    own = [p for p in known_h if p.ticker == ticker]
    reason = fallback_reason(known_h, ticker)
    return Coded(
        "scale_not_yet",
        {"horizon": h, "reason": reason, "n_own_pairs": len(own),
         "n_own_quarters": len({p.period for p in own}), "min_own_pairs": S.MIN_OWN_PAIRS,
         "min_own_quarters": S.MIN_OWN_QUARTERS, "n_pool": n_pool, "min_pool": S.MIN_POOL},
        f"quarter {h}: the company has {len(own)} past misses of its own on "
        f"{len({p.period for p in own})} quarters (a scale needs {S.MIN_OWN_PAIRS} on "
        f"{S.MIN_OWN_QUARTERS}), or too few rescaled misses ({n_pool}, a range needs "
        f"{S.MIN_POOL}); the range is every company's past misses as they are",
    )  # fmt: skip


def _very_wide(h: int, band: dict, centre: float, share: float) -> Coded:
    return Coded(
        "range_very_wide",
        {"item": "revenue", "horizon": h, "p10": band["p10"], "p90": band["p90"],
         "centre": centre, "width_share": share, "threshold": VERY_WIDE},
        f"quarter {h}: the revenue range is {share:.0%} of the forecast wide; read it as a measure "
        "of the uncertainty, not a fine estimate (Warren's own threshold: half the forecast)",
    )  # fmt: skip


def very_wide(revenue: dict | None, centre: float) -> float | None:
    """The revenue band's width over the centre when it is at least VERY_WIDE, else None."""
    if revenue is None or not centre > 0:
        return None
    share = fm.relative_width(revenue["p10"], revenue["p90"], centre)
    return share if share >= VERY_WIDE else None


def scaled_bands(
    forecasts: dict[int, tuple[float, float]],
    middle: dict[int, tuple[float, float]],
    pairs: list[R.ErrorPair],
    on: date,
    ticker: str,
    seed_key: str,
    n: int,
    samples: dict[int, tuple[np.ndarray, np.ndarray]],
    pooled: dict[int, Band],
) -> dict[int, Band]:
    """The scaled band of each horizon (backlog #785): #125's rescaled pool drawn in one call over
    the horizons, or the pooled band of the same call, relabelled, while it has no range."""
    seed = R.range_seed(seed_key, SCALED)
    built = S.scaled_ranges(samples, pairs, on, ticker, seed, n)
    out = {}
    for h, sr in sorted(built.items()):
        if sr.range.ok and sr.target is not None:
            revenue, ebit = _pcts(sr.range.revenue), _pcts(sr.range.ebit)
            rev_vs, ebit_vs = vs_forecast(revenue, ebit, *forecasts[h])
            rev_vc, ebit_vc = vs_forecast(revenue, ebit, *middle[h])
            notes = [_at_floor(i, h, sr.target[i]) for i in ITEMS if sr.target[i].floored]
            notes.append(_unchecked(ticker))
            out[h] = Band(SCALED, sr.range.n_errors, sr.range.n_quarters, revenue, ebit, rev_vs,
                          ebit_vs, None, SCALED_METHOD, None, notes, rev_vc, ebit_vc, "scaled",
                          scale_fields(sr.target))  # fmt: skip
            continue
        p = pooled[h]
        notes = list(p.notes)
        kind = None
        if p.missing is None:
            known_h = R.known(pairs, on, h, "pooled", ticker)
            notes.insert(0, _not_yet(h, known_h, ticker, sr.range.n_errors))
            kind = "pooled"
        out[h] = replace(p, pool=SCALED, notes=notes, kind=kind)
    return out


def centers(samples: dict[int, tuple[np.ndarray, np.ndarray]]) -> dict[int, tuple[float, float]]:
    """The median revenue and EBIT of each horizon's samples (M9's `forecast` of a variant)."""
    return {h: (float(np.median(r)), float(np.median(e))) for h, (r, e) in samples.items()}


def bands(
    forecasts: dict[int, tuple[float, float]],
    pairs: list[R.ErrorPair],
    on: date,
    ticker: str,
    subject_id: str,
    n: int = DEFAULT_SAMPLES,
    flags: set[tuple[str, str, str]] | None = None,
    samples: dict[int, tuple[np.ndarray, np.ndarray]] | None = None,
    basis: str = BASIS,
    scaled: bool = False,
) -> dict[int, list[Band]]:
    """Both pools' bands per horizon 1–4, as M9 builds a subject's (`ranges.subject_rows`).
    `flags` holds this company's basis changes as (origin id, period, item). Without `samples`
    the misses are applied to the forecasts repeated n times (the baseline range); with them,
    to each sample, and the change from the forecast is read from the samples' median. The
    seed key is `<subject_id>:<basis>`. With `scaled`, a third band per horizon (backlog #785),
    and every band gets the very-wide note when its revenue range is."""
    if samples is None:
        samples = R.constant_samples(forecasts, n)
        middle = forecasts
    else:
        middle = centers(samples)
    out: dict[int, list[Band]] = {h: [] for h in forecasts}
    for pool in R.POOLS:
        seed = R.range_seed(f"{subject_id}:{basis}", pool)
        for h, r in sorted(R.ranges(samples, pairs, on, pool, ticker, seed, n).items()):
            revenue, ebit = _pcts(r.revenue), _pcts(r.ebit)
            rev_vs, ebit_vs = vs_forecast(revenue, ebit, *forecasts[h])
            rev_vc, ebit_vc = vs_forecast(revenue, ebit, *middle[h])
            changes, notes = None, []
            if pool == "own" and flags is not None:
                changes = sum(
                    any((p.origin_id, p.period, i) in flags for i in ITEMS)
                    for p in R.known(pairs, on, h, pool, ticker)
                )
            else:
                notes.append(_unchecked(ticker))
            out[h].append(Band(pool, r.n_errors, r.n_quarters, revenue, ebit, rev_vs, ebit_vs,
                               changes, METHOD, None if r.ok else _no_history(h, pool, r.n_errors),
                               notes, rev_vc, ebit_vc))  # fmt: skip
    if scaled:
        third = scaled_bands(forecasts, middle, pairs, on, ticker, f"{subject_id}:{basis}", n,
                             samples, {h: bs[0] for h, bs in out.items()})  # fmt: skip
        for h, bs in out.items():
            bs.append(third[h])
            for b in bs:
                share = very_wide(b.revenue, middle[h][0])
                if share is not None and b.revenue is not None:  # share is None without one
                    b.notes.append(_very_wide(h, b.revenue, middle[h][0], share))
    return out


def basis_flags(conn: sqlite3.Connection, ticker: str, on: date) -> set[tuple[str, str, str]]:
    """This company's origin quarters whose reporting filing recast the year before
    (`hindsight` `restated_basis`, v0.9.7), with the filings public by `on`: (origin, period,
    item)."""
    return set(basis_flag_dates(conn, ticker, on))


def basis_flag_dates(
    conn: sqlite3.Connection, ticker: str, on: date
) -> dict[tuple[str, str, str], date | None]:
    """`basis_flags` with each flag's own date: the newest filing behind its quarter's revenue
    and EBIT actuals (the day `hindsight` reads the year-before comparative on), so a check can
    compare it with the stored `actual_filed_at` (backlog #789)."""
    from domains.evaluation.hindsight import FactReads, against_actuals

    reads = FactReads(conn)  # every origin of the company reads the same filings (#252)
    out: dict[tuple[str, str, str], date | None] = {}
    for o in conn.execute(
        "SELECT origin_id, run_id FROM forecast_origins WHERE ticker = ? AND status = 'ok' "
        "AND as_of < ? ORDER BY origin_id",
        (ticker, on.isoformat()),
    ).fetchall():
        for q in against_actuals(conn, o["run_id"], on, reads).quarters[:MAX_HORIZON]:
            days = [
                _day(f.filed_at)
                for i in q.items
                for f in i.filings
                if f is not None and f.filed_at is not None  # a filing no stored fact names
            ]
            for item in q.items:
                if item.missing is not None and item.missing.code == "restated_basis":
                    out[(o["origin_id"], q.period, item.name)] = max(days) if days else None
    return out


def _day(d: date | str) -> date:
    return d if isinstance(d, date) else date.fromisoformat(d)


# An origin's baseline range rows depend only on the origin (its date, run and forecasts), every
# past miss and the sample count, never on the date asked, so one process builds each once
# (backlog #477 item 2: the track record took about 4 s of every answer). The kept rows are
# used only while the misses and the count are equal to the ones they were built from, and an
# origin only while it is equal to the one they were built for; anything else builds afresh.
# One lock around the check, the build and the read, since the app serves requests on worker
# threads and a reset between another thread's check and its write would keep rows built from
# other misses (analyst, design review).
# The kept rows have no size limit: one entry per origin of the misses in use (about 550 today).
# A miss never comes back as NaN: SQLite stores NaN as NULL, read back as None (not filtered
# here; see #495), so equal misses always compare equal.
_KEPT: dict = {"pairs": None, "n": None, "rows": {}}
_KEPT_LOCK = threading.Lock()


def _kept(s: R.Subject, pairs: list[R.ErrorPair], n: int, which: str, build) -> list[dict]:
    exact = tuple(pairs)
    quarters = json.dumps(s.quarters, sort_keys=True)
    key = (s.kind, s.subject_id, s.ticker, s.as_of, s.run_id, quarters, which)
    with _KEPT_LOCK:
        if _KEPT["pairs"] != exact or _KEPT["n"] != n:
            _KEPT.update(pairs=exact, n=n, rows={})
        kept = _KEPT["rows"]
        if key not in kept:
            kept[key] = build()
        return [dict(row) for row in kept[key]]


def _origin_rows(s: R.Subject, pairs: list[R.ErrorPair], n: int) -> list[dict]:
    """`R.subject_rows` of an origin's baseline, built once per process for the same inputs."""
    return _kept(
        s, pairs, n, "m9", lambda: R.subject_rows(s, pairs, {BASIS: R.baseline_samples(s, n)}, n)
    )


def merged_scaled_rows(scaled: list[dict], pooled: list[dict]) -> list[dict]:
    """An origin's rows under the scaled pool as the screen would show them (backlog #785): its
    scaled row, or its pooled row relabelled `scaled` (with `fallback`) where that has no range."""
    by = {(r["horizon"], r["item"]): r for r in pooled if r["pool"] == "pooled"}
    out = []
    for r in scaled:
        if r["status"] == "no_history":
            p = by[(r["horizon"], r["item"])]
            out.append(p | {"pool": SCALED, "fallback": True})
        else:
            out.append({k: v for k, v in r.items() if k not in ("scale", "tail")}
                       | {"fallback": False})  # fmt: skip
    return out


def _origin_scaled_rows(s: R.Subject, pairs: list[R.ErrorPair], n: int) -> list[dict]:
    pooled = _origin_rows(s, pairs, n)
    return _kept(s, pairs, n, SCALED,
                 lambda: merged_scaled_rows(S.subject_rows(s, pairs, n), pooled))  # fmt: skip


def forget_kept_rows() -> None:
    """Drop the kept origin rows (tests, or a caller that wants a cold build)."""
    with _KEPT_LOCK:
        _KEPT.update(pairs=None, n=None, rows={})


def scored_origin_rows(
    conn: sqlite3.Connection,
    on: date,
    pairs: list[R.ErrorPair],
    n: int = DEFAULT_SAMPLES,
    scaled: bool = False,
) -> list[dict]:
    """M9's rolling-test rows cut at `on`: baseline ranges of the origins dated ROLLING_FROM or
    later and before `on`, each from the misses known on its own date, scored only where the
    item's actual was filed by `on`. Each row gains `ticker`. With `scaled`, each origin's rows
    under the scaled pool too (`merged_scaled_rows`)."""
    query = "SELECT origin_id, horizon, item, actual_filed_at FROM baseline_errors"
    filed = {(r["origin_id"], r["horizon"], r["item"]): r["actual_filed_at"]
             for r in conn.execute(query)}  # fmt: skip
    out = []
    for s in R.origin_subjects(conn):
        if not (R.ROLLING_FROM <= s.as_of < on):
            continue
        rows = _origin_rows(s, pairs, n)
        if scaled:
            rows += _origin_scaled_rows(s, pairs, n)
        for row in rows:
            when = filed.get((s.subject_id, row["horizon"], row["item"]))
            if row["status"] == "ok" and when and date.fromisoformat(when) <= on:
                out.append(row | {"ticker": s.ticker})
    return out


def per_horizon(rows: list[dict]) -> list[dict]:
    """A cell's counts for each quarter ahead, 1 to MAX_HORIZON (backlog #168 item 1)."""
    out = []
    for h in range(1, MAX_HORIZON + 1):
        rs = [r for r in rows if r["horizon"] == h]
        c = cover(rs)
        quarters = len({(r["ticker"], r["period"]) for r in RR.scored(rs)})
        out.append({"horizon": h, "inside": c.inside, "below": c.below, "above": c.above,
                    "n": c.n, "n_quarters": quarters, "share": c.share})  # fmt: skip
    return out


def edge_note(e: RR.EdgeRead) -> Coded:
    """The note of a cell read at the edge (backlog #168, #845): `all_or_none` or
    `surer_than_perfect`. Shared by `run_ranges` and `track_record`."""
    inside = e.side == "inside"
    k = e.k
    if e.reason == "all_or_none":
        share = 1.0 if inside else 0.0
        how = (f"could still be as low as {e.read[0]:.0%}" if inside
               else f"could still be as high as {e.read[1]:.0%}")  # fmt: skip
        blocks = RR.blocks_bound(k, e.side)
        n_blocks = math.ceil(k / RR.BLOCK)
        in_blocks = blocks[0] <= TARGET <= blocks[1]
        verdict = "is not ruled out" if in_blocks else "is still ruled out"
        return Coded(
            "all_or_none",
            {"side": e.side, "n_calendar_quarters": k, "low": e.read[0], "high": e.read[1],
             "n_blocks": n_blocks, "target_in_blocks": in_blocks},
            f"every one of the {k} calendar quarters fell {e.side} its range, so resampling them "
            f"always gives {share:.0%}; counting each calendar quarter once and as independent, "
            f"the share of calendar quarters {e.side} {how} (90% interval); counted more "
            f"cautiously, with every four neighbouring quarters as one since one forecast covers "
            f"four ({n_blocks} trials), an {TARGET:.0%} range {verdict}",
        )  # fmt: skip
    end = "perfect_low" if inside else "perfect_high"
    edge = e.perfect[0] if inside else e.perfect[1]
    other = "outside" if inside else "inside"
    word = "at least" if inside else "at most"
    which = "low" if inside else "high"
    return Coded(
        "surer_than_perfect",
        {"side": e.side, "n_calendar_quarters": k, end: edge, "low": e.read[0],
         "high": e.read[1]},
        f"resampling the {k} calendar quarters read surer than a record with no quarter "
        f"{other} its range could be ({word} {edge:.0%}, 90% interval), so the {which} end is "
        f"read as {edge:.0%}; the other end is still the resampled one",
    )  # fmt: skip


def verdict(share: float | None) -> str | None:
    if share is None:
        return None
    if share < ACCEPTABLE[0]:
        return "too_narrow"
    return "too_wide" if share > ACCEPTABLE[1] else "held"


def coverage_cells(
    rows: list[dict],
    ticker: str,
    on: date,
    flags: set[tuple[str, str, str]] | None = None,
    pools: tuple[str, ...] = R.POOLS,
) -> list[Cell]:
    """Inside, below and above p10–p90, per pool, scope (all companies, this one) and item.
    Every count reads only scored rows (backlog #862); the width reads every row with a band,
    as M9's width always has."""
    cells: list[Cell] = []
    for pool in pools:
        alls: dict[str, float | None] = {}
        for scope in SCOPES:
            mine = [r for r in rows if r["pool"] == pool
                    and (scope == "all" or r["ticker"] == ticker)]  # fmt: skip
            width = RR.widths(mine)
            for item in ITEMS:
                # scored rows only, as the cover and the edge read count (backlog #862)
                rs = RR.scored([r for r in mine if r["item"] == item])
                c = cover(rs)
                quarters = len({(r["ticker"], r["period"]) for r in rs})
                clusters = RR.n_clusters(rs)
                missing = None
                if on <= R.ROLLING_FROM:
                    missing = Coded(
                        "no_coverage_history",
                        {"origins_from": R.ROLLING_FROM.isoformat(), "as_of": on.isoformat()},
                        f"the range's track record starts with forecasts made from "
                        f"{R.ROLLING_FROM}; none was made before {on}",
                    )
                elif quarters < MIN_QUARTERS:
                    missing = Coded(
                        "few_scored",
                        {"n": c.n, "n_quarters": quarters, "min_quarters": MIN_QUARTERS},
                        f"only {quarters} past quarters to check the range on, fewer than "
                        f"{MIN_QUARTERS}: the share means little",
                    )
                iv = RR.cluster_bootstrap(rs)
                share = c.share
                if scope == "all":
                    alls[item] = share
                differs = None
                judged = not missing and iv is not None
                notes = []
                bound = None
                edge = RR.edge_read(rs, iv) if judged else None
                if edge is not None:  # the bootstrap fails at the edge (#168, #845)
                    bound = edge.read
                    notes.append(edge_note(edge))
                read = bound or iv
                if (
                    scope == "company"
                    and judged
                    and read is not None
                    and (whole := alls.get(item)) is not None
                ):
                    differs = not (read[0] <= whole <= read[1])
                changes = outside = None
                if scope == "company" and flags is not None:
                    hit = [r for r in rs if (r["subject_id"], r["period"], item) in flags]
                    changes = len(hit)
                    outside = sum(not RR.is_inside(r) for r in hit)
                elif scope == "all":
                    notes.append(_unchecked(ticker))
                cells.append(Cell(
                    pool=pool, scope=scope, item=item, inside=c.inside, below=c.below,
                    above=c.above, n=c.n, n_quarters=quarters, n_clusters=clusters,
                    share=share, interval=list(iv) if iv else None, target=TARGET,
                    acceptable=list(ACCEPTABLE), verdict=None if missing else verdict(share),
                    target_in_interval=(
                        None if not judged or read is None else read[0] <= TARGET <= read[1]
                    ),
                    differs_from_all=differs, width=width[item], basis_changes=changes,
                    basis_changes_outside=outside, origins_from=R.ROLLING_FROM,
                    missing=missing, notes=notes,
                    n_fallback=(
                        sum(bool(r.get("fallback")) for r in rs) if pool == SCALED else None
                    ),
                    by_horizon=per_horizon(rs), bound=list(bound) if bound else None,
                ))  # fmt: skip
    return cells


def simulation_samples(
    conn: sqlite3.Connection, run_id: str, sim_id: str, periods: list[str]
) -> tuple[int, dict[int, tuple[np.ndarray, np.ndarray]]]:
    """The stored simulation's sample count and its shocked revenue and EBIT samples for every
    forecast quarter (horizon 1 up), drawn again from its stored shocks and seed
    (`montecarlo.sample_lines`)."""
    sim = conn.execute(
        "SELECT run_id, seed, n_samples FROM simulations WHERE sim_id = ?", (sim_id,)
    ).fetchone()
    if sim is None:
        raise EvaluationError(f"simulation {sim_id} is not stored")
    if sim["run_id"] != run_id:
        raise EvaluationError(f"simulation {sim_id} is of run {sim['run_id']}, not {run_id}")
    n = sim["n_samples"]
    lines = sample_lines(
        load_assumptions(conn, run_id), load_simulation_shocks(conn, sim_id), n, sim["seed"]
    )
    samples = {
        h: (lines[("revenue", p)], lines[("ebit", p)]) for h, p in enumerate(periods, start=1)
    }
    return n, samples


def _path(rows: list) -> dict[str, tuple[float, float]]:
    """Revenue and EBIT of the first MAX_HORIZON forecast quarters from a run's rows: revenue
    from the seed and revenue growth (lag 4, as `dcf.compute`), EBIT as revenue × margin."""
    index = dcf.index_rows(rows)
    seed_periods, periods = dcf.forecast_periods(index)
    quarters = periods[:MAX_HORIZON]
    growth = [index["revenue_growth"][p] for p in periods[: dcf.QUARTERS]]
    revenue = fm.compound([index[dcf.SEED][p] for p in seed_periods], growth, lag=4)
    return {p: (revenue[i], revenue[i] * index["operating_margin"][p])
            for i, p in enumerate(quarters)}  # fmt: skip


def path_note(conn: sqlite3.Connection, run_id: str) -> Coded | None:
    """`path_not_baseline` when `run_id` is a what-if whose revenue or EBIT in quarters 1–4
    differs from its parent's (backlog #168 item 2), read from the rows behind both, so a parent
    stored under older code is compared on today's arithmetic; None otherwise."""
    run = conn.execute("SELECT parent_run_id FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    parent = run["parent_run_id"] if run is not None else None
    if parent is None:
        return None
    grand = conn.execute("SELECT parent_run_id FROM runs WHERE run_id = ?", (parent,)).fetchone()
    if grand["parent_run_id"] is not None:  # whatif.revalue refuses a what-if of a what-if
        raise EvaluationError(f"{run_id}'s parent {parent} is itself a what-if")
    mine, theirs = _path(load_assumptions(conn, run_id)), _path(load_assumptions(conn, parent))
    changed: list[dict[str, Any]] = []
    for p, (rev, ebit) in mine.items():
        items = [i for i, a, b in (("revenue", rev, theirs[p][0]), ("ebit", ebit, theirs[p][1]))
                 if a != b]  # fmt: skip
        if items:
            changed.append({"period": p, "items": items})
    if not changed:
        return None
    labels = ", ".join(c["period"] for c in changed)
    return Coded(
        "path_not_baseline",
        {"parent_run_id": parent, "changed": changed},
        f"this is a what-if of {parent} whose revenue or operating profit differs from the "
        f"forecast built from data in {labels}; the range applies Warren's past misses to it, "
        "but those misses measure the baseline's forecasts, not this path",
    )


def _choices(rows) -> dict[str, str | None]:
    """A run's owner choices, `{name: value}` for every name in `USER_CHOICES`, from its
    `source = 'user'` rows (backlog #846). A missing `terminal_method` is Gordon on FCFF, the
    engine's rule for runs made before it existed (`runs.CHOICES_ADDED_LATER`); any other missing
    choice, or a row whose text can't be read back, is None: "not recorded", which never matches."""
    out: dict[str, str | None] = {name: None for name in sorted(USER_CHOICES)}
    out["terminal_method"] = GORDON
    for row in rows:
        if row["name"] not in USER_CHOICES:
            continue
        try:
            out[row["name"]] = UserChoice.from_assumption(
                Assumption(
                    name=row["name"],
                    period=row["period"],
                    value=row["value"],
                    source="user",
                    method=row["method"],
                )
            ).value
        except (EngineError, ValueError):  # pydantic's ValidationError is a ValueError
            out[row["name"]] = None
    return out


def _user_rows(conn: sqlite3.Connection, run_ids: list[str]) -> dict[str, list]:
    rows: dict[str, list] = {r: [] for r in run_ids}
    for i in range(0, len(run_ids), 500):
        chunk = run_ids[i : i + 500]
        marks = ",".join("?" * len(chunk))
        for row in conn.execute(
            "SELECT run_id, name, period, value, method FROM assumptions "
            f"WHERE source = 'user' AND run_id IN ({marks})",
            chunk,
        ):
            rows[row["run_id"]].append(row)
    return rows


def known_origin_ids(known: list[R.ErrorPair]) -> list[str]:
    """The origins whose misses build the range: those behind `known`, every company, horizon
    and pool (an upper bound when a horizon or pool draws no range), backlog #849."""
    return sorted({p.origin_id for p in known})


def _origin_column(conn: sqlite3.Connection, column: str, origin_ids: list[str]) -> list[tuple]:
    """`column` of each ok origin in `origin_ids`, read in chunks of 500."""
    out = []
    for i in range(0, len(origin_ids), 500):
        chunk = origin_ids[i : i + 500]
        marks = ",".join("?" * len(chunk))
        out += [tuple(r) for r in conn.execute(
            f"SELECT {column} FROM forecast_origins WHERE origin_id IN ({marks}) "
            "AND status = 'ok'", chunk)]  # fmt: skip
    return out


def code_versions_of(conn: sqlite3.Connection, origin_ids: list[str]) -> list[str]:
    """The code versions of the ok origins in `origin_ids`."""
    return sorted({v for (v,) in _origin_column(conn, "code_version", origin_ids)})


def code_versions(conn: sqlite3.Connection, known: list[R.ErrorPair]) -> list[str]:
    """The code versions of the origins whose misses build the range (backlog #849)."""
    return code_versions_of(conn, known_origin_ids(known))


def choices_note(conn: sqlite3.Connection, run_id: str, known: list[R.ErrorPair]) -> Coded | None:
    """`choices_differ` when the owner's method choices of `run_id` (of its parent, for a
    what-if: the run built from data) differ from those of any origin whose misses build the
    range (the origins behind `known`), backlog #846; None otherwise, and when no such origin
    has a run."""
    row = conn.execute("SELECT parent_run_id FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    root = row["parent_run_id"] or run_id
    origin_runs = [r for (r,) in _origin_column(conn, "run_id", known_origin_ids(known))
                   if r is not None]  # fmt: skip
    if not origin_runs:
        return None
    rows = _user_rows(conn, sorted({*origin_runs, root}))
    mine = _choices(rows[root])
    theirs = [_choices(rows[r]) for r in origin_runs]
    differs: list[dict[str, Any]] = []
    for name, value in mine.items():
        counts: dict = {}
        for c in theirs:
            counts[c[name]] = counts.get(c[name], 0) + 1
        if value is None or set(counts) != {value}:
            values = sorted(counts, key=lambda v: (v is None, v or ""))
            differs.append({"name": name, "run": value,
                            "origins": [{"value": v, "n": counts[v]} for v in values]})  # fmt: skip
    if not differs:
        return None

    def said(v):
        return "not recorded" if v is None else v

    parts = "; ".join(
        f"{d['name']}: the run's {said(d['run'])}, theirs "
        + ", ".join(f"{said(o['value'])} ({o['n']})" for o in d["origins"])
        for d in differs
    )
    return Coded(
        "choices_differ",
        {"run_choices": mine, "n_origins": len(theirs), "differs": differs},
        "the run was made under other method choices than the past forecasts whose misses build "
        f"this range ({parts}); the range measures those forecasts, not this run's method",
    )


def run_ranges(
    conn: sqlite3.Connection,
    run_id: str,
    n: int = DEFAULT_SAMPLES,
    check_basis: bool = True,
    sim_id: str | None = None,
    coverage: bool = True,
    scaled: bool = False,
) -> RunRanges:
    """The range of each forecast quarter of `run_id` and the range's track record, as of the
    run's own date. `check_basis` runs the change-of-basis count on the run's company. With
    `sim_id` (a simulation of this run), the range is built on its shocked samples, with its own
    sample count in place of `n` (backlog #167). `coverage=False` skips the track record.
    `scaled=True` adds the scaled band, its notes and its track record (backlog #785)."""
    run = conn.execute(
        "SELECT ticker, as_of, code_version FROM runs WHERE run_id = ?", (run_id,)
    ).fetchone()
    if run is None:
        raise EvaluationError(f"run {run_id} is not stored")
    ticker, on = run["ticker"], date.fromisoformat(run["as_of"])
    outputs = load_outputs(conn, run_id)
    periods = sorted(p for (name, p) in outputs if name == "revenue" and p not in YEARS)
    samples, basis, subject, coverage_n = None, BASIS, run_id, n
    if sim_id is not None:
        n, samples = simulation_samples(conn, run_id, sim_id, periods)
        basis, subject = SHOCKED, sim_id
    pairs = R.load_pairs(conn)
    known = [p for p in pairs if p.filed_at <= on]
    flags = basis_flags(conn, ticker, on) if check_basis else None
    forecasts = {
        h: (outputs[("revenue", p)], outputs[("ebit", p)])
        for h, p in enumerate(periods, start=1)
        if h <= MAX_HORIZON
    }
    banded = None if samples is None else {h: samples[h] for h in forecasts}
    by_h = bands(forecasts, known, on, ticker, subject, n, flags, banded, basis, scaled)
    pools = (*R.POOLS, SCALED) if scaled else R.POOLS
    middle = forecasts if samples is None else centers(samples)
    quarters = []
    for h, p in enumerate(periods, start=1):
        bs = by_h.get(h) or [
            Band(pool, 0, 0, None, None, None, None, None, METHOD, _beyond(h)) for pool in pools
        ]
        rev, ebit = outputs[("revenue", p)], outputs[("ebit", p)]
        center = middle.get(h, (rev, ebit))
        quarters.append(Quarter(p, h, rev, ebit, bs, *center))
    cells = []
    if coverage:
        rows = scored_origin_rows(conn, on, pairs, coverage_n, scaled)  # the baseline's
        cells = coverage_cells(rows, ticker, on, flags, pools)
    if sim_id is None:
        notes = [BASELINE_ONLY, HORIZONS_POOLED]
    else:
        notes = [_shocked_note(sim_id), COVERAGE_IS_BASELINE, HORIZONS_POOLED]
    if not coverage:
        notes.append(COVERAGE_SKIPPED)
    if scaled:  # the streak reads every flag public by the run's date (backlog #785 part 2a)
        streak_notes = ST.run_notes(conn, ticker, on, flags)
    else:
        streak_notes = []
    newest = max((p.filed_at for p in pairs), default=None)
    if newest is not None and on > newest:
        notes.append(_stale(on, newest))
    versions = code_versions(conn, known)  # the origins whose misses build the range
    if versions and run["code_version"] not in versions:
        notes.append(Coded(
            "code_differs",
            {"run_code_version": run["code_version"], "origins_code_versions": versions},
            f"the run was made with code {run['code_version']}; the past misses are those of the "
            f"baseline built with {', '.join(versions)}",
        ))  # fmt: skip
    choices = choices_note(conn, run_id, known)
    if choices is not None:
        notes.append(choices)
    path = path_note(conn, run_id)
    if path is not None:
        notes.append(path)
    notes += streak_notes
    return RunRanges(
        run_id, ticker, on, _currency(conn), basis, sim_id, n, R.pairs_sha256(known),
        max((p.filed_at for p in known), default=None), quarters, cells, notes,
    )  # fmt: skip


# -- text --------------------------------------------------------------------------------------


def _m(value: float | None) -> str:
    return "–" if value is None else f"{value / 1e6:,.0f}"


def _p(value: float | None) -> str:
    return "–" if value is None else f"{value * 100:.0f}%"


def render(r: RunRanges) -> str:
    """The call as text: a table per pool, the track record and the notes."""
    out = [
        f"{r.ticker} run {r.run_id}"
        + (f", simulation {r.sim_id}" if r.sim_id else "")
        + f" as of {r.as_of}: p10–p90 range of the {r.basis} forecast "
        f"from past misses filed by {r.as_of} (newest {r.errors_filed_to}); {r.currency} millions",
    ]
    pools = [b.pool for b in r.quarters[0].bands] if r.quarters else list(R.POOLS)
    for i, pool in enumerate(pools):
        whose = {"pooled": "every company", SCALED: f"every company, resized to {r.ticker}"}.get(
            pool, f"{r.ticker} only"
        )
        out += ["", f"{pool} pool (past misses of {whose})",
                "| Quarter | Revenue | p10 | p50 | p90 | EBIT | p10 | p50 | p90 | Misses |",
                "|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
        for q in r.quarters:
            b = q.bands[i]
            rev, ebit = b.revenue or {}, b.ebit or {}
            out.append(
                f"| {q.period} | {_m(q.revenue_forecast)} | "
                + " | ".join(_m(rev.get(k)) for k in KEYS)
                + f" | {_m(q.ebit_forecast)} | "
                + " | ".join(_m(ebit.get(k)) for k in KEYS)
                + f" | {b.n_errors if b.missing is None else b.missing.code} |"
            )
    out += ["", f"Track record: share of past quarters inside their p10–p90 (target "
            f"{TARGET:.0%}, acceptable {ACCEPTABLE[0]:.0%}–{ACCEPTABLE[1]:.0%}), forecasts made "
            f"from {R.ROLLING_FROM} to before {r.as_of}"]  # fmt: skip
    for c in r.coverage:
        who = "all companies" if c.scope == "all" else r.ticker
        iv = f"{_p(c.interval[0])}–{_p(c.interval[1])}" if c.interval else "–"
        line = (f"- {c.pool} range, {c.item}, {who}: {_p(c.share)} inside ({c.inside} of {c.n} "
                f"rows, {c.n_quarters} quarters; {c.below} below, {c.above} above), 90% interval "
                f"{iv}, {c.missing.code if c.missing else c.verdict}")  # fmt: skip
        if c.bound:
            side = "inside" if c.share else "outside"
            line += (f" (all {c.n_clusters} calendar quarters {side}: exact "
                     f"{_p(c.bound[0])}–{_p(c.bound[1])})")  # fmt: skip
        if c.n_fallback:
            line += f"; {c.n_fallback} rows are the pooled range (no scale yet)"
        if c.basis_changes:
            line += (f"; {c.basis_changes} rows are changes of basis "
                     f"({c.basis_changes_outside} outside)")  # fmt: skip
        out.append(line)
        if c.by_horizon:
            out.append("  by quarter ahead (inside of rows): " + ", ".join(
                f"q{h['horizon']} {h['inside']}/{h['n']}" for h in c.by_horizon))  # fmt: skip
    for q in r.quarters:
        for b in q.bands:
            for n in b.notes:
                if n.code in ("scale_not_yet", "scale_at_floor", "range_very_wide"):
                    out.append(f"Note ({b.pool}): {n.text}")
    out += ["", *[f"Note: {n.text}" for n in r.notes]]
    if any(n.code == "basis_unchecked" for c in r.coverage for n in c.notes):
        out.append(f"Note: {_unchecked(r.ticker).text}")
    return "\n".join(out) + "\n"
