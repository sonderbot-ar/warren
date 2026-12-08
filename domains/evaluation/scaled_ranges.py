"""Ranges from pooled misses scaled to each company (backlog #125), measured on M9's rolling test.

M9's pooled range applies every company's past misses, as they are, to any company's forecast.
Here each known miss is moved from its own company's scale to the target company's: the scale of
a company on date D at horizon h is the median absolute miss of its own pairs known on D, floored,
and each pair's miss becomes e · (s_target / s_company). The pool lends the shape, the company
keeps its size. Nothing is stored: the scaled rows are built in memory and compared with a stored
build's pooled rows on the quarters where both exist. The rule and the verdict are fixed in
docs/designs/backlog-125-scaled-ranges.md before any result.
"""

import sqlite3
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from domains.analysis import financial_math as fm
from domains.analysis.montecarlo import DEFAULT_SAMPLES
from domains.evaluation import ranges as R
from domains.evaluation import ranges_report as RR
from domains.evaluation.backtest import BOOTSTRAP_DRAWS, BOOTSTRAP_SEED, interval_score

POOL = "scaled"
ITEMS = ("revenue", "ebit")
FLOOR = {"revenue": 0.01, "ebit": 0.005}  # log points of revenue; margin points of EBIT
MIN_OWN_PAIRS = 12  # M9's `own` minimum
MIN_OWN_QUARTERS = 8  # distinct quarters behind the scale (about three origins per quarter)
MIN_POOL = R.MIN_ERRORS["pooled"]  # rescaled pairs needed for a range, as M9's pooled
Z_TAIL = 3.0  # a rescaled pair more than three of its company's typical misses out
VERDICT_ORDER = ("met for every company", "met on average", "inconclusive")  # then any fail


@dataclass(frozen=True)
class Scale:
    """A company's typical miss at one date and horizon, for one item."""

    value: float  # after the floor
    raw: float  # the median absolute miss itself
    n_pairs: int
    n_quarters: int

    @property
    def floored(self) -> bool:
        return self.raw < self.value


def company_scale(own: list[R.ErrorPair], item: str) -> Scale | None:
    """The median absolute miss of a company's own known pairs at one horizon, floored; None
    below MIN_OWN_PAIRS pairs or MIN_OWN_QUARTERS distinct quarters."""
    quarters = len({p.period for p in own})
    if len(own) < MIN_OWN_PAIRS or quarters < MIN_OWN_QUARTERS:
        return None
    raw = statistics.median(abs(getattr(p, item)) for p in own)
    return Scale(max(raw, FLOOR[item]), raw, len(own), quarters)


def scales(known_h: list[R.ErrorPair]) -> dict[str, dict[str, Scale | None]]:
    """Every company's scale per item, from the pairs known at one date and horizon."""
    by_ticker: dict[str, list[R.ErrorPair]] = defaultdict(list)
    for p in known_h:
        by_ticker[p.ticker].append(p)
    return {t: {i: company_scale(ps, i) for i in ITEMS} for t, ps in by_ticker.items()}


def _has_scale(s: dict[str, Scale | None] | None) -> bool:
    return s is not None and all(s[i] is not None for i in ITEMS)


@dataclass
class ScaledRange:
    horizon: int
    range: R.Range
    target: dict[str, Scale] | None
    left_out: int  # known pairs whose company has no scale
    tail: dict[str, list[int]] = field(default_factory=dict)  # ticker -> [pairs, |z| > Z_TAIL]


def rescaled(
    known_h: list[R.ErrorPair], ticker: str
) -> tuple[list[tuple[float, float]], dict[str, Scale] | None, int, dict[str, list[int]]]:
    """The known pairs moved to `ticker`'s scale, in M9's pool order: (revenue, EBIT) misses,
    the target's scales (None when it has none), the pairs left out, and the tail counts."""
    sc = scales(known_h)
    target = sc.get(ticker)
    if not _has_scale(target):
        return [], None, 0, {}
    out, left_out, tail = [], 0, defaultdict(lambda: [0, 0])
    for p in known_h:
        own = sc[p.ticker]
        if not _has_scale(own):
            left_out += 1
            continue
        out.append(tuple(
            fm.rescale_error(getattr(p, i), own[i].value, target[i].value) for i in ITEMS
        ))  # fmt: skip
        z = max(abs(getattr(p, i)) / own[i].value for i in ITEMS)
        tail[p.ticker][0] += 1
        tail[p.ticker][1] += z > Z_TAIL
    return out, target, left_out, dict(tail)


