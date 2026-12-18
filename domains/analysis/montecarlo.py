"""Monte Carlo over shocks (M4, Decisions 4 and 6): the baseline run, shocked N times.

Each sample draws one magnitude per shock (a split normal whose p10/p50/p90 are the shock's
low/base/high), adds the shocks to the run's driver paths and values the result with the same
arithmetic as the baseline. Only the shocks' size is uncertain here: the baseline's own drivers are
not sampled, so the p10–p90 band is shock-size uncertainty only (M8 adds the rest).

A simulation is stored with its seed and its shocks in order, and reproduces to the cent.
"""

import csv
import secrets
import sqlite3
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from domains.analysis import dcf, shocks
from domains.analysis import financial_math as fm
from domains.analysis.coded import SIMULATION_REFUSAL_CODES, Coded, require_code
from domains.analysis.dcf import Inputs
from domains.analysis.runs import CENT, code_version, load_assumptions
from domains.analysis.schemas import SINGLE
from domains.analysis.shocks import Shock

DEFAULT_SAMPLES = 10_000
LINES = ("revenue", "ebit", "fcff")
SINGLES = ("enterprise_value_as_of", "equity_value", "value_per_share")
MARGIN_BOUNDS = (-1.0, 1.0)  # an operating margin outside these is not a business


class SimulationError(ValueError):
    """Samples that can't be valued, or impossible drivers: narrow the shocks' ranges.

    A refusal the app explains has a `code` from `coded.SIMULATION_REFUSAL_CODES` and `params`
    (backlog #212); every other one has `code` None and is text only."""

    def __init__(self, text: str, code: str | None = None, params: dict | None = None):
        super().__init__(text)
        require_code(code, SIMULATION_REFUSAL_CODES, "simulation refusal")
        self.text, self.code, self.params = text, code, dict(params or {})

    def coded(self) -> Coded | None:
        return None if self.code is None else Coded(self.code, self.params, self.text)


@dataclass(frozen=True)
class Band:
    baseline: float
    p10: float
    p50: float
    p90: float
    mean: float


# Working rule, not a sourced line (backlog #31; backlog #84 asks unsourced lines to say so): a
# reader acts on a 10% gap between the average and the typical value per share. No source sets a
# line; Damodaran's "Probabilistic Approaches" shows a simulation's mean and median side by side.
SKEW_GAP = 0.10
# the line is included: a gap a hair under it in binary (3.30 against 3.00) still fires
_AT_LINE = 1 - 1e-9
_SKEW_WHY = (
    "Value rises faster when the discount rate falls than it drops when the rate rises, so a few "
    "samples far out pull the average {way}. p50 is the typical value; the average is the "
    "probability-weighted one."
)


def skew_note(band: Band) -> str | None:
    """A sentence when value per share's average is far from its middle (p50), else None.

    Both are stored numbers; the gap is for display and feeds nothing (backlog #31). On a band
    above zero the line is SKEW_GAP of p50 and the gap is a percent of p50; on a band reaching
    zero or below a percent of a middle near zero means nothing, so the line is SKEW_GAP of the
    p10–p90 width and the sentence gives the two values only."""
    gap = band.mean - band.p50
    way = "up" if gap > 0 else "down"
    values = f"(%s) is %s the middle value (p50, {band.p50:,.2f})"
    if band.p10 > 0:
        if abs(gap) < SKEW_GAP * band.p50 * _AT_LINE:
            return None
        where = f"{abs(band.mean / band.p50 - 1):.1%} {'above' if gap > 0 else 'below'}"
        head = "The average value per share " + values % (f"{band.mean:,.2f}", where) + "."
    else:
        if abs(gap) < SKEW_GAP * (band.p90 - band.p10) * _AT_LINE or gap == 0:
            return None
        head = (
            "The average value per share "
            + values % (f"{band.mean:,.2f}", "far from")
            + f" on a range that reaches zero or below (p10 {band.p10:,.2f})."
        )
    return head + " " + _SKEW_WHY.format(way=way)


