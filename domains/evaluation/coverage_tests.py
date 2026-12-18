"""Backlog #862 item 3: do the ranges' misses come at the right rate, and do they come in runs?

A report only; nothing is stored. The rules are fixed in docs/designs/backlog-862-coverage-tests.md
before any result: Kupiec's (1995) miss rate, read by the exact two-sided binomial test (not
judged: at about 23 quarters it accepts exactly the counts the 65–95% band does), and
Christoffersen's (1998) independence of misses, judged by a permutation test, on each company's
horizon-1 sequence of stored p10–p90 ranges.
"""

import itertools
import math
import sqlite3
import zlib
from collections.abc import Iterable
from dataclasses import dataclass, field

import numpy as np

from domains.analysis.math_engine import step_quarter
from domains.evaluation import ranges_report as RR
from domains.evaluation import run_ranges
from domains.evaluation.backtest import BOOTSTRAP_DRAWS, BOOTSTRAP_SEED
from domains.evaluation.harness import parse_label
from domains.evaluation.ranges import ROLLING_FROM

ALPHA = 0.10  # the level of M9's 90% intervals
MISS_RATE = 0.20  # p10–p90: one quarter in five outside, one in ten on each side
SIDE_RATE = 0.10
TOLERANCE = 1e-7  # relative: a count "no more likely" than the observed one (binomtest's rule)
ENUMERATE_UP_TO = 2_000_000  # arrangements enumerated exactly for the smallest attainable p
CHUNK = 100_000  # arrangements per numpy batch
POOLS = ("pooled", "own", "scaled")
JUDGED_POOL = "pooled"
HORIZON = 1
GATE_IN_RUNS = 4  # of the 16 judged cells (design doc, "The gate")


# -- the miss rate ----------------------------------------------------------------------------


def binom_pmf(k: int, n: int, p: float) -> float:
    return math.comb(n, k) * p**k * (1 - p) ** (n - k)


def binom_two_sided(x: int, n: int, p: float = MISS_RATE) -> float:
    """The exact two-sided binomial p of x successes in n: the sum of P(X = k) over every k
    no more likely than x (the minimum-likelihood rule, as `scipy.stats.binomtest`)."""
    if n < 1 or not 0 <= x <= n:
        raise ValueError(f"need 0 ≤ x ≤ n and n ≥ 1, got x={x}, n={n}")
    probs = [binom_pmf(k, n, p) for k in range(n + 1)]
    edge = probs[x] * (1 + TOLERANCE)
    return min(1.0, sum(q for q in probs if q <= edge))


def accepted_misses(n: int, p: float = MISS_RATE, alpha: float = ALPHA) -> tuple[int, int]:
    """The smallest and largest miss counts the exact test does not reject at `alpha`."""
    ok = [x for x in range(n + 1) if binom_two_sided(x, n, p) >= alpha]
    return min(ok), max(ok)


def kupiec_lr(x: int, n: int, p: float = MISS_RATE) -> float:
    """Kupiec's (1995) proportion-of-failures likelihood ratio, 0 · ln 0 = 0."""

    def ll(q: float) -> float:
        return (x * math.log(q) if x else 0.0) + ((n - x) * math.log(1 - q) if n - x else 0.0)

    return max(0.0, -2 * (ll(p) - ll(x / n)))


def rate_verdict(x: int, n: int) -> str:
    """`too_narrow`, `too_wide` or `held` by the exact test at ALPHA."""
    if binom_two_sided(x, n) >= ALPHA:
        return "held"
    return "too_narrow" if x / n > MISS_RATE else "too_wide"


def chi2_sf_1(x: float) -> float:
    """P(χ²(1) ≥ x)."""
    return math.erfc(math.sqrt(max(x, 0.0) / 2))


# -- the rows ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Hit:
    period: str
    period_end: str
    miss: bool
    below: bool
    above: bool


