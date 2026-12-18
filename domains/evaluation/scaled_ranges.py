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
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import date
from typing import TypeGuard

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


def _has_scale(s: dict[str, Scale | None] | None) -> TypeGuard[dict[str, Scale]]:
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
    out: list[tuple[float, float]] = []
    left_out = 0
    tail: defaultdict[str, list[int]] = defaultdict(lambda: [0, 0])
    for p in known_h:
        own = sc[p.ticker]
        if not _has_scale(own):
            left_out += 1
            continue
        # rescale_error refuses a miss below the smallest normal float (#802); unreachable here:
        # stored misses are 2.7e-5 or more and both scales are floored (FLOOR).
        revenue, ebit = (fm.rescale_error(getattr(p, i), own[i].value, target[i].value)
                         for i in ITEMS)  # fmt: skip
        out.append((revenue, ebit))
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
        q = [R.p10_p50_p90(x, idx, len(moved)) for x in (revenue, ebit)]
        out[h] = ScaledRange(h, R.Range(h, len(moved), quarters, q[0], q[1]), target, left_out,
                             tail)  # fmt: skip
    return out


def subject_rows(
    subject: R.Subject, pairs: list[R.ErrorPair], n: int = DEFAULT_SAMPLES, pool: str = POOL
):
    """A subject's baseline rows under the scaled pool, in the shape of `range_results` rows,
    each with its target scales, pairs left out and tail counts beside it. `pool` names the rows
    and keys their seed (`scaled`, or `scaled_no_basis` for #785's line)."""
    samples = R.baseline_samples(subject, n)
    seed = R.range_seed(f"{subject.subject_id}:baseline", pool)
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
                "variant": "baseline", "pool": pool, "item": item, "period": q["period"],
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


def stored_rows(subject: R.Subject, pairs: list[R.ErrorPair], n: int = DEFAULT_SAMPLES):
    """The subject's scaled rows as `range_results` stores them (backlog #785 part 2c): the rows
    of `subject_rows` with the plain `scaled` pool, unchanged, plus `run_id` and `seed`, and the
    target's `Scale` flattened into the columns of `ranges.SCALE_COLUMNS` (no `tail`)."""
    seed = R.range_seed(f"{subject.subject_id}:baseline", POOL)
    out = []
    for r in subject_rows(subject, pairs, n, POOL):
        sc = r["scale"]
        row = {k: v for k, v in r.items() if k not in ("scale", "tail", "origin_ticker")}
        row |= {
            "run_id": subject.run_id, "seed": seed,
            "scale": sc.value if sc else None, "scale_raw": sc.raw if sc else None,
            "scale_pairs": sc.n_pairs if sc else None,
            "scale_quarters": sc.n_quarters if sc else None,
            "left_out": r["left_out"],
        }  # fmt: skip
        out.append(row)
    return out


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


def item_result(
    item: str, pooled: list[dict], scaled: list[dict], names: tuple[str, str] = ("pooled", POOL)
) -> ItemResult:
    """M9's verdict, companies in band and mean interval score of both, on their common rows,
    keyed by `names` (the first set of rows, then the second)."""
    p, s = common(
        [r for r in pooled if r["item"] == item], [r for r in scaled if r["item"] == item]
    )
    verdicts, in_band, means = {}, {}, {}
    for name, rs in ((names[0], p), (names[1], s)):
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
        mine, pooled = x.mean_score[POOL], x.mean_score["pooled"]
        if mine is None or pooled is None:
            return False
        if not mine < pooled:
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


def scaled_rolling_rows(
    conn: sqlite3.Connection,
    build_id: str,
    n: int = DEFAULT_SAMPLES,
    drop: Collection[tuple[str, str]] | None = None,
    pool: str = POOL,
):
    """The scaled rows of the rolling test's origins, from the pairs the build used; pairs whose
    (origin, period) is in `drop` leave the scale and the pool (#785, the line without changes
    of basis)."""
    build = conn.execute("SELECT * FROM range_builds WHERE build_id = ?", (build_id,)).fetchone()
    if build is None:
        raise R.RangeError(f"no range build {build_id!r}")
    pairs = R.pairs_as_of(conn, date.fromisoformat(build["actuals_as_of"]))
    if R.pairs_sha256(pairs) != build["errors_sha256"]:
        raise R.RangeError(f"the stored misses differ from the ones build {build_id} used")
    pairs = without(pairs, drop or ())
    rows = []
    for s in R.origin_subjects(conn):
        if s.as_of >= R.ROLLING_FROM:
            rows += subject_rows(s, pairs, n, pool)
    return rows