def _check_samples(inp: Inputs, n: int) -> None:
    """Stop the run if any sample has an impossible driver or a rate the terminal value can't use.

    Dropping such samples would bias the percentiles; the user narrows the range instead.
    """
    problems = []
    for name, test in (
        ("operating_margin", lambda v: (v <= MARGIN_BOUNDS[0]) | (v >= MARGIN_BOUNDS[1])),
        ("capex_pct", lambda v: v < 0),
        # revenue starts positive, so revenue at or below zero needs a growth of −100% or less
        # somewhere (a level shock's multiplier at or below zero shows up here, M6)
        ("revenue_growth", lambda v: (v <= -1) | ~np.isfinite(v)),
    ):
        bad = np.zeros(n, dtype=bool)
        for v in inp.driver[name]:
            bad |= np.broadcast_to(test(np.asarray(v)), (n,))
        if bad.any():
            problems.append(f"{int(bad.sum())} samples give an impossible {name}")
    one = inp.one
    last = dcf.discount_rates(inp)[-1]
    # both terminal rules need Y5's rate above terminal growth: the perpetuity behind either one
    # converges only there (Decision 4; backlog #79, owner decision)
    floor = one["terminal_growth"]
    bad = np.broadcast_to(np.asarray(last) <= floor, (n,))
    if bad.any():
        problems.append(f"{int(bad.sum())} samples put Y5's discount rate at or below {floor:.2%}")
    if problems:
        raise SimulationError(f"of {n} samples: " + "; ".join(problems))


BAND_NOTE = "band = shock-size uncertainty only; baseline drivers not sampled"
RATES_CLEAN = (
    "rate check: no sample has a cost of equity at or below the risk-free rate or a discount rate "
    "at or below zero"
)
P90_SHARE, P50_SHARE = 0.10, 0.50  # past these shares, samples in the upper tail set p90 / p50
# A sample counts as on the floor within this much (backlog #93): a shift of exactly −β × ERP
# can land (rf + β·ERP) + shift a few units of rounding (about 1e-17) above rf. 1e-12 is a
# hundred-millionth of a basis point, far below any rate a shock can name (its unit is 1 bp).
RATE_TOLERANCE = 1e-12


def simulation_notes(warnings: list[str]) -> str:
    """A simulation's stored notes: the band note, then the rate-check lines or the clean line.
    `save_simulation` stores it and `reproduce_simulation` rebuilds it (backlog #93)."""
    return "\n".join([BAND_NOTE, *(warnings or [RATES_CLEAN])])


def rate_warnings(shocked: Inputs, n: int) -> list[str]:
    """One line per rate check that some sample fails, in any forecast period (backlog #90).

    A cost of equity at or below the risk-free rate is a negative risk premium, which CAPM rules
    out for a beta above zero; a discount rate at or below zero values money later at least as
    much as money now. Neither stops the run: the value exists, but the shock range is almost
    certainly typed too wide.
    """
    shocks_advice = "check the risk-premium shocks' ranges"
    one = shocked.one
    no_premium = one["beta"] * one["erp"] <= 0  # the run itself has none: not the shocks' fault
    checks: tuple[tuple[list, float, str, str, str], ...] = (
        (
            dcf.costs_of_equity(shocked),
            one["risk_free"],
            "put the cost of equity at or below the risk-free rate, a negative risk premium,",
            "CAPM rules that out for a company with a beta above zero",
            "the run's own beta × ERP is at or below zero, so check the beta and the ERP first"
            if no_premium
            else shocks_advice,
        ),
        (
            dcf.discount_rates(shocked),
            0.0,
            "put the discount rate (WACC) at or below zero",
            "money later would be worth as much as or more than money now",
            shocks_advice,
        ),
    )
    # Y5's WACC at or below zero only shows here when terminal growth is at or below zero too:
    # above that, _check_samples has already stopped the run
    if shocked.wacc_override is not None:
        # WACC set directly (a what-if child): the cost of equity no longer enters the value, and
        # no risk-premium shock reaches this far (backlog #212), so only the rate is checked
        checks = checks[1:]
    out = []
    for rates, floor, what, why, advice in checks:
        bad = [np.broadcast_to(np.asarray(r) <= floor + RATE_TOLERANCE, (n,)) for r in rates]
        failing = int(np.logical_or.reduce(bad).sum())
        if not failing:
            continue
        periods = ", ".join(p for p, b in zip(shocked.periods, bad, strict=True) if b.any())
        share = failing / n
        line = (
            f"{failing:,} of {n:,} samples ({share:.1%}) {what} in {periods}. {why[0].upper()}"
            f"{why[1:]}: {advice}."
        )
        tail = "p50" if share >= P50_SHARE else "p90" if share >= P90_SHARE else None
        if tail:
            line += (
                f" That many can set the {tail} of value: lower rates raise the value of positive "
                "cash flows."
            )
        out.append(line)
    return out