def rows_for_test(rows: list[dict]) -> list[dict]:
    """One row per company, target quarter, horizon, pool and item, the earliest origin's over
    all origins, and only then M9's rolling start: a quarter first forecast before 2021-01-01
    is left out rather than kept from a later origin (design review). Scored rows only."""
    first: dict[tuple, dict] = {}
    for r in sorted(rows, key=lambda r: (r["as_of"], r["subject_id"])):
        if r["subject_kind"] != "origin" or r["variant"] != "baseline":
            continue
        key = (RR._ticker(r), r["period"], r["horizon"], r["pool"], r["item"])
        first.setdefault(key, r)
    start = ROLLING_FROM.isoformat()
    return [
        {**r, "ticker": key[0]}
        for key, r in first.items()
        if r["as_of"] >= start and r["status"] == "ok"
    ]


def _next(label: str) -> str:
    fy, q = step_quarter(*parse_label(label), 1)
    return f"FY{fy}Q{q}"


def sequences(rows: list[dict], horizon: int = HORIZON) -> dict[tuple[str, str, str], list[Hit]]:
    """(pool, ticker, item) → the hits ordered by fiscal quarter."""
    out: dict[tuple[str, str, str], list[Hit]] = {}
    for r in rows:
        if r["horizon"] != horizon:
            continue
        below, above = r["actual"] < r["p10"], r["actual"] > r["p90"]
        hit = Hit(r["period"], r["period_end"], below or above, below, above)
        out.setdefault((r["pool"], r["ticker"], r["item"]), []).append(hit)
    return {k: sorted(v, key=lambda h: parse_label(h.period)) for k, v in sorted(out.items())}


def pair_index(hits: list[Hit]) -> list[tuple[int, int]]:
    """Positions (i, i + 1) of consecutive fiscal quarters; a missing quarter breaks the chain."""
    return [(i, i + 1) for i in range(len(hits) - 1) if _next(hits[i].period) == hits[i + 1].period]


# -- independence -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Transitions:
    n00: int
    n01: int
    n10: int
    n11: int

    @property
    def pi0(self) -> float | None:
        """The chance of a miss after an inside quarter."""
        m = self.n00 + self.n01
        return self.n01 / m if m else None

    @property
    def pi1(self) -> float | None:
        """The chance of a miss after a miss."""
        m = self.n10 + self.n11
        return self.n11 / m if m else None


def transitions(miss: list[bool], pairs: list[tuple[int, int]]) -> Transitions:
    c = {(a, b): 0 for a in (0, 1) for b in (0, 1)}
    for i, j in pairs:
        c[(int(miss[i]), int(miss[j]))] += 1
    return Transitions(c[(0, 0)], c[(0, 1)], c[(1, 0)], c[(1, 1)])