def scaled_ranges(
    samples: dict[int, tuple[np.ndarray, np.ndarray]],
    pairs: list[R.ErrorPair],
    on: date,
    ticker: str,
    seed: int,
    n: int = DEFAULT_SAMPLES,
) -> dict[int, ScaledRange]:
    """M9's `ranges` with the pooled misses rescaled to `ticker`: one generator, horizons in
    order, revenue and EBIT sharing an index; a horizon with no range draws nothing."""
    rng = np.random.Generator(np.random.PCG64(seed))
    out = {}
    for h in sorted(samples):
        known_h = R.known(pairs, on, h, "pooled", ticker)
        moved, target, left_out, tail = rescaled(known_h, ticker)
        quarters = len({(p.ticker, p.period) for p in known_h})
        if target is None or len(moved) < MIN_POOL:
            out[h] = ScaledRange(h, R.Range(h, len(moved), quarters, None, None), target,
                                 left_out, tail)  # fmt: skip
            continue
        idx = rng.integers(0, len(moved), n)
        e_rev = np.array([m[0] for m in moved])[idx]
        e_ebit = np.array([m[1] for m in moved])[idx]
        rev_s, ebit_s = samples[h]
        revenue = fm.apply_revenue_error(np.asarray(rev_s, dtype=float), e_rev)
        ebit = fm.apply_margin_error(np.asarray(ebit_s, dtype=float), e_ebit, revenue)
        q = [R.draw_percentiles(x, idx, len(moved)) for x in (revenue, ebit)]
        out[h] = ScaledRange(h, R.Range(h, len(moved), quarters, q[0], q[1]), target, left_out,
                             tail)  # fmt: skip
    return out


def subject_rows(subject: R.Subject, pairs: list[R.ErrorPair], n: int = DEFAULT_SAMPLES):
    """A subject's baseline rows under the scaled pool, in the shape of `range_results` rows,
    each with its target scales, pairs left out and tail counts beside it."""
    samples = R.baseline_samples(subject, n)
    seed = R.range_seed(f"{subject.subject_id}:baseline", POOL)
    rows = []
    for h, sr in sorted(
        scaled_ranges(samples, pairs, subject.as_of, subject.ticker, seed, n).items()
    ):
        q = subject.quarters[h]
        for item, band in (("revenue", sr.range.revenue), ("ebit", sr.range.ebit)):
            a = q[item]
            status = "no_history" if band is None else ("ok" if a["status"] == "ok" else "missing")
            rows.append({
                "subject_kind": subject.kind, "subject_id": subject.subject_id,
                "origin_ticker": subject.ticker, "as_of": subject.as_of.isoformat(),
                "variant": "baseline", "pool": POOL, "item": item, "period": q["period"],
                "period_end": q["period_end"], "horizon": h, "forecast": a["forecast"],
                "n_errors": sr.range.n_errors, "n_quarters": sr.range.n_quarters,
                "p10": band[0] if band else None, "p50": band[1] if band else None,
                "p90": band[2] if band else None,
                "actual": a["actual"] if a["status"] == "ok" else None,
                "actual_revenue": a["actual_revenue"] if a["status"] == "ok" else None,
                "status": status, "scale": sr.target[item] if sr.target else None,
                "left_out": sr.left_out, "tail": sr.tail,
            })  # fmt: skip
    return rows


# -- the comparison ---------------------------------------------------------------------------


def _key(r: dict) -> tuple:
    return (r["subject_id"], r["item"], r["horizon"])


def common(pooled: list[dict], scaled: list[dict]) -> tuple[list[dict], list[dict]]:
    """The rows of both on the quarters where both have a range and the actual is reported,
    in one order."""
    s_by = {_key(r): r for r in RR.scored(scaled)}
    p_by = {_key(r): r for r in RR.scored(pooled)}
    keys = sorted(set(s_by) & set(p_by))
    return [p_by[k] for k in keys], [s_by[k] for k in keys]


def score(r: dict) -> float:
    return interval_score(r["p10"], r["p90"], r["actual"], r["actual_revenue"])


def verdict_rank(v: str) -> int:
    """Lower is better; every fail and "no data" rank equal last."""
    return VERDICT_ORDER.index(v) if v in VERDICT_ORDER else len(VERDICT_ORDER)


def companies_in_band(rows: list[dict]) -> int:
    lo, hi = RR.COMPANY_BAND
    return sum(
        c.share is not None and lo <= c.share <= hi
        for c in (RR.cover(g) for g in RR.group(rows, RR._ticker).values())
    )


@dataclass(frozen=True)
class ItemResult:
    item: str
    quarters: int
    verdict: dict[str, str]  # pool -> verdict
    in_band: dict[str, int]  # pool -> companies inside 65–95%
    mean_score: dict[str, float | None]  # pool -> mean interval score