def _shocked(rows, shock_list: list[Shock], n: int, seed: int) -> tuple[Inputs, Inputs]:
    """The run's inputs and, drawn once from the seed, the shocked inputs of every sample."""
    base_inputs = dcf.inputs(rows)
    _refuse_premium_on_set_wacc(base_inputs, shock_list)  # a coded refusal first (backlog #229)
    if n < 1:
        raise SimulationError("need at least one sample")
    rng = np.random.Generator(np.random.PCG64(seed))
    z = rng.standard_normal((n, len(shock_list)))
    magnitudes = [fm.split_normal(s.low, s.base, s.high, z[:, i]) for i, s in enumerate(shock_list)]
    return base_inputs, shocks.apply(base_inputs, shock_list, magnitudes)


def _refuse_premium_on_set_wacc(inp: Inputs, shock_list: list[Shock]) -> None:
    """A run with WACC set directly (a what-if child, backlog #171) takes no risk-premium shock:
    the shock moves the cost of equity, which no longer enters the discount rate, so the band
    would leave out the shock the user asked for (backlog #212). Refused before any sample."""
    premium = [s.shock_id for s in shock_list if s.driver == "risk_premium"]
    if inp.wacc_override is None or not premium:
        return
    raise SimulationError(
        f"this run's WACC is set directly at {inp.wacc_override:.2%}, so a risk-premium shock "
        f"({', '.join(premium)}) would move nothing: the cost of equity no longer sets the "
        "discount rate. Drop the shock, or simulate the run the what-if started from.",
        code="wacc_set_with_risk_premium_shock",
        params={"wacc": inp.wacc_override, "shock_ids": premium},
    )


def simulate_checked(
    rows, shock_list: list[Shock], n: int = DEFAULT_SAMPLES, seed: int = 0
) -> tuple[dict[tuple[str, str], Band], list[str]]:
    """The bands of `simulate` and the rate warnings of the same samples."""
    base_inputs, shocked = _shocked(rows, shock_list, n, seed)
    _check_samples(shocked, n)
    baseline = dcf.compute(base_inputs)
    valuation = dcf.compute(shocked)

    out = {}

    def band(key, base_value, samples):
        values = np.broadcast_to(np.asarray(samples, dtype=float), (n,))
        p10, p50, p90 = np.percentile(values, [10, 50, 90])
        out[key] = Band(float(base_value), float(p10), float(p50), float(p90), float(values.mean()))

    for line in LINES:
        for i, period in enumerate(baseline.periods):
            band((line, period), baseline.lines[line][i], valuation.lines[line][i])
    for name in SINGLES:
        band((name, SINGLE), getattr(baseline, name), getattr(valuation, name))
    return out, rate_warnings(shocked, n)


