"""Would correcting the forecast's recent one-way misses have helped? (backlog #799 item 1)

Information only: nothing is stored and no forecast, range or note changes. For each origin
(company, date D), b is the mean of the newest four consecutive quarter-1 misses reported by D
(a gap, a quarter with no miss or a change of basis public by D ends the history). The stored
miss e becomes e − b; skill = 1 − Σ|e − b| / Σ|e|. Judged on horizon 1 with a cluster bootstrap
by calendar quarter and every leave-one-company-out skill above zero; readings beside it: other
horizons, RMSE skill, the slope of e on b, and Trigg's tracking signal as a gate.
Design: docs/designs/backlog-799-bias-check.md.
"""

import math
import sqlite3
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date

import numpy as np

from domains.evaluation import ranges as R
from domains.evaluation import ranges_report as RR
from domains.evaluation import streak as ST
from domains.evaluation.backtest import BOOTSTRAP_DRAWS, BOOTSTRAP_SEED
from domains.evaluation.harness import parse_label

WINDOW = 4  # quarters in the correction: a fiscal year, the streak's own line
TRIGG_ALPHA = 0.1
TRIGG_ALARM = 0.51  # Trigg (1964): about the 95% limit at alpha 0.1
JUDGED_HORIZON = 1
LEFT_OUT_FOR_READING = ST.LEFT_OUT_FOR_READING


# -- the history and the correction ------------------------------------------------------------


@dataclass(frozen=True)
class History:
    misses: list[float]  # consecutive quarters, oldest first, ending at the newest reported
    ended_by: str  # why the walk back stopped


def history(
    rows: list[ST.H1Row],
    ticker: str,
    item: str,
    on: date,
    flags: dict[tuple[str, str, str], date | None],
    coverage_ends: date | None = None,
) -> History:
    """The consecutive quarter-1 misses ending at the newest quarter reported by `on`, as
    `streak.streak` reads them, whatever their sign. A flag with no date counts as public."""
    by_period: dict[str, list[ST.H1Row]] = defaultdict(list)
    for r in rows:
        if r.ticker == ticker and r.item == item and r.filed_at is not None and r.filed_at <= on:
            by_period[r.period].append(r)
    if not by_period:
        return History([], "history")
    if coverage_ends is not None and coverage_ends <= on:
        return History([], "history_cut")
    oldest = min(by_period, key=parse_label)

    def flagged(r: ST.H1Row) -> bool:
        key = (r.origin_id, r.period, item)
        if key not in flags:
            return False
        when = flags[key]
        return when is None or when <= on

    out: list[float] = []
    period = max(by_period, key=parse_label)
    while True:
        if period not in by_period:
            why = "history" if parse_label(period) < parse_label(oldest) else "gap"
            return History(out[::-1], why)
        rs = by_period[period]
        if any(flagged(r) for r in rs):
            return History(out[::-1], "basis_change")
        misses = [r.error for r in rs if r.error is not None]
        if not misses:
            return History(out[::-1], "no_miss")
        out.append(statistics.median(misses))
        period = ST._previous(period)


def correction(h: History) -> float | None:
    """The mean of the newest `WINDOW` misses, or None with fewer."""
    if len(h.misses) < WINDOW:
        return None
    return sum(h.misses[-WINDOW:]) / WINDOW


def trigg(misses: list[float], alpha: float = TRIGG_ALPHA) -> float:
    """Trigg's tracking signal after the last miss: E / M, E₀ = 0, M₀ = |first miss|."""
    if not misses:
        return 0.0
    e, m = 0.0, abs(misses[0])
    for x in misses:
        e = alpha * x + (1 - alpha) * e
        m = alpha * abs(x) + (1 - alpha) * m
    return 0.0 if m == 0 else e / m


# -- scored rows ---------------------------------------------------------------------------------


def scored_rows(conn: sqlite3.Connection, start: date = R.ROLLING_FROM) -> list[dict]:
    """Ok misses of ok origins dated from `start`, every horizon and item, in a fixed order."""
    out = []
    for r in conn.execute(
        "SELECT b.origin_id, b.ticker, b.origin_date, b.horizon, b.period, b.period_end, "
        "b.item, b.error FROM baseline_errors b JOIN forecast_origins o "
        "ON o.origin_id = b.origin_id WHERE b.status = 'ok' AND o.status = 'ok' "
        "AND b.origin_date >= ? ORDER BY b.origin_id, b.item, b.horizon",
        (start.isoformat(),),
    ):
        if r["error"] is None or not math.isfinite(r["error"]):
            raise R.RangeError(f"stored miss of {r['origin_id']} is not finite")
        out.append(dict(r))
    return out