def item_result(item: str, pooled: list[dict], scaled: list[dict]) -> ItemResult:
    """M9's verdict, companies in band and mean interval score of both, on their common rows."""
    p, s = common(
        [r for r in pooled if r["item"] == item], [r for r in scaled if r["item"] == item]
    )
    verdicts, in_band, means = {}, {}, {}
    for name, rs in (("pooled", p), (POOL, s)):
        companies = {t: RR.cover(g) for t, g in RR.group(rs, RR._ticker).items()}
        verdicts[name] = RR.verdict(RR.cover(rs), RR.cluster_bootstrap(rs), companies)
        in_band[name] = companies_in_band(rs)
        means[name] = statistics.fmean(score(r) for r in rs) if rs else None
    return ItemResult(item, len(p), verdicts, in_band, means)


def better(results: list[ItemResult]) -> bool:
    """The design doc's rule: on each item, a verdict at least as good, at least as many
    companies in band and a lower mean interval score; and strictly more companies in band on at
    least one item."""
    for x in results:
        if verdict_rank(x.verdict[POOL]) > verdict_rank(x.verdict["pooled"]):
            return False
        if x.in_band[POOL] < x.in_band["pooled"]:
            return False
        if x.mean_score[POOL] is None or x.mean_score["pooled"] is None:
            return False
        if not x.mean_score[POOL] < x.mean_score["pooled"]:
            return False
    return any(x.in_band[POOL] > x.in_band["pooled"] for x in results)


def score_difference_interval(
    pooled: list[dict], scaled: list[dict], draws: int = BOOTSTRAP_DRAWS, seed: int = BOOTSTRAP_SEED
) -> tuple[float, float] | None:
    """90% cluster bootstrap interval of mean(scaled score − pooled score) on common rows,
    resampling calendar quarters of the actual (M9's clusters). Negative favours scaled."""
    p, s = common(pooled, scaled)
    clusters: dict[tuple[int, int], list[float]] = defaultdict(list)
    for a, b in zip(p, s, strict=True):
        clusters[RR.calendar_quarter(a["period_end"])].append(score(b) - score(a))
    if not clusters:
        return None
    cs = [clusters[k] for k in sorted(clusters)]
    total = np.array([sum(c) for c in cs])
    size = np.array([len(c) for c in cs], dtype=float)
    rng = np.random.Generator(np.random.PCG64(seed))
    idx = rng.integers(0, len(cs), (draws, len(cs)))
    lo, hi = np.percentile(total[idx].sum(axis=1) / size[idx].sum(axis=1), [5, 95])
    return float(lo), float(hi)


def scaled_rolling_rows(conn: sqlite3.Connection, build_id: str, n: int = DEFAULT_SAMPLES):
    """The scaled rows of the rolling test's origins, from the pairs the build used."""
    build = conn.execute("SELECT * FROM range_builds WHERE build_id = ?", (build_id,)).fetchone()
    if build is None:
        raise R.RangeError(f"no range build {build_id!r}")
    pairs = R.pairs_as_of(conn, date.fromisoformat(build["actuals_as_of"]))
    if R.pairs_sha256(pairs) != build["errors_sha256"]:
        raise R.RangeError(f"the stored misses differ from the ones build {build_id} used")
    rows = []
    for s in R.origin_subjects(conn):
        if s.as_of >= R.ROLLING_FROM:
            rows += subject_rows(s, pairs, n)
    return rows


def latest_build(conn: sqlite3.Connection) -> str:
    row = conn.execute(
        "SELECT build_id FROM range_builds ORDER BY actuals_as_of DESC, build_id DESC LIMIT 1"
    ).fetchone()
    if row is None:
        raise R.RangeError("no range build is stored")
    return row["build_id"]


# -- report -----------------------------------------------------------------------------------


def _pct(x) -> str:
    return RR._pct(x)


def _num(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.4f}"