def _ll(k: np.ndarray, m: np.ndarray) -> np.ndarray:
    """Σ log-likelihood of k misses in m Bernoulli draws at the fitted rate k / m; 0 · ln 0 = 0
    and a group with no draws (m = 0) adds nothing."""
    k, m = k.astype(float), m.astype(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        q = np.where(m > 0, k / np.where(m > 0, m, 1), 0.0)
        a = np.where(k > 0, k * np.log(np.where(q > 0, q, 1)), 0.0)
        b = np.where(m - k > 0, (m - k) * np.log(np.where(q < 1, 1 - q, 1)), 0.0)
    return a + b


def lr_ind_many(miss: np.ndarray, pairs: list[tuple[int, int]]) -> np.ndarray:
    """Christoffersen's LR_ind for each row of a (draws, n) 0/1 array, on fixed pairs."""
    if not pairs:
        return np.zeros(miss.shape[0])
    i = np.array([p[0] for p in pairs])
    j = np.array([p[1] for p in pairs])
    a, b = miss[:, i].astype(int), miss[:, j].astype(int)
    n01 = ((a == 0) & (b == 1)).sum(axis=1)
    n00 = ((a == 0) & (b == 0)).sum(axis=1)
    n11 = ((a == 1) & (b == 1)).sum(axis=1)
    n10 = ((a == 1) & (b == 0)).sum(axis=1)
    total = n00 + n01 + n10 + n11
    lr = 2 * (_ll(n01, n00 + n01) + _ll(n11, n10 + n11) - _ll(n01 + n11, total))
    return np.maximum(lr, 0.0)


def lr_ind(miss: list[bool], pairs: list[tuple[int, int]]) -> float:
    return float(lr_ind_many(np.array([miss], dtype=np.int8), pairs)[0])


def cell_rng(pool: str, item: str, ticker: str) -> np.random.Generator:
    """One generator per cell, so a cell's p does not depend on which other cells ran."""
    key = zlib.crc32(f"{pool}|{item}|{ticker}".encode())
    return np.random.Generator(np.random.PCG64(np.random.SeedSequence([BOOTSTRAP_SEED, key])))


def permutation_p(
    miss: list[bool],
    pairs: list[tuple[int, int]],
    rng: np.random.Generator,
    draws: int = BOOTSTRAP_DRAWS,
) -> float:
    """The hits shuffled over the cell's present quarters (gaps and pairs stay put), LR_ind
    recomputed; p = (1 + #{LR* ≥ LR}) / (draws + 1)."""
    observed = lr_ind(miss, pairs)
    base = np.array(miss, dtype=np.int8)
    shuffled = rng.permuted(np.tile(base, (draws, 1)), axis=1)
    lrs = lr_ind_many(shuffled, pairs)
    return float((1 + np.sum(lrs >= observed - 1e-9)) / (draws + 1))


def smallest_p(n: int, x: int, pairs: list[tuple[int, int]]) -> float | None:
    """The smallest p the exact permutation distribution can reach: the share of the C(n, x)
    arrangements whose LR_ind is the largest. LR_ind is the same with misses and insides
    swapped, so the smaller side is enumerated. None when there are more than
    ENUMERATE_UP_TO arrangements."""
    k = min(x, n - x)
    total = math.comb(n, k)
    if k == 0:
        return 1.0
    if total > ENUMERATE_UP_TO:
        return None
    best, count = -1.0, 0
    for chunk in _batched(itertools.combinations(range(n), k), CHUNK):
        arr = np.zeros((len(chunk), n), dtype=np.int8)
        rows = np.repeat(np.arange(len(chunk)), k)
        arr[rows, np.array(chunk).ravel()] = 1
        lrs = lr_ind_many(arr, pairs)
        top = float(lrs.max())
        if top > best + 1e-9:
            best, count = top, int(np.sum(lrs >= top - 1e-9))
        elif top >= best - 1e-9:
            count += int(np.sum(lrs >= best - 1e-9))
    return count / total


def _batched(it: Iterable, size: int):
    it = iter(it)
    while chunk := list(itertools.islice(it, size)):
        yield chunk


def runs_of_misses(hits: list[Hit], pairs: list[tuple[int, int]]) -> list[list[str]]:
    """The quarters of each run of two or more consecutive misses."""
    linked = set(pairs)
    out: list[list[str]] = []
    run: list[str] = []
    for i, h in enumerate(hits):
        if h.miss and run and (i - 1, i) in linked and hits[i - 1].miss:
            run.append(h.period)
        else:
            if len(run) > 1:
                out.append(run)
            run = [h.period] if h.miss else []
    if len(run) > 1:
        out.append(run)
    return out


def runs_verdict(p: float, smallest: float | None, t: Transitions) -> str:
    """`in_runs`, `rarely_repeat`, `cannot_tell` or `no_runs` at ALPHA."""
    if smallest is not None and smallest > ALPHA:
        return "cannot_tell"
    if p >= ALPHA or t.pi0 is None or t.pi1 is None:
        return "no_runs"
    return "in_runs" if t.pi1 > t.pi0 else "rarely_repeat"


# -- one cell ---------------------------------------------------------------------------------


@dataclass
class Cell:
    pool: str
    ticker: str
    item: str
    n: int
    misses: int
    below: int
    above: int
    rate_p: float
    lr_uc: float
    below_p: float
    above_p: float
    rate: str
    app: str | None
    t: Transitions
    lr_ind: float
    ind_chi2_p: float
    ind_p: float
    smallest_p: float | None
    runs: str
    run_quarters: list[list[str]] = field(default_factory=list)

    @property
    def share_inside(self) -> float:
        return (self.n - self.misses) / self.n


def cell(pool: str, ticker: str, item: str, hits: list[Hit], draws: int = BOOTSTRAP_DRAWS) -> Cell:
    n = len(hits)
    miss = [h.miss for h in hits]
    x, below, above = sum(miss), sum(h.below for h in hits), sum(h.above for h in hits)
    pairs = pair_index(hits)
    t = transitions(miss, pairs)
    ind = lr_ind(miss, pairs)
    p = permutation_p(miss, pairs, cell_rng(pool, item, ticker), draws)
    small = smallest_p(n, x, pairs)
    verdict = runs_verdict(p, small, t)
    return Cell(
        pool=pool, ticker=ticker, item=item, n=n, misses=x, below=below, above=above,
        rate_p=binom_two_sided(x, n), lr_uc=kupiec_lr(x, n),
        below_p=binom_two_sided(below, n, SIDE_RATE), above_p=binom_two_sided(above, n, SIDE_RATE),
        rate=rate_verdict(x, n), app=run_ranges.verdict((n - x) / n), t=t, lr_ind=ind,
        ind_chi2_p=chi2_sf_1(ind), ind_p=p, smallest_p=small, runs=verdict,
        run_quarters=runs_of_misses(hits, pairs) if verdict == "in_runs" else [],
    )  # fmt: skip


# -- the whole test ---------------------------------------------------------------------------


@dataclass
class Together:
    pool: str
    item: str
    n: int
    misses: int
    interval: tuple[float, float] | None  # M9's cluster bootstrap of the share inside


@dataclass
class Result:
    build_id: str
    cells: list[Cell]
    together: list[Together]
    headline: dict[tuple[str, str, str], str | None]  # (pool, ticker, item) → horizons 1–4

    def judged(self) -> list[Cell]:
        return [c for c in self.cells if c.pool == JUDGED_POOL]

    @property
    def n_in_runs(self) -> int:
        return sum(c.runs == "in_runs" for c in self.judged())

    @property
    def gate_met(self) -> bool:
        return self.n_in_runs >= GATE_IN_RUNS


def _headline(rows: list[dict]) -> dict[tuple[str, str, str], str | None]:
    """The app's headline verdict on the same rows: horizons 1 to 4 pooled (not judged here)."""
    out: dict[tuple[str, str, str], list[dict]] = {}
    for r in rows:
        out.setdefault((r["pool"], r["ticker"], r["item"]), []).append(r)
    return {k: run_ranges.verdict(RR.cover(v).share) for k, v in out.items()}


def run_tests(conn: sqlite3.Connection, build_id: str, draws: int = BOOTSTRAP_DRAWS) -> Result:
    rows = rows_for_test(RR.load_results(conn, build_id))
    cells = [
        cell(pool, ticker, item, hits, draws)
        for (pool, ticker, item), hits in sequences(rows).items()
    ]
    h1 = [r for r in rows if r["horizon"] == HORIZON]
    together = []
    for pool in POOLS:
        for item in RR.ITEMS:
            mine = [r for r in h1 if r["pool"] == pool and r["item"] == item]
            if not mine:
                continue
            c = RR.cover(mine)
            together.append(Together(pool, item, c.n, c.below + c.above,
                                     RR.cluster_bootstrap(mine)))  # fmt: skip
    return Result(build_id, cells, together, _headline(rows))


# -- report -----------------------------------------------------------------------------------


def _p(x: float | None) -> str:
    return "n/a" if x is None else ("<0.001" if x < 0.001 else f"{x:.3f}")


def _pi(x: float | None) -> str:
    return "–" if x is None else f"{100 * x:.0f}%"


def band_table(sizes: Iterable[int] = range(10, 41)) -> list[str]:
    """Where the exact test's accepted shares differ from the 65–95% band."""
    lines = [
        "| Quarters | Exact test accepts (inside) | 65–95% band accepts | Same verdicts |",
        "|---|---|---|---|",
    ]
    for n in sizes:
        lo, hi = accepted_misses(n)
        band = [x for x in range(n + 1) if run_ranges.verdict((n - x) / n) == "held"]
        same = all(rate_verdict(x, n) == run_ranges.verdict((n - x) / n) for x in range(n + 1))
        b = f"{n - max(band)}–{n - min(band)}" if band else "none"
        lines.append(f"| {n} | {n - hi}–{n - lo} ({RR._pct((n - hi) / n)}–"
                     f"{RR._pct((n - lo) / n)}) | {b} | {'yes' if same else 'no'} |")  # fmt: skip
    return lines


def render(res: Result) -> str:
    out = [
        f"# Do the ranges' misses come at the right rate, and in runs? (build {res.build_id})",
        "",
        "Backlog #862 item 3, `docs/designs/backlog-862-coverage-tests.md`. Horizon 1, one row "
        "per company and quarter (the earliest origin's), quarters first forecast from "
        "2021-01-01. A miss is an actual below p10 or above p90. Information only.",
        "",
        f"**Gate:** {res.n_in_runs} of {len(res.judged())} judged cells (`{JUDGED_POOL}`) have "
        f"misses in runs; the gate needs {GATE_IN_RUNS}. "
        + ("**Met.**" if res.gate_met else "**Not met.**"),
        "",
    ]
    for pool in POOLS:
        cs = [c for c in res.cells if c.pool == pool]
        if not cs:
            continue
        judged = " (judged)" if pool == JUDGED_POOL else ""
        out += [
            f"## Pool `{pool}`{judged}",
            "",
            "| Company | Item | Quarters | Inside | Below / above | Miss-rate p | Rate | App h1 "
            "| App h1–4 | Miss after inside | Miss after miss | Runs p (χ²) | Smallest p | Runs |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for c in cs:
            t = c.t
            out.append(
                f"| {c.ticker} | {c.item} | {c.n} | {RR._pct(c.share_inside)} | "
                f"{c.below} / {c.above} | {_p(c.rate_p)} | {c.rate} | {c.app} | "
                f"{res.headline.get((c.pool, c.ticker, c.item))} | "
                f"{t.n01} of {t.n00 + t.n01} ({_pi(t.pi0)}) | "
                f"{t.n11} of {t.n10 + t.n11} ({_pi(t.pi1)}) | {_p(c.ind_p)} ({_p(c.ind_chi2_p)}) "
                f"| {_p(c.smallest_p)} | {c.runs} |"
            )
        runs = [c for c in cs if c.run_quarters]
        if runs:
            out += ["", "Runs of two or more consecutive misses, where the runs test flagged them:"]
            out += [f"- {c.ticker} {c.item}: " + "; ".join(" to ".join((r[0], r[-1]))
                    for r in c.run_quarters) for c in runs]  # fmt: skip
        one_side = [c for c in cs if min(c.below_p, c.above_p) < ALPHA]
        if one_side:
            out += ["", "One side apart (each against 10%), p < 0.10:"]
            out += [
                f"- {c.ticker} {c.item}: {c.below} below p10 (p {_p(c.below_p)}), "
                f"{c.above} above p90 (p {_p(c.above_p)})"
                for c in one_side
            ]
        out.append("")
    out += [
        "## All companies together, horizon 1",
        "",
        "| Pool | Item | Quarters | Inside | M9 cluster bootstrap 90% |",
        "|---|---|---|---|---|",
    ]
    for g in res.together:
        share = (g.n - g.misses) / g.n if g.n else None
        out.append(f"| {g.pool} | {g.item} | {g.n} | {RR._pct(share)} | {RR._iv(g.interval)} |")
    out += ["", "## Where the exact miss-rate test and the 65–95% band differ", ""]
    out += band_table()
    return "\n".join(out) + "\n"
