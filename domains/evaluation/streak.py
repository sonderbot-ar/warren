"""A streak of one-way misses, and whether it earns its warning (backlog #785 item 5, part 2a).

For a company, an item and a date D: one miss per reported quarter (the median of its
quarter-1 misses), walked back from the newest quarter reported by D while the sign holds; a
change of basis, a gap or a quarter with no miss stops the walk. Four or more quarters is a
streak (Warren's own teaching line). The test asks whether the scaled range's coverage is worse
while a streak is on than while it is off, within companies, fixed before results.
Design: docs/designs/backlog-785-streak.md.
"""

import json
import sqlite3
import statistics
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

import numpy as np

from domains.analysis.math_engine import step_quarter
from domains.analysis.reported import Coded
from domains.evaluation import ranges as R
from domains.evaluation import ranges_report as RR
from domains.evaluation.harness import parse_label
from domains.fundamentals.universe import load_universe

ITEMS = ("revenue", "ebit")
HORIZON = 1  # the forecast made one quarter ahead
MIN_QUARTERS = 4  # a fiscal year; Warren's own line, fixed before results
ENDED_BY = ("sign", "zero", "basis_change", "no_miss", "gap", "history", "history_cut")
DIRECTIONS = {-1: "forecast_above", 1: "forecast_below"}  # miss = actual vs forecast
TEST_PATH = Path(__file__).with_name("streak_test.json")
LEFT_OUT_FOR_READING = "AAPL"  # the case that prompted the rule (v0.10.114): reported apart


@dataclass(frozen=True)
class H1Row:
    """One origin's stored quarter-1 row for one item, any status."""

    origin_id: str
    ticker: str
    item: str
    period: str
    filed_at: date | None  # the item's own actual filing date; None when not reported
    error: float | None  # M9's miss when status is ok
    status: str


@dataclass(frozen=True)
class Streak:
    ticker: str
    item: str
    n: int
    direction: str | None
    first_period: str | None
    last_period: str | None  # the newest quarter reported by the date, whether or not counted
    last_filed_at: date | None
    ended_by: str

    @property
    def on(self) -> bool:
        return self.n >= MIN_QUARTERS


def h1_rows(conn: sqlite3.Connection, ticker: str | None = None) -> list[H1Row]:
    """Every stored horizon-1 row of the misses (of `ticker` when given), any status, in a
    fixed order."""
    out = []
    where, args = ("AND ticker = ? ", (HORIZON, ticker)) if ticker else ("", (HORIZON,))
    for r in conn.execute(
        "SELECT origin_id, ticker, item, period, actual_filed_at, error, status "
        f"FROM baseline_errors WHERE horizon = ? {where}ORDER BY origin_id, item",
        args,
    ):
        filed = date.fromisoformat(r["actual_filed_at"]) if r["actual_filed_at"] else None
        ok = r["status"] == "ok" and r["error"] is not None
        out.append(H1Row(r["origin_id"], r["ticker"], r["item"], r["period"], filed,
                         float(r["error"]) if ok else None, r["status"]))  # fmt: skip
    return out


def _previous(label: str) -> str:
    fy, q = step_quarter(*parse_label(label), -1)
    return f"FY{fy}Q{q}"


def _sign(x: float) -> int:
    return (x > 0) - (x < 0)