def render(conn: sqlite3.Connection, build_id: str, scaled: list[dict]) -> str:
    pooled_all = RR.rolling(RR.load_results(conn, build_id), "pooled")
    results = [item_result(i, pooled_all, scaled) for i in ITEMS]
    lines = [
        f"# Ranges scaled to each company: rolling test on build {build_id}",
        "",
        "Design: `docs/designs/backlog-125-scaled-ranges.md`. Each known miss is moved from its "
        "own company's typical miss to the target company's; M9's pooled range uses the misses "
        "as they are. Both are compared on the quarters where both have a range.",
        "",
        "## Verdict",
        "",
        "| Item | Common quarters | Verdict, pooled | Verdict, scaled | Companies in 65–95%, "
        "pooled | ... scaled | Mean interval score, pooled | ... scaled | Score difference, "
        "90% interval |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for x in results:
        iv = score_difference_interval(
            [r for r in pooled_all if r["item"] == x.item],
            [r for r in scaled if r["item"] == x.item],
        )
        lines.append(
            f"| {x.item} | {x.quarters} | {x.verdict['pooled']} | {x.verdict[POOL]} "
            f"| {x.in_band['pooled']} | {x.in_band[POOL]} | {_num(x.mean_score['pooled'])} "
            f"| {_num(x.mean_score[POOL])} | "
            + ("n/a" if iv is None else f"{iv[0]:+.4f} to {iv[1]:+.4f}")
            + " |"
        )
    lines += ["", "Coverage on the common quarters:", "", RR.HEAD]
    for item in ITEMS:
        p, sc = common(
            [r for r in pooled_all if r["item"] == item], [r for r in scaled if r["item"] == item]
        )
        lines += [RR._cover_line(f"{item}, pooled", p), RR._cover_line(f"{item}, scaled", sc)]
    lines += [
        "",
        "**Scaled range better by the rule fixed in advance: "
        + ("yes" if better(results) else "no")
        + ".**",
        "",
    ]
    for item in ITEMS:
        p_rows = [r for r in pooled_all if r["item"] == item]
        s_rows = [r for r in scaled if r["item"] == item]
        p, s = common(p_rows, s_rows)
        lines += [
            f"## {item}: by company, on common quarters",
            "",
            "| Company | Quarters | Coverage, pooled | Coverage, scaled | Mean score, pooled "
            "| Mean score, scaled | Median width, pooled | Median width, scaled |",
            "|---|---|---|---|---|---|---|---|",
        ]
        pg, sg = RR.group(p, RR._ticker), RR.group(s, RR._ticker)
        for t in sorted(pg):
            a, b = pg[t], sg[t]
            lines.append(
                f"| {t} | {len(a)} | {_pct(RR.cover(a).share)} | {_pct(RR.cover(b).share)} "
                f"| {_num(statistics.fmean(map(score, a)))} "
                f"| {_num(statistics.fmean(map(score, b)))} "
                f"| {_num(_median_width(a))} | {_num(_median_width(b))} |"
            )
        allp = RR.cover(p_rows)
        no_scaled = sum(r["status"] == "no_history" for r in s_rows)
        lines += [
            "",
            f"Pooled on all its rolling quarters: {allp.n} quarters, coverage {_pct(allp.share)}. "
            f"Quarters with no scaled range: {no_scaled}.",
            "",
        ]
    lines += _diagnostics(scaled)
    return "\n".join(lines) + "\n"


def _median_width(rows: list[dict]) -> float | None:
    """Median (p90 − p10) divided by actual revenue (so EBIT is in margin points)."""
    ws = [(r["p90"] - r["p10"]) / abs(r["actual_revenue"]) for r in rows if r["actual_revenue"]]
    return statistics.median(ws) if ws else None


def _diagnostics(scaled: list[dict]) -> list[str]:
    floored: dict[tuple, list[int]] = defaultdict(lambda: [0, 0])
    tail: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    left_out = 0
    for r in scaled:
        sc = r["scale"]
        if sc is not None:
            c = floored[(r["origin_ticker"], r["horizon"], r["item"])]
            c[0] += 1
            c[1] += sc.floored
        if r["item"] == "revenue":
            left_out += r["left_out"]
            for t, (n, z) in r["tail"].items():
                tail[t][0] += n
                tail[t][1] += z
    lines = [
        "## Information only",
        "",
        "How often a floor set the target's scale (rows with a scale), and each company's share of "
        f"rescaled pairs more than {Z_TAIL:g} typical misses out (either item), over every pool "
        f"built. Pairs left out because their company had no scale yet: {left_out}.",
        "",
        "| Company | Revenue floor binds | EBIT floor binds | Pairs beyond 3 typical misses |",
        "|---|---|---|---|",
    ]
    for t in sorted({k[0] for k in floored} | set(tail)):
        fr = [sum(floored[(t, h, "revenue")][j] for h in R.HORIZONS) for j in (0, 1)]
        fe = [sum(floored[(t, h, "ebit")][j] for h in R.HORIZONS) for j in (0, 1)]
        tl = tail[t]
        lines.append(
            f"| {t} | {fr[1]} of {fr[0]} | {fe[1]} of {fe[0]} "
            f"| {_pct(tl[1] / tl[0] if tl[0] else None)} |"
        )
    lines += ["", "By horizon (rows where a floor set the scale, of rows with a scale):", "",
              "| Company | Item | h1 | h2 | h3 | h4 |", "|---|---|---|---|---|---|"]  # fmt: skip
    for t in sorted({k[0] for k in floored}):
        for item in ITEMS:
            cells = [floored[(t, h, item)] for h in R.HORIZONS]
            if any(c[1] for c in cells):
                lines.append(
                    f"| {t} | {item} | " + " | ".join(f"{c[1]} of {c[0]}" for c in cells) + " |"
                )
    return lines + [""]