def sample_lines(
    rows, shock_list: list[Shock], n: int = DEFAULT_SAMPLES, seed: int = 0
) -> dict[tuple[str, str], np.ndarray]:
    """Every sample's revenue and EBIT per forecast period, as `simulate` draws them (M9 applies
    the baseline's past errors to each sample). No shocks gives the baseline n times."""
    _, shocked = _shocked(rows, shock_list, n, seed)
    _check_samples(shocked, n)
    valuation = dcf.compute(shocked)
    return {
        (line, period): np.broadcast_to(np.asarray(valuation.lines[line][i], dtype=float), (n,))
        for line in ("revenue", "ebit")
        for i, period in enumerate(valuation.periods)
    }


def simulate(
    rows, shock_list: list[Shock], n: int = DEFAULT_SAMPLES, seed: int = 0
) -> dict[tuple[str, str], Band]:
    """p10/p50/p90 and mean of each output over n shocked samples, next to the baseline."""
    return simulate_checked(rows, shock_list, n, seed)[0]


# -- shocks from a file ------------------------------------------------------------------------

SHOCK_FIELDS = (
    "shock_id event_id driver low base high start_period horizon decay source rationale".split()
)
OPTIONAL_FIELDS = ("basis",)  # a file or row without it holds growth shocks (M6)


def load_shocks(path: Path) -> list[Shock]:
    """Shocks from a CSV with SHOCK_FIELDS as columns; a bad row is an error, never skipped."""
    out = []
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        missing = set(SHOCK_FIELDS) - set(reader.fieldnames or [])
        if missing:
            raise SimulationError(f"{path.name}: missing columns {sorted(missing)}")
        for line, row in enumerate(reader, start=2):
            try:
                fields = {k: (row[k] or "").strip() for k in SHOCK_FIELDS}
                fields |= {k: row[k].strip() for k in OPTIONAL_FIELDS if row.get(k)}
                out.append(Shock(**fields | {"event_id": fields["event_id"] or None}))
            except ValueError as e:
                raise SimulationError(f"{path.name} line {line}: {e}") from e
    if len({s.shock_id for s in out}) != len(out):
        raise SimulationError(f"{path.name}: duplicate shock_id")
    return out


# -- storage -----------------------------------------------------------------------------------


def _currency(conn: sqlite3.Connection) -> str:
    units = {
        r["unit"]
        for r in conn.execute("SELECT unit FROM concepts WHERE canonical_name = 'revenue'")
    }
    if len(units) != 1:
        raise SimulationError(f"revenue concepts must share one currency, got {sorted(units)}")
    return units.pop()


def save_simulation(
    conn: sqlite3.Connection,
    run_id: str,
    shock_list: list[Shock],
    n: int = DEFAULT_SAMPLES,
    seed: int | None = None,
) -> str:
    """Simulate a stored run under the shocks and store it all in one transaction; its id."""
    if seed is None:
        seed = secrets.randbits(63)  # OS entropy, as in the pipeline (orchestration.graph.start)
    bands, warnings = simulate_checked(load_assumptions(conn, run_id), shock_list, n, seed)
    count = conn.execute("SELECT COUNT(*) FROM simulations WHERE run_id = ?", (run_id,)).fetchone()[
        0
    ]
    sim_id = f"{run_id}_sim{count + 1}"
    with conn:
        conn.execute(
            "INSERT INTO simulations (sim_id, run_id, seed, n_samples, code_version, "
            "shocks_sha256, currency, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                sim_id,
                run_id,
                seed,
                n,
                code_version(),
                shocks.shocks_sha256(shock_list),
                _currency(conn),
                simulation_notes(warnings),
            ),
        )
        for position, s in enumerate(shock_list):
            shock_id = f"{sim_id}:{s.shock_id}"
            conn.execute(
                "INSERT INTO shocks (shock_id, run_id, event_id, driver, low, base, high, "
                "start_period, horizon, decay, source, rationale, basis) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    shock_id,
                    run_id,
                    s.event_id,
                    s.driver,
                    s.low,
                    s.base,
                    s.high,
                    s.start_period,
                    s.horizon,
                    s.decay,
                    s.source,
                    s.rationale,
                    s.basis,
                ),
            )
            conn.execute(
                "INSERT INTO simulation_shocks (sim_id, shock_id, position) VALUES (?, ?, ?)",
                (sim_id, shock_id, position),
            )
        conn.executemany(
            "INSERT INTO simulation_outputs (sim_id, name, period, baseline, p10, p50, p90, mean) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (sim_id, name, period, b.baseline, b.p10, b.p50, b.p90, b.mean)
                for (name, period), b in bands.items()
            ],
        )
    return sim_id


