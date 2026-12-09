"""Why the scaled range covers better during a streak (backlog #799 item 2).

Information only: nothing is stored and no rule, range or note changes. On v0.10.118's test
rows, each scaled row paired with its origin's pooled row:

- Q1: is the scaled band wider (against the pooled one) while a streak is on?
- Q2: does the pooled band share the streak's coverage gain? G = D_pooled − D_scaled.
- Q3: does the scaled range miss most in a run's first quarters (the scored quarter's own
  run position, early 1–3 against late 4 or more)?

Every difference is within companies and signed so that the reason predicts a positive value.
Intervals: one cluster bootstrap by calendar quarter, paired across every measure.
Design: docs/designs/backlog-799-streak-why.md.
"""

import math
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date

import numpy as np

from domains.evaluation import ranges as R
from domains.evaluation import ranges_report as RR
from domains.evaluation import streak as ST
from domains.evaluation.backtest import BOOTSTRAP_DRAWS, BOOTSTRAP_SEED

POOLED = "pooled"
EARLY = range(1, ST.MIN_QUARTERS)  # k 1–3: a run that is not yet a streak
LEFT_OUT_FOR_READING = ST.LEFT_OUT_FOR_READING


class PairingError(ValueError):
    """A scaled row with no pooled partner, or a band of zero width."""


# -- rows ---------------------------------------------------------------------------------------


def pair(scaled: list[dict], pooled: list[dict]) -> list[dict]:
    """Each scaled row with its own subject's pooled row (same horizon and item): the row gains
    `pooled_p10`, `pooled_p90`, `pooled_inside` and `w`, the log ratio of the two widths."""
    by = {(r["subject_id"], r["horizon"], r["item"]): r for r in pooled}
    out = []
    for r in scaled:
        key = (r["subject_id"], r["horizon"], r["item"])
        p = by.get(key)
        if p is None:
            raise PairingError(f"no pooled row for scaled row {key}")
        ws, wp = r["p90"] - r["p10"], p["p90"] - p["p10"]
        if ws <= 0 or wp <= 0:
            raise PairingError(f"a band of zero width at {key}")
        w = 0.0 if r.get("fallback") else math.log(ws / wp)
        out.append(r | {"pooled_p10": p["p10"], "pooled_p90": p["p90"],
                        "pooled_inside": p["p10"] <= p["actual"] <= p["p90"], "w": w})  # fmt: skip
    return out


def inside(r: dict) -> float:
    return float(RR.is_inside(r))


def pooled_inside(r: dict) -> float:
    return float(r["pooled_inside"])


def width(r: dict) -> float:
    return r["w"]


def run_position(
    h1: list[ST.H1Row], ticker: str, item: str, period: str, flags: dict, ends: date | None
) -> tuple[int | None, str]:
    """The number of same-sign quarter-1 misses ending at `period`, walked back from it on the
    day its own quarter-1 rows were filed (only flags public by then read). (None, reason) when
    the quarter has no filed quarter-1 row or is not the newest reported that day."""
    filed = [r.filed_at for r in h1 if r.ticker == ticker and r.item == item
             and r.period == period and r.filed_at is not None]  # fmt: skip
    if not filed:
        return None, "no_quarter_1_row"
    s = ST.streak(h1, ticker, item, max(filed), flags, ends)
    if s.last_period != period:
        return None, "not_newest"
    return s.n, s.ended_by


# -- within-company differences and their paired bootstrap ----------------------------------