def label(
    rows: list[dict],
    h1: list[ST.H1Row],
    flags: dict[str, dict],
    ends: dict[str, date | None],
    scored_flags: dict[str, set],
) -> tuple[list[dict], Counter]:
    """Rows gain `b` and `signal`; rows with no correction or a flagged scored quarter are
    left out and counted by (ticker, item, reason)."""
    cache: dict = {}
    kept: list[dict] = []
    left: Counter[tuple[str, str, str]] = Counter()
    for r in rows:
        t, item = r["ticker"], r["item"]
        if (r["origin_id"], r["period"], item) in scored_flags.get(t, set()):
            left[(t, item, "scored_basis_change")] += 1
            continue
        key = (t, item, r["origin_date"])
        if key not in cache:
            h = history(h1, t, item, date.fromisoformat(r["origin_date"]), flags[t], ends[t])
            cache[key] = (h, correction(h), trigg(h.misses))
        h, b, sig = cache[key]
        if b is None:
            left[(t, item, h.ended_by)] += 1
            continue
        kept.append(r | {"b": b, "signal": sig})
    return kept, left


# -- the measures --------------------------------------------------------------------------------


def _abs(e, b):
    return np.abs(e - b), np.abs(e)


def _sq(e, b):
    return (e - b) ** 2, e**2


@dataclass(frozen=True)
class Frame:
    """Rows of one item resampled by the calendar quarter of the scored quarter's end."""

    keys: list
    idx: np.ndarray  # (draws, clusters)

    @classmethod
    def of(cls, rows: list[dict], draws: int = BOOTSTRAP_DRAWS, seed: int = BOOTSTRAP_SEED):
        keys = sorted({RR.calendar_quarter(r["period_end"]) for r in rows})
        rng = np.random.Generator(np.random.PCG64(seed))
        return cls(keys, rng.integers(0, max(len(keys), 1), (draws, len(keys))))

    def sums(self, rows: list[dict], *values) -> np.ndarray:
        """(len(values), clusters): each value summed per cluster."""
        ix = {k: i for i, k in enumerate(self.keys)}
        out = np.zeros((len(values), len(self.keys)))
        for r in rows:
            k = ix[RR.calendar_quarter(r["period_end"])]
            for j, v in enumerate(values):
                out[j, k] += v(r)
        return out


def skill_point(rows: list[dict], loss=_abs, b_key: str = "b") -> float | None:
    if not rows:
        return None
    e = np.array([r["error"] for r in rows])
    b = np.array([r[b_key] for r in rows])
    num, den = loss(e, b)
    if den.sum() == 0:
        return None
    s = 1 - num.sum() / den.sum()
    return float(1 - math.sqrt(1 - s)) if loss is _sq else float(s)


def skill_draws(f: Frame, rows: list[dict], loss=_abs, b_key: str = "b") -> np.ndarray:
    if not rows or not f.keys:
        return np.full(len(f.idx), np.nan)
    num = lambda r: float(loss(np.array(r["error"]), np.array(r[b_key]))[0])  # noqa: E731
    den = lambda r: float(loss(np.array(r["error"]), np.array(r[b_key]))[1])  # noqa: E731
    s = f.sums(rows, num, den)
    n, d = s[0][f.idx].sum(axis=1), s[1][f.idx].sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = np.where(d > 0, 1 - n / np.where(d > 0, d, 1), np.nan)
    return 1 - np.sqrt(1 - out) if loss is _sq else out


def slope_point(rows: list[dict]) -> float | None:
    b = np.array([r["b"] for r in rows])
    if len(rows) < 2 or float(np.var(b)) == 0:
        return None
    e = np.array([r["error"] for r in rows])
    return float(np.cov(b, e, bias=True)[0, 1] / np.var(b))