def streak(
    rows: list[H1Row],
    ticker: str,
    item: str,
    on: date,
    flags: Mapping[tuple[str, str, str], date | None],
    coverage_ends: date | None = None,
) -> Streak:
    """The run of same-sign quarter-1 misses ending at the newest quarter reported by `on`.

    `flags`: (origin, period, item) → the flag's own date (None when unknown: then public with
    its row's filing). A flag dated after `on` is not read."""
    mine = [r for r in rows if r.ticker == ticker and r.item == item]
    known = [r for r in mine if r.filed_at is not None and r.filed_at <= on]
    by_period: dict[str, list[H1Row]] = defaultdict(list)
    for r in known:
        by_period[r.period].append(r)
    if not by_period:
        return Streak(ticker, item, 0, None, None, None, None, "history")
    last = max(by_period, key=parse_label)
    last_filed = max(r.filed_at for r in by_period[last] if r.filed_at is not None)
    if coverage_ends is not None and coverage_ends <= on:
        return Streak(ticker, item, 0, None, None, last, last_filed, "history_cut")
    oldest = min(by_period, key=parse_label)

    def flagged(r: H1Row) -> bool:
        key = (r.origin_id, r.period, item)
        if key not in flags:
            return False
        when = flags[key]
        return when is None or when <= on

    def stop(period: str, sign: int | None) -> tuple[str | None, int]:
        """Why the walk stops at `period` (None: it counts) and the quarter's sign."""
        if period not in by_period:
            return ("history" if parse_label(period) < parse_label(oldest) else "gap"), 0
        rs = by_period[period]
        if any(flagged(r) for r in rs):
            return "basis_change", 0
        misses = [r.error for r in rs if r.error is not None]
        if not misses:
            return "no_miss", 0
        s = _sign(statistics.median(misses))
        if s == 0:
            return "zero", 0
        if sign is not None and s != sign:
            return "sign", s
        return None, s

    reason, sign = stop(last, None)
    if reason is not None:
        return Streak(ticker, item, 0, None, None, last, last_filed, reason)
    n, first, period = 0, last, last
    while True:
        why, _ = stop(period, sign)
        if why is not None:
            return Streak(ticker, item, n, DIRECTIONS[sign], first, last, last_filed, why)
        n, first = n + 1, period
        period = _previous(period)


def coverage_end(ticker: str) -> date | None:
    for c in load_universe():
        if c.ticker == ticker:
            return c.coverage_ends
    return None


# -- the stored test result and the note ------------------------------------------------------


def stored_test(path: Path = TEST_PATH) -> dict | None:
    """The test's result as written by `ranges streak-test --write`, or None."""
    if not path.exists():
        return None
    return json.loads(path.read_text())


def note(s: Streak, test: dict | None, basis_checked: bool = True) -> Coded:
    """The `forecast_streak` note of an `on` streak, with the item's stored test result.
    `basis_checked` is false when no change-of-basis flag was read (`check_basis=False`)."""
    word = "above" if s.direction == "forecast_above" else "below"
    params = {
        "item": s.item, "direction": s.direction, "n_quarters": s.n,
        "first_period": s.first_period, "last_period": s.last_period,
        "last_filed_at": s.last_filed_at.isoformat() if s.last_filed_at else None,
        "min_quarters": MIN_QUARTERS, "horizon": HORIZON, "ended_by": s.ended_by,
        "basis_checked": basis_checked,
        "test": None if test is None else test.get("items", {}).get(s.item),
    }  # fmt: skip
    return Coded(
        "forecast_streak",
        params,
        f"the {s.item} forecast made a quarter ahead was {word} what the company reported in "
        f"each of the last {s.n} reported quarters, {s.first_period} to {s.last_period}",
    )


def run_notes(
    conn: sqlite3.Connection,
    ticker: str,
    on: date,
    flags: set[tuple[str, str, str]] | None,
    test: dict | None = None,
) -> list[Coded]:
    """The run's streak notes, revenue first; `flags` as `run_ranges.basis_flags` gives them
    (public by `on`), or None when unchecked (the notes then say `basis_checked` false)."""
    rows = h1_rows(conn, ticker)
    dated = dict.fromkeys(flags or ())
    ends = coverage_end(ticker)
    test = stored_test() if test is None else test
    out = []
    for item in ITEMS:
        s = streak(rows, ticker, item, on, dated, ends)
        if s.on:
            out.append(note(s, test, flags is not None))
    return out