def without(pairs: list[R.ErrorPair], drop: Collection[tuple[str, str]]) -> list[R.ErrorPair]:
    """The pairs, in order, less those whose (origin, period) is in `drop`: a flagged quarter
    takes the pair out for both items, so revenue and EBIT keep one draw index."""
    return [p for p in pairs if (p.origin_id, p.period) not in drop]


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


def stored_match(conn: sqlite3.Connection, build_id: str, scaled: list[dict]) -> str | None:
    """Whether the build's stored scaled rows (#785 part 2c) are the ones computed here: same keys
    on the rolling test's origins, p10/p50/p90 to the cent. None for a build without the pool."""
    build = conn.execute(
        "SELECT notes FROM range_builds WHERE build_id = ?", (build_id,)
    ).fetchone()
    if build is None or POOL not in R.build_pools(build["notes"]):
        return None
    key = ("subject_id", "item", "period")
    stored = {
        tuple(r[k] for k in key): r for r in RR.rolling(RR.load_results(conn, build_id), POOL)
    }
    now = {tuple(r[k] for k in key): r for r in scaled if r["pool"] == POOL}
    equal = set(stored) == set(now) and all(
        not R._differs(stored[k][c], now[k][c], R.MONEY) for k in now for c in ("p10", "p50", "p90")
    )
    return f"Stored scaled rows on this test: {len(stored)}; equal to the ones computed here: " + (
        "yes." if equal else "**no**: run `ranges reproduce` on the build."
    )