@dataclass(frozen=True)
class Frame:
    """The calendar quarters and companies every measure of one item is resampled over."""

    keys: list
    tickers: list[str]
    idx: np.ndarray  # (draws, quarters): the resampled quarters, shared by every measure

    @classmethod
    def of(cls, rows: list[dict], draws: int = BOOTSTRAP_DRAWS, seed: int = BOOTSTRAP_SEED):
        keys = sorted({RR.calendar_quarter(r["period_end"]) for r in rows})
        rng = np.random.Generator(np.random.PCG64(seed))
        return cls(keys, sorted({r["ticker"] for r in rows}),
                   rng.integers(0, len(keys), (draws, len(keys))))  # fmt: skip

    def _sums(self, rows: list[dict], value) -> np.ndarray:
        k_ix = {k: i for i, k in enumerate(self.keys)}
        t_ix = {t: i for i, t in enumerate(self.tickers)}
        arr = np.zeros((2, len(self.keys), len(self.tickers)))  # value sum, count
        for r in rows:
            k, t = k_ix[RR.calendar_quarter(r["period_end"])], t_ix[r["ticker"]]
            arr[0, k, t] += value(r)
            arr[1, k, t] += 1
        return arr

    def draws(self, a: list[dict], b: list[dict], value, weight: str, idx=None) -> np.ndarray:
        """Σ_c n_c · (mean_a,c − mean_b,c) / Σ_c n_c over companies with rows in both groups,
        n_c the rows of the `weight` group ('a' or 'b'); one value per row of `idx` (nan when no
        company has both)."""
        idx = self.idx if idx is None else idx
        sa, sb = (
            self._sums(a, value)[:, idx, :].sum(axis=2),
            self._sums(b, value)[:, idx, :].sum(axis=2),
        )
        both = (sa[1] > 0) & (sb[1] > 0)
        with np.errstate(invalid="ignore", divide="ignore"):
            d = np.where(
                both, sa[0] / np.where(both, sa[1], 1) - sb[0] / np.where(both, sb[1], 1), 0
            )
        w = np.where(both, (sa if weight == "a" else sb)[1], 0.0)
        total = w.sum(axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(total > 0, (d * w).sum(axis=1) / np.where(total > 0, total, 1), np.nan)

    def point(self, a: list[dict], b: list[dict], value, weight: str) -> float | None:
        v = self.draws(a, b, value, weight, idx=np.arange(len(self.keys))[None, :])[0]
        return None if np.isnan(v) else float(v)


def interval(values: np.ndarray) -> list[float] | None:
    ok = values[~np.isnan(values)]
    if not len(ok):
        return None
    lo, hi = np.percentile(ok, [5, 95])
    return [float(lo), float(hi)]


def holds(point: float | None, iv: list[float] | None) -> bool:
    """The point and the interval's lower end are both above zero."""
    return point is not None and point > 0 and iv is not None and iv[0] > 0


@dataclass(frozen=True)
class Measures:
    """Q1–Q3 on one set of rows; each with its point and 90% interval."""

    n_rows: int
    n_clusters: int
    groups: dict  # name → {"n": rows, "fallback": rows that showed the pooled band}
    q1: tuple  # on − off of w
    d_scaled: tuple  # off − on, scaled coverage (v0.10.118's D)
    d_pooled: tuple  # off − on, pooled coverage
    gap: tuple  # G = D_pooled − D_scaled
    q3_scaled: tuple  # late − early, scaled coverage
    q3_pooled: tuple  # late − early, pooled coverage
    coverage: dict  # group → {"scaled": share, "pooled": share, "w": mean}
    explains: bool  # Q1 and G hold
    learns_late: bool  # Q3 (scaled) holds


def _mean(rows: list[dict], value) -> float | None:
    return sum(map(value, rows)) / len(rows) if rows else None


def measures(
    rows: list[dict], draws: int = BOOTSTRAP_DRAWS, seed: int = BOOTSTRAP_SEED
) -> Measures:
    """Rows carry `on` (the streak on the origin's date) and `k` (the scored quarter's run
    position, None when unknown)."""
    on = [r for r in rows if r["on"]]
    off = [r for r in rows if not r["on"]]
    early = [r for r in rows if r["k"] in EARLY]
    late = [r for r in rows if r["k"] is not None and r["k"] >= ST.MIN_QUARTERS]
    f = Frame.of(rows, draws, seed) if rows else Frame([], [], np.zeros((draws, 0), int))

    def both(a, b, value, weight):
        if not rows:
            return None, np.full(draws, np.nan)
        return f.point(a, b, value, weight), f.draws(a, b, value, weight)

    q1, q1d = both(on, off, width, "a")
    ds, dsd = both(off, on, inside, "b")
    dp, dpd = both(off, on, pooled_inside, "b")
    q3s, q3sd = both(late, early, inside, "b")
    q3p, q3pd = both(late, early, pooled_inside, "b")
    gap = None if ds is None or dp is None else dp - ds
    q1i, gi, q3i = interval(q1d), interval(dpd - dsd), interval(q3sd)
    groups = {}
    named = {"on": on, "off": off, "early": early, "late": late,
             "k_unknown_or_0": [r for r in rows if not r["k"]]}  # fmt: skip
    for name, rs in named.items():
        groups[name] = {"n": len(rs), "fallback": sum(bool(r.get("fallback")) for r in rs)}
    coverage = {name: {"scaled": _mean(rs, inside), "pooled": _mean(rs, pooled_inside),
                       "w": _mean(rs, width)} for name, rs in named.items()}  # fmt: skip
    return Measures(
        len(rows), len(f.keys), groups, (q1, q1i), (ds, interval(dsd)), (dp, interval(dpd)),
        (gap, gi), (q3s, q3i), (q3p, interval(q3pd)), coverage,
        holds(q1, q1i) and holds(gap, gi), holds(q3s, q3i),
    )  # fmt: skip


# -- the real run -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Why:
    measured_to: date
    errors_sha256: str
    items: dict  # item → {"all", "without_fallback", "without_apple", "horizon_1", "by_company"}
    origin_n: dict  # item → {group → {"n", "scaled", "pooled"}} by the origin's streak
    k_reasons: dict  # item → {reason → rows} for rows with no run position or k 0


def label(rows: list[dict], h1, flags, ends, cut: date) -> list[dict]:
    """Rows gain `on`, `n`, `ended_by` (the streak on the origin's date) and `k`, `k_reason`."""
    states: dict = {}
    positions: dict = {}
    out = []
    for r in rows:
        t, item = r["ticker"], r["item"]
        key = (t, item, r["as_of"])
        if key not in states:
            states[key] = ST.streak(h1, t, item, date.fromisoformat(r["as_of"]), flags[t], ends[t])
        pk = (t, item, r["period"])
        if pk not in positions:
            positions[pk] = run_position(h1, t, item, r["period"], flags[t], ends[t])
        s, (k, why) = states[key], positions[pk]
        out.append(r | {"on": s.on, "n": s.n, "ended_by": s.ended_by, "k": k, "k_reason": why})
    return out


def run_why(conn: sqlite3.Connection, n: int | None = None) -> Why:
    from domains.analysis.montecarlo import DEFAULT_SAMPLES
    from domains.evaluation import run_ranges as RN

    pairs = R.load_pairs(conn)
    cut = max(p.filed_at for p in pairs)
    rows = RN.scored_origin_rows(conn, cut, pairs, n or DEFAULT_SAMPLES, scaled=True)
    paired = pair([r for r in rows if r["pool"] == RN.SCALED],
                  [r for r in rows if r["pool"] == POOLED])  # fmt: skip
    h1 = ST.h1_rows(conn)
    tickers = sorted({r.ticker for r in h1})
    flags = {t: RN.basis_flag_dates(conn, t, cut) for t in tickers}
    ends = {t: ST.coverage_end(t) for t in tickers}
    labelled = label(paired, h1, flags, ends, cut)
    items, origin_n, k_reasons = {}, {}, {}
    for item in ST.ITEMS:
        rs = [r for r in labelled if r["item"] == item]
        by_company = {t: measures([r for r in rs if r["ticker"] == t], draws=200)
                      for t in sorted({r["ticker"] for r in rs})}  # fmt: skip
        items[item] = {
            "all": measures(rs),
            "without_fallback": measures([r for r in rs if not r.get("fallback")]),
            "without_apple": measures([r for r in rs if r["ticker"] != LEFT_OUT_FOR_READING]),
            "horizon_1": measures([r for r in rs if r["horizon"] == 1]),
            "by_company": by_company,
        }
        groups: dict[str, list] = defaultdict(list)
        for r in rs:
            g = "n ≥ 4" if r["on"] else ("n 1–3" if r["n"] else f"n = 0 ({r['ended_by']})")
            groups[g].append(r)
        origin_n[item] = {g: {"n": len(v), "scaled": _mean(v, inside),
                              "pooled": _mean(v, pooled_inside)}
                          for g, v in sorted(groups.items())}  # fmt: skip
        k_reasons[item] = dict(sorted(Counter(r["k_reason"] for r in rs if not r["k"]).items()))
    return Why(cut, R.pairs_sha256(pairs), items, origin_n, k_reasons)


# -- the report ---------------------------------------------------------------------------------


def _pts(x: float | None) -> str:
    return "–" if x is None else f"{100 * x:+.1f} pts"


def _pct(x: float | None) -> str:
    return "–" if x is None else f"{100 * x:.1f}%"


def _log(x: float | None) -> str:
    return "–" if x is None else f"{x:+.3f} (×{math.exp(x):.2f})"


def _iv(m: tuple, fmt) -> str:
    p, iv = m
    return f"{fmt(p)} [{fmt(iv[0])} to {fmt(iv[1])}]" if iv else fmt(p)


def _row(name: str, m: Measures) -> str:
    return (
        f"| {name} | {m.n_rows} | {m.n_clusters} | {_iv(m.q1, _log)} | {_iv(m.d_scaled, _pts)} "
        f"| {_iv(m.d_pooled, _pts)} | {_iv(m.gap, _pts)} | {_iv(m.q3_scaled, _pts)} "
        f"| {_iv(m.q3_pooled, _pts)} | {'yes' if m.explains else 'no'} "
        f"| {'yes' if m.learns_late else 'no'} |"
    )


HEADER = (
    "| Rows | n | Clusters | Q1 width on − off (log) | D scaled (off − on) | D pooled (off − on) "
    "| Q2 G = D pooled − D scaled | Q3 scaled (late − early) | Q3 pooled (late − early) "
    "| Scale explains | Learns late |\n|---|---|---|---|---|---|---|---|---|---|---|"
)


def render(w: Why) -> str:
    lines = [
        "# Why the scaled range covers better during a streak (backlog #799 item 2)",
        "",
        f"Misses filed to {w.measured_to}; errors sha256 `{w.errors_sha256[:12]}`. Rows: "
        "v0.10.118's streak-test rows, each scaled row paired with its origin's pooled row. "
        "Within-company differences; 90% intervals from one cluster bootstrap by calendar "
        f"quarter ({BOOTSTRAP_DRAWS:,} draws, paired across measures; per company 200 draws). "
        "Every difference is signed so the reason predicts a positive value. With about 20 "
        "clusters a percentile cluster bootstrap tends to be too narrow (Cameron, Gelbach & "
        "Miller 2008): read the intervals as a guide.",
    ]
    for item, x in w.items.items():
        m = x["all"]
        lines += ["", f"## {item}", "", HEADER]
        for name in ("all", "without_fallback", "without_apple", "horizon_1"):
            lines.append(_row(name, x[name]))
        for t, mt in x["by_company"].items():
            lines.append(_row(t, mt))
        lines += ["", "| Group | Rows | Fallback rows | Scaled coverage | Pooled coverage "
                  "| Mean log width |", "|---|---|---|---|---|---|"]  # fmt: skip
        for g, c in m.coverage.items():
            n = m.groups[g]
            lines.append(
                f"| {g} | {n['n']} | {n['fallback']} | {_pct(c['scaled'])} "
                f"| {_pct(c['pooled'])} | {_log(c['w'])} |"
            )
        lines += [
            "",
            "By the streak on the origin's date (reading only):",
            "",
            "| Group | Rows | Scaled coverage | Pooled coverage |",
            "|---|---|---|---|",
        ]
        for g, c in w.origin_n[item].items():
            lines.append(f"| {g} | {c['n']} | {_pct(c['scaled'])} | {_pct(c['pooled'])} |")
        lines += ["", "Rows with no run position or k 0, by reason: "
                  + (", ".join(f"{k} {v}" for k, v in w.k_reasons[item].items()) or "none")
                  + "."]  # fmt: skip
    return "\n".join(lines) + "\n"