# -- the test ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class ItemTest:
    item: str
    earned: bool
    coverage_on: float | None
    coverage_off: float | None
    difference: float | None  # within companies, weighted by on rows: off − on
    interval: list[float] | None
    n_on: int
    n_off: int
    leave_one_out: dict[str, float | None]
    without_apple: dict
    outside_on_streak_side: float | None
    by_company: dict[str, dict]


def _share(rows: list[dict]) -> float | None:
    return _share_of(rows) if rows else None


def _share_of(rows: list[dict]) -> float:
    """Share inside, of rows that are not empty."""
    return sum(map(RR.is_inside, rows)) / len(rows)


def within_difference(on: list[dict], off: list[dict], leave: str | None = None) -> float | None:
    """Σ_c n_on,c · (off_c − on_c) / Σ_c n_on,c over companies with both on and off rows."""
    num = den = 0.0
    for t in sorted({r["ticker"] for r in on}):
        if t == leave:
            continue
        a = [r for r in on if r["ticker"] == t]
        b = [r for r in off if r["ticker"] == t]
        if a and b:
            num += len(a) * (_share_of(b) - _share_of(a))
            den += len(a)
    return num / den if den else None


def difference_interval(
    on: list[dict], off: list[dict], draws: int = RR.BOOTSTRAP_DRAWS, seed: int = RR.BOOTSTRAP_SEED
) -> list[float] | None:
    """90% cluster bootstrap of `within_difference`, resampling calendar quarters of the actual
    once per draw for on and off rows together."""
    tickers = sorted({r["ticker"] for r in on} & {r["ticker"] for r in off})
    if not tickers:
        return None
    keys = sorted({RR.calendar_quarter(r["period_end"]) for r in on + off})
    k_ix, t_ix = {k: i for i, k in enumerate(keys)}, {t: i for i, t in enumerate(tickers)}
    arr = np.zeros((4, len(keys), len(tickers)))  # on_in, on_n, off_in, off_n
    for base, rows in ((0, on), (2, off)):
        for r in rows:
            if r["ticker"] in t_ix:
                k, t = k_ix[RR.calendar_quarter(r["period_end"])], t_ix[r["ticker"]]
                arr[base, k, t] += RR.is_inside(r)
                arr[base + 1, k, t] += 1
    rng = np.random.Generator(np.random.PCG64(seed))
    idx = rng.integers(0, len(keys), (draws, len(keys)))
    s = arr[:, idx, :].sum(axis=2)  # (4, draws, tickers)
    on_in, on_n, off_in, off_n = s
    both = (on_n > 0) & (off_n > 0)
    with np.errstate(invalid="ignore", divide="ignore"):
        d = np.where(
            both, off_in / np.where(off_n > 0, off_n, 1) - on_in / np.where(on_n > 0, on_n, 1), 0.0
        )
    w = np.where(both, on_n, 0.0)
    total = w.sum(axis=1)
    ok = total > 0
    if not ok.any():
        return None
    values = (d * w).sum(axis=1)[ok] / total[ok]
    lo, hi = np.percentile(values, [5, 95])
    return [float(lo), float(hi)]


def item_test(on: list[dict], off: list[dict], item: str, directions: dict) -> ItemTest:
    diff = within_difference(on, off)
    iv = difference_interval(on, off)
    both = sorted({r["ticker"] for r in on} & {r["ticker"] for r in off})
    loo = {t: within_difference(on, off, leave=t) for t in both}
    earned = (
        diff is not None and diff > 0 and iv is not None and iv[0] > 0
        and bool(loo) and all(v is not None and v > 0 for v in loo.values())
    )  # fmt: skip
    a_on = [r for r in on if r["ticker"] != LEFT_OUT_FOR_READING]
    a_off = [r for r in off if r["ticker"] != LEFT_OUT_FOR_READING]
    outside = [r for r in on if not RR.is_inside(r)]
    side = [
        r for r in outside
        if (r["actual"] < r["p10"]) == (directions[(r["ticker"], r["as_of"])] == "forecast_above")
    ]  # fmt: skip
    by_company = {}
    for t in sorted({r["ticker"] for r in on + off}):
        a = [r for r in on if r["ticker"] == t]
        b = [r for r in off if r["ticker"] == t]
        by_company[t] = {"n_on": len(a), "coverage_on": _share(a),
                         "n_off": len(b), "coverage_off": _share(b)}  # fmt: skip
    return ItemTest(
        item, earned, _share(on), _share(off), diff, iv, len(on), len(off), loo,
        {"n_on": len(a_on), "coverage_on": _share(a_on), "n_off": len(a_off),
         "coverage_off": _share(a_off), "difference": within_difference(a_on, a_off)},
        len(side) / len(outside) if outside else None, by_company,
    )  # fmt: skip