def render(
    conn: sqlite3.Connection,
    build_id: str,
    scaled: list[dict],
    no_basis: list[dict] | None = None,
    drop: dict[tuple[str, str], str] | None = None,
) -> str:
    """The report; with `no_basis` (and its `drop`), #785's line without changes of basis."""
    pooled_all = RR.rolling(RR.load_results(conn, build_id), "pooled")
    results = [item_result(i, pooled_all, scaled) for i in ITEMS]
    lines = [
        f"# Ranges scaled to each company: rolling test on build {build_id}",
        "",
        "Design: `docs/designs/backlog-125-scaled-ranges.md`. Each known miss is moved from its "
        "own company's typical miss to the target company's; M9's pooled range uses the misses "
        "as they are. Both are compared on the quarters where both have a range.",
        "",
        *([m, ""] if (m := stored_match(conn, build_id, scaled)) else []),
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
    scaled_common = []
    for item in ITEMS:
        scaled_common += common(
            [r for r in pooled_all if r["item"] == item], [r for r in scaled if r["item"] == item]
        )[1]
    lines += miss_section(scaled_common)
    if no_basis is not None:
        lines += basis_section(scaled, no_basis, drop or {})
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


# -- where a company's scaled range misses (#785 item 1) ----------------------------------------

NO_BASIS = "scaled_no_basis"
NARROW = RR.COMPANY_BAND[0]  # below this, a company-item gets the horizon and quarter tables
ONE_SIDED_MIN_QUARTERS = 3
ONE_SIDED_SHARE = 0.75  # of a year's quarters with mean z of one sign
ONE_SIDED_BIAS = 1.0
TOO_SMALL_SPREAD = 1.5


def standardised(r: dict) -> float | None:
    """The row's own miss over the target's floored scale on the forecast date (the
    standardised residual); None without a scale or a reported actual."""
    if r["status"] != "ok" or r["scale"] is None:
        return None
    if r["item"] == "revenue":
        e = fm.log_ratio(r["actual"], r["forecast"])
    else:
        e = fm.margin_error(r["actual"], r["forecast"], r["actual_revenue"])
    return e / r["scale"].value


@dataclass(frozen=True)
class Profile:
    """How a group of scored rows sat against their scaled ranges."""

    rows: int
    quarters: int
    inside: int
    below: int
    above: int
    bias: float  # median z
    spread: float  # median |z − median z|
    positive_quarters: float  # share of distinct quarters whose mean z is above 0

    @property
    def coverage(self) -> float:
        return self.inside / self.rows

    @property
    def one_sided(self) -> bool:
        side = max(self.positive_quarters, 1 - self.positive_quarters)
        return (
            self.quarters >= ONE_SIDED_MIN_QUARTERS
            and side >= ONE_SIDED_SHARE
            and abs(self.bias) > ONE_SIDED_BIAS
        )

    @property
    def too_small(self) -> bool:
        return self.quarters >= ONE_SIDED_MIN_QUARTERS and self.spread > TOO_SMALL_SPREAD


def _quarter(r: dict) -> tuple[str, str]:
    return (r["origin_ticker"], r["period"])


def profile(rows: list[dict]) -> Profile | None:
    """Rows, distinct quarters, inside, below, above, bias, spread and the share of quarters
    leaning up, over the rows with a range, an actual and a scale; None when there are none."""
    rs = [(r, z) for r in RR.scored(rows) if (z := standardised(r)) is not None]
    if not rs:
        return None
    zs = [z for _, z in rs]
    by_q: dict[tuple, list[float]] = defaultdict(list)
    for r, z in rs:
        by_q[_quarter(r)].append(z)
    c = RR.cover([r for r, _ in rs])
    bias = statistics.median(zs)
    return Profile(
        len(rs), len(by_q), c.inside, c.below, c.above, bias,
        statistics.median(abs(z - bias) for z in zs),
        sum(statistics.fmean(v) > 0 for v in by_q.values()) / len(by_q),
    )  # fmt: skip


def _year(r: dict) -> str:
    return r["period_end"][:4]


def _horizon(r: dict) -> str:
    return f"h{r['horizon']}"


def _fiscal_quarter(r: dict) -> str:
    return r["period"][-2:]


def profiles(rows: list[dict], key) -> dict[str, Profile]:
    """`profile` per group of `key`, groups in order, empty groups left out."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[key(r)].append(r)
    out = {k: profile(v) for k, v in sorted(groups.items())}
    return {k: v for k, v in out.items() if v is not None}


def reading(by_year: dict[str, Profile]) -> str:
    """The years that are one-sided or whose misses outgrew the scale, and how many of the
    company's rows outside the range they hold."""
    marked = {y: p for y, p in by_year.items() if p.one_sided or p.too_small}
    outside = sum(p.below + p.above for p in by_year.values())
    if not marked:
        return "no year is one-sided or outgrew its scale"
    parts = []
    for y, p in marked.items():
        why = []
        if p.one_sided:
            why.append("one-sided, " + ("above" if p.bias > 0 else "below"))
        if p.too_small:
            why.append("misses outgrew the scale")
        parts.append(f"{y} ({'; '.join(why)})")
    held = sum(p.below + p.above for p in marked.values())
    if not outside:
        return f"{', '.join(parts)}, but no row is outside the range"
    return f"{', '.join(parts)}: {held} of its {outside} rows outside the range"


PROFILE_HEAD = [
    "| Group | Rows | Quarters | Coverage | Below p10 | Above p90 | Bias (median z) "
    "| Spread | Quarters leaning up |",
    "|---|---|---|---|---|---|---|---|---|",
]


def _profile_line(name: str, p: Profile) -> str:
    return (
        f"| {name} | {p.rows} | {p.quarters} | {_pct(p.coverage)} | {p.below} | {p.above} "
        f"| {p.bias:+.2f} | {p.spread:.2f} | {_pct(p.positive_quarters)} |"
    )


def miss_section(scaled_common: list[dict]) -> list[str]:
    """The report's section on where each company's scaled range misses, on common rows."""
    lines = [
        "## Where the scaled range misses",
        "",
        "z is each quarter's own miss over the company's typical miss on the forecast date "
        "(after its floor). Bias is the median z; spread is the median distance of z from it "
        "(1 means the scale matched what followed). A year is one-sided when at least "
        f"{ONE_SIDED_SHARE:.0%} of its quarters (at least {ONE_SIDED_MIN_QUARTERS}) lean one way "
        f"and |bias| > {ONE_SIDED_BIAS:g}; its misses outgrew the scale when spread > "
        f"{TOO_SMALL_SPREAD:g}. These describe; they decide nothing.",
        "",
    ]
    for item in ITEMS:
        rows = [r for r in scaled_common if r["item"] == item]
        by_t = RR.group(rows, RR._ticker)
        lines += [f"### {item}: by year", "", *PROFILE_HEAD]
        readings = []
        for t in sorted(by_t):
            by_year = profiles(by_t[t], _year)
            lines += [_profile_line(f"{t} {y}", p) for y, p in by_year.items()]
            readings.append(f"- {t}: {reading(by_year)}.")
        lines += ["", *readings, ""]
        for t in sorted(by_t):
            whole = profile(by_t[t])
            if whole is None or whole.coverage >= NARROW:
                continue
            lines += [f"### {item}, {t}: by horizon and fiscal quarter", "", *PROFILE_HEAD]
            lines += [_profile_line(k, p) for k, p in profiles(by_t[t], _horizon).items()]
            lines += [_profile_line(k, p) for k, p in profiles(by_t[t], _fiscal_quarter).items()]
            lines += [""]
    return lines


# -- the scaled range without changes of basis (#785 item 4) -------------------------------------


def basis_pairs(
    conn: sqlite3.Connection, tickers: list[str], on: date
) -> dict[tuple[str, str], str]:
    """(origin, period) → ticker of every pair whose revenue or EBIT quarter is a change of
    basis, with the filings public by `on` (`run_ranges.basis_flags`, `restated_basis`)."""
    from domains.evaluation.run_ranges import basis_flags

    return {(o, p): t for t in tickers for o, p, _ in basis_flags(conn, t, on)}


def no_basis_rows(conn: sqlite3.Connection, build_id: str, n: int = DEFAULT_SAMPLES):
    """The flagged pairs and the scaled rows rebuilt without them."""
    build = conn.execute("SELECT * FROM range_builds WHERE build_id = ?", (build_id,)).fetchone()
    if build is None:
        raise R.RangeError(f"no range build {build_id!r}")
    tickers = [r[0] for r in conn.execute(
        "SELECT DISTINCT ticker FROM forecast_origins ORDER BY ticker")]  # fmt: skip
    drop = basis_pairs(conn, tickers, date.fromisoformat(build["actuals_as_of"]))
    return drop, scaled_rolling_rows(conn, build_id, n, drop=drop, pool=NO_BASIS)


def basis_section(
    scaled: list[dict], no_basis: list[dict], drop: dict[tuple[str, str], str]
) -> list[str]:
    """The report's section comparing the scaled range with and without the flagged pairs
    (`drop`, (origin, period) → ticker), on the quarters both have."""
    names = (POOL, NO_BASIS)
    results = [item_result(i, scaled, no_basis, names) for i in ITEMS]
    lines = [
        "## Information only: the scaled range without changes of basis",
        "",
        "Pairs whose revenue or EBIT quarter was a change of reporting basis "
        "(`restated_basis`) are left out of every scale and pool; nothing is decided by it. "
        "Scored quarters that are themselves changes of basis stay scored; coverage per company "
        "is also given without them.",
        "",
        "| Item | Common quarters | Verdict, scaled | ... without | Companies in 65–95%, scaled "
        "| ... without | Mean interval score, scaled | ... without |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for x in results:
        lines.append(
            f"| {x.item} | {x.quarters} | {x.verdict[POOL]} | {x.verdict[NO_BASIS]} "
            f"| {x.in_band[POOL]} | {x.in_band[NO_BASIS]} | {_num(x.mean_score[POOL])} "
            f"| {_num(x.mean_score[NO_BASIS])} |"
        )

    def flagged_row(r: dict) -> bool:
        return (r["subject_id"], r["period"]) in drop

    for item in ITEMS:
        a, b = common(
            [r for r in scaled if r["item"] == item], [r for r in no_basis if r["item"] == item]
        )
        ga, gb = RR.group(a, RR._ticker), RR.group(b, RR._ticker)
        lines += [
            "",
            f"### {item}: by company",
            "",
            "| Company | Quarters | Coverage, scaled | ... without | Flagged scored quarters "
            "| Coverage on the rest, scaled | ... without |",
            "|---|---|---|---|---|---|---|",
        ]
        for t in sorted(ga):
            ra = [r for r in ga[t] if not flagged_row(r)]
            rb = [r for r in gb[t] if not flagged_row(r)]
            lines.append(
                f"| {t} | {len(ga[t])} | {_pct(RR.cover(ga[t]).share)} "
                f"| {_pct(RR.cover(gb[t]).share)} | {len(ga[t]) - len(ra)} "
                f"| {_pct(RR.cover(ra).share)} | {_pct(RR.cover(rb).share)} |"
            )
    periods: dict[str, set[str]] = defaultdict(set)
    counts: dict[str, int] = defaultdict(int)
    for (_, p), t in drop.items():
        periods[t].add(p)
        counts[t] += 1
    lines += ["", "Flagged pairs and their quarters:", ""]
    lines += [
        f"- {t}: {counts[t]} pairs; " + ", ".join(sorted(periods[t])) for t in sorted(periods)
    ] or ["- none"]
    lines += ["", "Rescaled pairs beyond three typical misses, scaled → without:", ""]
    ta, tb = _tails(scaled), _tails(no_basis)
    lines += [
        f"- {t}: {_pct(_share(ta.get(t)))} → {_pct(_share(tb.get(t)))}"
        for t in sorted(set(ta) | set(tb))
    ]
    return lines + [""]


def _tails(rows: list[dict]) -> dict[str, list[int]]:
    tail: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in rows:
        if r["item"] == "revenue":
            for t, (n, z) in r["tail"].items():
                tail[t][0] += n
                tail[t][1] += z
    return dict(tail)


def _share(c: list[int] | None) -> float | None:
    return c[1] / c[0] if c and c[0] else None


# -- the flags read on each day, against the final flags cut at that day (#789) ------------------

DIFFERENCE_KINDS = (
    "later_only", "look_ahead", "taken_away", "undated", "date_mismatch", "no_filing",
    "partial_quarter",
)  # fmt: skip
# Kinds listed but not failing the check: a flag read from a quarter whose other item was not yet
# filed is no leak, since its pair is public only from the quarter's stored date (backlog #791).
INFO_KINDS = ("partial_quarter",)


@dataclass(frozen=True)
class BasisDifference:
    """One way the flags read on `on` differ from the final flags cut at `on`.

    `later_only`: due by `on` but read only later; `look_ahead`: read on `on` though its actual
    was filed after it, and not from a part of its quarter public that day (a leak);
    `partial_quarter`: read on `on` from the part of its quarter filed by then (its own date that
    day is before its stored date, so its pair is not yet public): listed, not a failure;
    `taken_away`: read on `on` and gone from the final flags; `undated`: a final flag with no
    stored `actual_filed_at`; `date_mismatch`: a final flag whose own date (the newest filing
    behind its quarter) is not its stored `actual_filed_at` (the quarter's date too,
    `actuals.first_reported`); `no_filing`: a final flag none of whose quarter's filings is in
    the filings table, so it has no own date. The last three are found once, on the final
    day."""

    ticker: str
    on: date
    kind: str
    origin_id: str
    period: str
    item: str
    detail: str = ""


@dataclass
class BasisCheck:
    final_on: date
    days: dict[str, list[date]] = field(default_factory=dict)
    flags: dict[str, int] = field(default_factory=dict)
    differences: list[BasisDifference] = field(default_factory=list)

    @property
    def checks(self) -> int:
        return sum(len(d) for d in self.days.values())

    @property
    def failures(self) -> list[BasisDifference]:
        """The differences that fail the check (all but `INFO_KINDS`)."""
        return [d for d in self.differences if d.kind not in INFO_KINDS]


def check_days(years: Collection[int], filed: Collection[date], final_on: date) -> list[date]:
    """The days a company is checked on: each December 31 of `years`, and each day one of its
    actuals was filed in those years and the day before. A flag can only appear or go when an
    actual is filed, so this sees every state the flags pass through, a flag that comes and goes
    between two year ends included. All before `final_on` (on it the two sets are one)."""
    if not years:
        return []
    first, last = date(min(years), 1, 1), date(max(years), 12, 31)
    days = {date(y, 12, 31) for y in years}
    days |= {d for f in filed if first <= f <= last
             for d in (f, date.fromordinal(f.toordinal() - 1))}  # fmt: skip
    return sorted(d for d in days if d < final_on)


def basis_flags_check(
    conn: sqlite3.Connection, tickers: list[str], final_on: date, years: Collection[int]
) -> BasisCheck:
    """The change-of-basis flags are point in time when, on every checked day, the flags read
    with only the filings public that day equal the final flags (read on `final_on`) whose origin
    is dated before the day and whose item's actual was filed on or before it."""
    from domains.evaluation.run_ranges import basis_flag_dates

    out = BasisCheck(final_on)
    for t in tickers:
        final = basis_flag_dates(conn, t, final_on)
        stored = {
            (r["origin_id"], r["period"], r["item"]): r["actual_filed_at"]
            for r in conn.execute(
                "SELECT e.origin_id, e.period, e.item, e.actual_filed_at FROM baseline_errors e "
                "JOIN forecast_origins o ON o.origin_id = e.origin_id WHERE o.ticker = ?",
                (t,),
            )
        }
        as_of = {r[0]: date.fromisoformat(r[1]) for r in conn.execute(
            "SELECT origin_id, as_of FROM forecast_origins WHERE ticker = ?", (t,))}  # fmt: skip
        dated: dict[tuple[str, str, str], date] = {}
        for f, own in sorted(final.items()):
            if stored.get(f) is None:
                out.differences.append(BasisDifference(t, final_on, "undated", *f))
                continue
            dated[f] = date.fromisoformat(stored[f])
            if own is None:
                out.differences.append(BasisDifference(
                    t, final_on, "no_filing", *f, f"stored {dated[f]}"))  # fmt: skip
            elif own != dated[f]:
                out.differences.append(BasisDifference(
                    t, final_on, "date_mismatch", *f, f"own {own}, stored {dated[f]}"))  # fmt: skip
        out.flags[t] = len(final)
        filed = {date.fromisoformat(d) for d in stored.values() if d is not None}
        out.days[t] = check_days(years, filed, final_on)
        for day in out.days[t]:
            read_on = basis_flag_dates(conn, t, day)
            read = set(read_on) - (set(final) - set(dated))
            due = {f for f, d in dated.items() if d <= day and as_of[f[0]] < day}
            for f in sorted(due - read):
                out.differences.append(BasisDifference(t, day, "later_only", *f))
            for f in sorted(read - due):
                own = read_on[f]
                if f not in dated:
                    kind, detail = "taken_away", ""
                elif own is not None and own <= day < dated[f]:
                    kind, detail = "partial_quarter", f"read on {own}, quarter filed {dated[f]}"
                else:
                    kind, detail = "look_ahead", f"filed {dated[f]}"
                out.differences.append(BasisDifference(t, day, kind, *f, detail))
    return out


def render_check(check: BasisCheck) -> list[str]:
    """The check's lines: one per company, every difference, and the verdict."""
    lines = [f"final flags read on {check.final_on}"]
    for t, days in check.days.items():
        span = f"{days[0]} to {days[-1]}" if days else "no day before the final day"
        lines.append(f"{t}: {check.flags[t]} flags, {len(days)} days ({span})")
    for d in check.differences:
        extra = f" ({d.detail})" if d.detail else ""
        lines.append(f"  {d.kind}: {d.ticker} on {d.on}: {d.origin_id} {d.period} {d.item}{extra}")
    n = len(check.failures)
    info = len(check.differences) - n
    note = f" ({info} partial-quarter read{'s' if info != 1 else ''}, not a leak)" if info else ""
    lines.append(
        f"{check.checks} checks, no difference{note}"
        if n == 0
        else f"{check.checks} checks, {n} difference{'s' if n != 1 else ''}: not point in time"
        f"{note}"
    )
    return lines