def slope_draws(f: Frame, rows: list[dict]) -> np.ndarray:
    if len(rows) < 2 or not f.keys:
        return np.full(len(f.idx), np.nan)
    s = f.sums(rows, lambda r: 1.0, lambda r: r["b"], lambda r: r["error"],
               lambda r: r["b"] * r["b"], lambda r: r["b"] * r["error"])  # fmt: skip
    n, sb, se, sbb, sbe = (x[f.idx].sum(axis=1) for x in s)
    var = sbb - sb * sb / np.where(n > 0, n, 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(var > 1e-30, (sbe - sb * se / np.where(n > 0, n, 1)) / var, np.nan)


def interval(values: np.ndarray) -> list[float] | None:
    ok = values[~np.isnan(values)]
    if not len(ok):
        return None
    lo, hi = np.percentile(ok, [5, 95])
    return [float(lo), float(hi)]


def holds(point: float | None, iv: list[float] | None) -> bool:
    return point is not None and point > 0 and iv is not None and iv[0] > 0


def gated(rows: list[dict], alarm: float = TRIGG_ALARM) -> list[dict]:
    """Rows with `b_gated`: b when |signal| ≥ alarm, else 0."""
    return [r | {"b_gated": r["b"] if abs(r["signal"]) >= alarm else 0.0} for r in rows]


@dataclass(frozen=True)
class Measures:
    n_rows: int
    n_clusters: int
    skill: tuple  # (point, interval)
    rmse_skill: tuple
    slope: tuple
    gated_skill: tuple
    gate_share: float | None


def measures(
    rows: list[dict], draws: int = BOOTSTRAP_DRAWS, seed: int = BOOTSTRAP_SEED
) -> Measures:
    f = Frame.of(rows, draws, seed)
    g = gated(rows)
    return Measures(
        len(rows),
        len(f.keys),
        (skill_point(rows), interval(skill_draws(f, rows))),
        (skill_point(rows, _sq), interval(skill_draws(f, rows, _sq))),
        (slope_point(rows), interval(slope_draws(f, rows))),
        (skill_point(g, b_key="b_gated"), interval(skill_draws(f, g, b_key="b_gated"))),
        (sum(r["b_gated"] != 0 for r in g) / len(g)) if g else None,
    )


@dataclass(frozen=True)
class Verdict:
    helped: bool
    leave_one_out: dict  # ticker → skill without it
    company_mean: float | None  # the mean of per-company skills


def verdict(rows: list[dict], m: Measures) -> Verdict:
    tickers = sorted({r["ticker"] for r in rows})
    loo = {t: skill_point([r for r in rows if r["ticker"] != t]) for t in tickers}
    points = [skill_point([r for r in rows if r["ticker"] == t]) for t in tickers]
    own = [s for s in points if s is not None]
    every = bool(loo) and all(s is not None and s > 0 for s in loo.values())
    return Verdict(holds(*m.skill) and every, loo, sum(own) / len(own) if own else None)


# -- the real run --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Check:
    measured_to: date
    errors_sha256: str
    items: dict  # item → {"h1", "verdict", "horizons", "without_apple", "by_company"}
    left_out: dict  # item → {ticker → {reason → rows}}
    quarters: dict  # item → {ticker → distinct scored quarters at horizon 1}


def run_check(conn: sqlite3.Connection, draws: int = BOOTSTRAP_DRAWS) -> Check:
    from domains.evaluation import run_ranges as RN

    pairs = R.load_pairs(conn)
    cut = max(p.filed_at for p in pairs)
    h1 = ST.h1_rows(conn)
    tickers = sorted({r.ticker for r in h1})
    flags = {t: RN.basis_flag_dates(conn, t, cut) for t in tickers}
    scored_flags = {t: set(flags[t]) for t in tickers}
    ends = {t: ST.coverage_end(t) for t in tickers}
    rows, left = label(scored_rows(conn), h1, flags, ends, scored_flags)
    items, left_out, quarters = {}, {}, {}
    for item in ST.ITEMS:
        rs = [r for r in rows if r["item"] == item]
        one = [r for r in rs if r["horizon"] == JUDGED_HORIZON]
        m = measures(one, draws)
        items[item] = {
            "h1": m,
            "verdict": verdict(one, m),
            "horizons": {
                **{
                    str(h): measures([r for r in rs if r["horizon"] == h], draws)
                    for h in R.HORIZONS
                    if h != JUDGED_HORIZON
                },
                "all": measures(rs, draws),
            },  # fmt: skip
            "without_apple": measures(
                [r for r in one if r["ticker"] != LEFT_OUT_FOR_READING], draws
            ),  # fmt: skip
            "by_company": {
                t: measures([r for r in one if r["ticker"] == t], draws)
                for t in sorted({r["ticker"] for r in one})
            },  # fmt: skip
        }
        by_t: dict = defaultdict(Counter)
        for (t, it, why), n in left.items():
            if it == item:
                by_t[t][why] += n
        left_out[item] = {t: dict(sorted(c.items())) for t, c in sorted(by_t.items())}
        quarters[item] = {t: len({r["period"] for r in one if r["ticker"] == t})
                          for t in sorted({r["ticker"] for r in one})}  # fmt: skip
    return Check(cut, R.pairs_sha256(pairs), items, left_out, quarters)


# -- the report ----------------------------------------------------------------------------------


def _pct(x: float | None) -> str:
    return "–" if x is None else f"{100 * x:+.1f}%"


def _num(x: float | None) -> str:
    return "–" if x is None else f"{x:+.2f}"


def _iv(m: tuple, fmt) -> str:
    p, iv = m
    return f"{fmt(p)} [{fmt(iv[0])} to {fmt(iv[1])}]" if iv else fmt(p)


LEGEND = (
    "Rows left out: `history`, `gap`, `no_miss`, `basis_change` and `history_cut` say why the "
    "origin had no correction; `scored_basis_change` is a scored quarter on a change of basis, "
    "never read by b."
)
VERDICT = {True: "the correction would have helped", False: "not met"}

HEADER = (
    "| Rows | n | Clusters | Skill (MAE) | Skill (RMSE) | Slope of e on b | Gated skill "
    "| Gate fires |\n|---|---|---|---|---|---|---|---|"
)


def _row(name: str, m: Measures) -> str:
    share = "–" if m.gate_share is None else f"{100 * m.gate_share:.0f}%"
    return (
        f"| {name} | {m.n_rows} | {m.n_clusters} | {_iv(m.skill, _pct)} "
        f"| {_iv(m.rmse_skill, _pct)} | {_iv(m.slope, _num)} | {_iv(m.gated_skill, _pct)} "
        f"| {share} |"
    )


def render(c: Check) -> str:
    lines = [
        "# Would correcting the forecast's recent one-way misses have helped? "
        "(backlog #799 item 1)",
        "",
        f"Misses filed to {c.measured_to}; errors sha256 `{c.errors_sha256[:12]}`. b = the mean of "
        f"the newest {WINDOW} consecutive quarter-1 misses reported by the origin's date; skill = "
        "1 − Σ|e − b| / Σ|e|. 90% intervals from a cluster bootstrap by calendar quarter "
        f"({BOOTSTRAP_DRAWS:,} draws); read them as a guide (Cameron, Gelbach & Miller 2008). "
        f"Trigg's signal at α {TRIGG_ALPHA}, alarm |signal| ≥ {TRIGG_ALARM}.",
    ]
    for item, x in c.items.items():
        v = x["verdict"]
        lines += [
            "",
            f"## {item}",
            "",
            f"**Verdict (horizon 1): {VERDICT[v.helped]}.** "
            f"Mean of per-company skills {_pct(v.company_mean)}. Skill with each company left out: "
            + ", ".join(f"{t} {_pct(s)}" for t, s in v.leave_one_out.items())
            + ".",
            "",
            HEADER,
            _row("horizon 1 (judged)", x["h1"]),
        ]
        for h, m in x["horizons"].items():
            lines.append(_row(f"horizon {h}" if h != "all" else "all horizons", m))
        lines.append(_row(f"horizon 1 without {LEFT_OUT_FOR_READING}", x["without_apple"]))
        for t, m in x["by_company"].items():
            lines.append(_row(f"{t} (horizon 1)", m))
        lines += ["", LEGEND,
                  "", "| Company | Scored quarters (horizon 1) | Rows left out, by reason |",
                  "|---|---|---|"]  # fmt: skip
        for t in sorted(set(c.quarters[item]) | set(c.left_out[item])):
            why = ", ".join(f"{k} {n}" for k, n in c.left_out[item].get(t, {}).items()) or "none"
            lines.append(f"| {t} | {c.quarters[item].get(t, 0)} | {why} |")
    return "\n".join(lines) + "\n"