@dataclass(frozen=True)
class StreakTest:
    measured_to: date
    errors_sha256: str
    items: dict[str, ItemTest]
    fire: dict  # item → {"all": share, "months": n, ticker: share}
    n_on_counts: dict  # item → {"all": {n: count}, "2021": {n: count}}


def months(start: date, end: date) -> list[date]:
    return R.origin_dates(start, end)


def mark(rows: list[dict], states: dict[tuple[str, str, str], Streak]):
    """Split rows into on and off by their company and item's streak on the origin's date."""
    on: list[dict] = []
    off: list[dict] = []
    for r in rows:
        (on if states[(r["ticker"], r["item"], r["as_of"])].on else off).append(r)
    return on, off


def run_test(conn: sqlite3.Connection, n: int | None = None) -> StreakTest:
    """The test, cut at the newest actual's filing date in the stored misses."""
    from domains.analysis.montecarlo import DEFAULT_SAMPLES
    from domains.evaluation import run_ranges as RN

    pairs = R.load_pairs(conn)
    cut = max(p.filed_at for p in pairs)
    rows = [r for r in RN.scored_origin_rows(conn, cut, pairs, n or DEFAULT_SAMPLES, scaled=True)
            if r["pool"] == RN.SCALED]  # fmt: skip
    h1 = h1_rows(conn)
    tickers = sorted({r.ticker for r in h1})
    flags = {t: RN.basis_flag_dates(conn, t, cut) for t in tickers}
    ends = {t: coverage_end(t) for t in tickers}
    states: dict[tuple[str, str, str], Streak] = {}

    def state(t: str, item: str, d: date) -> Streak:
        key = (t, item, d.isoformat())
        if key not in states:
            states[key] = streak(h1, t, item, d, flags[t], ends[t])
        return states[key]

    for r in rows:
        state(r["ticker"], r["item"], date.fromisoformat(r["as_of"]))
    items = {}
    for item in ITEMS:
        rs = [r for r in rows if r["item"] == item]
        on, off = mark(rs, states)
        directions = {(r["ticker"], r["as_of"]): states[(r["ticker"], item, r["as_of"])].direction
                      for r in on}  # fmt: skip
        items[item] = item_test(on, off, item, directions)
    newest = max(date.fromisoformat(r["as_of"]) for r in rows)
    ms = months(R.ROLLING_FROM, newest)
    fire, counts = {}, {}
    for item in ITEMS:
        f: dict[str, float] = {"months": len(ms)}
        all_on = 0
        dist: dict[str, dict[int, int]] = {"all": defaultdict(int), "2021": defaultdict(int)}
        for t in tickers:
            hits = 0
            for d in ms:
                s = state(t, item, d)
                if s.on:
                    hits += 1
                    dist["all"][s.n] += 1
                    if d.year == 2021:
                        dist["2021"][s.n] += 1
            f[t] = hits / len(ms)
            all_on += hits
        f["all"] = all_on / (len(ms) * len(tickers))
        fire[item] = f
        counts[item] = {k: dict(sorted(v.items())) for k, v in dist.items()}
    return StreakTest(cut, R.pairs_sha256(pairs), items, fire, counts)