def load_simulation_shocks(conn: sqlite3.Connection, sim_id: str) -> list[Shock]:
    rows = conn.execute(
        "SELECT s.* FROM simulation_shocks ss JOIN shocks s USING (shock_id) "
        "WHERE ss.sim_id = ? ORDER BY ss.position",
        (sim_id,),
    ).fetchall()
    prefix = f"{sim_id}:"
    return [
        Shock(
            **{k: r[k] for k in (*SHOCK_FIELDS, *OPTIONAL_FIELDS)}
            | {"shock_id": r["shock_id"].removeprefix(prefix)}
        )
        for r in rows
    ]


def load_bands(conn: sqlite3.Connection, sim_id: str) -> dict[tuple[str, str], Band]:
    return {
        (r["name"], r["period"]): Band(r["baseline"], r["p10"], r["p50"], r["p90"], r["mean"])
        for r in conn.execute("SELECT * FROM simulation_outputs WHERE sim_id = ?", (sim_id,))
    }


@dataclass(frozen=True)
class SimReproduction:
    sim_id: str
    outputs_checked: int
    mismatches: list[str]
    # False for a simulation stored before v0.5.5, whose notes hold no rate check (backlog #93)
    rates_checked: bool = True

    @property
    def ok(self) -> bool:
        return not self.mismatches


def reproduce_simulation(conn: sqlite3.Connection, sim_id: str) -> SimReproduction:
    """Run a stored simulation again from its run's rows, its shocks and its seed; compare."""
    sim = conn.execute("SELECT * FROM simulations WHERE sim_id = ?", (sim_id,)).fetchone()
    if sim is None:
        raise SimulationError(f"No simulation {sim_id}")
    shock_list = load_simulation_shocks(conn, sim_id)
    mismatches = []
    if shocks.shocks_sha256(shock_list) != sim["shocks_sha256"]:
        mismatches.append("shocks differ from the ones simulated (hash)")
    stored = load_bands(conn, sim_id)
    now, warnings = simulate_checked(
        load_assumptions(conn, sim["run_id"]), shock_list, sim["n_samples"], sim["seed"]
    )
    if set(stored) != set(now):
        mismatches.append("different outputs")
    for key in sorted(set(stored) & set(now)):
        for field in ("baseline", "p10", "p50", "p90", "mean"):
            a, b = getattr(stored[key], field), getattr(now[key], field)
            if abs(a - b) > CENT:
                mismatches.append(f"{key[0]} {key[1]} {field}: stored {a}, now {b}")
    rates_checked = _rate_lines_stored(sim["notes"])
    if rates_checked:
        mismatches += _notes_mismatches(sim["notes"], simulation_notes(warnings))
    return SimReproduction(sim_id, len(stored), mismatches, rates_checked)


def _rate_lines_stored(notes: str | None) -> bool:
    """Whether stored notes hold a rate check: any line after the band note (v0.5.5 on). The rule
    `sim_report._warnings` uses for "Not checked"."""
    return bool([line for line in (notes or "").split("\n") if line][1:])


def _notes_mismatches(stored: str, now: str) -> list[str]:
    """One line per note line only in the stored text, then one per line only in today's. The
    texts are compared whole and in order first, so a reorder alone still fails."""
    if stored == now:
        return []
    a, b = stored.split("\n"), now.split("\n")
    out = [f"rate check stored: {line}" for line in dict.fromkeys(a) if line not in b]
    out += [f"rate check now: {line}" for line in dict.fromkeys(b) if line not in a]
    return out or ["rate check: the stored note lines are in another order or repeated"]