def stored_form(t: StreakTest) -> dict:
    """What `streak_test.json` keeps and the run note carries per item."""
    return {
        "measured_to": t.measured_to.isoformat(),
        "errors_sha256": t.errors_sha256,
        "items": {
            item: {"earned": x.earned, "coverage_on": x.coverage_on,
                   "coverage_off": x.coverage_off, "difference": x.difference,
                   "interval": x.interval, "n_on": x.n_on, "n_off": x.n_off,
                   "fire_share": t.fire[item]["all"],
                   "measured_to": t.measured_to.isoformat(),
                   "errors_sha256": t.errors_sha256}
            for item, x in t.items.items()
        },
    }  # fmt: skip


def write(t: StreakTest, path: Path = TEST_PATH) -> None:
    path.write_text(json.dumps(stored_form(t), indent=2, sort_keys=True) + "\n")


def _pct(x: float | None) -> str:
    return "–" if x is None else f"{100 * x:.1f}%"


def _pts(x: float | None) -> str:
    return "–" if x is None else f"{100 * x:+.1f} pts"


def render(t: StreakTest) -> str:
    lines = [
        "# Streak test (backlog #785 item 5, part 2a)",
        "",
        f"Misses filed to {t.measured_to}; errors sha256 `{t.errors_sha256[:12]}`. A streak: "
        f"{MIN_QUARTERS} or more reported quarters in a row whose quarter-1 miss had one sign. "
        "Rows: the scaled range's track record (origins from 2021-01-01, horizons 1–4), on when "
        "the company and item had a streak on the origin's date. Earned: the within-company "
        "difference (off − on) above zero, its 90% interval above zero, and above zero with each "
        "company left out.",
        "",
        "| Item | Earned | Coverage on | Coverage off | Rows on | Rows off | Difference | 90% "
        "interval | Outside on the streak's side | Fires (company-months) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for item, x in t.items.items():
        iv = "–" if x.interval is None else f"{_pts(x.interval[0])} to {_pts(x.interval[1])}"
        lines.append(
            f"| {item} | {'yes' if x.earned else 'no'} | {_pct(x.coverage_on)} "
            f"| {_pct(x.coverage_off)} | {x.n_on} | {x.n_off} | {_pts(x.difference)} | {iv} "
            f"| {_pct(x.outside_on_streak_side)} | {_pct(t.fire[item]['all'])} |"
        )
    for item, x in t.items.items():
        w = x.without_apple
        lines += [
            "",
            f"## {item}",
            "",
            f"Without Apple (reading only): on {_pct(w['coverage_on'])} ({w['n_on']} rows), off "
            f"{_pct(w['coverage_off'])} ({w['n_off']}), difference {_pts(w['difference'])}.",
            "",
            "Leave one company out: "
            + ", ".join(f"{k} {_pts(v)}" for k, v in x.leave_one_out.items())
            + ".",
            "",
            "| Company | Rows on | Coverage on | Rows off | Coverage off | Fires |",
            "|---|---|---|---|---|---|",
        ]
        for c, v in x.by_company.items():
            lines.append(
                f"| {c} | {v['n_on']} | {_pct(v['coverage_on'])} | {v['n_off']} "
                f"| {_pct(v['coverage_off'])} | {_pct(t.fire[item].get(c))} |"
            )
        dist = t.n_on_counts[item]
        lines += [
            "",
            "n when on, company-months: "
            + (", ".join(f"{k}: {v}" for k, v in dist["all"].items()) or "none")
            + "; 2021 only: "
            + (", ".join(f"{k}: {v}" for k, v in dist["2021"].items()) or "none")
            + ".",
        ]
    return "\n".join(lines) + "\n"


def to_dict(t: StreakTest) -> dict:
    out = asdict(t)
    out["measured_to"] = t.measured_to.isoformat()
    return out
