"""From point-in-time facts and market data to the assumption rows of a baseline DCF (Decision 4).

Every number a run uses becomes an assumption row with its rule, tags and filings in `method`, so
dcf.value() can value the run from its rows alone and any number traces back to a filing. The
rules are the owner decisions of the build plan (M2, D2-D8, D11) and are the same for every
company: there are no per-company exceptions.

- History rows (`history:<item>`) hold the reported values the drivers are computed from.
- Fallbacks (D8) apply only when the primary item is missing; if both are missing the run fails,
  naming the item, the period and every alternative tried.
- Optional items (securities, leases, commercial paper) missing near the balance date count as
  zero, with a warning; required ones fail the run.
"""

import csv
import math
import re
import sqlite3
import warnings
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from domains.analysis import dcf
from domains.analysis import financial_math as fm
from domains.analysis import sources as src
from domains.analysis.coded import (
    ENGINE_REFUSAL_CODES,
    FILING_REFUSAL_CODES,
    ZERO_DIVISOR_ITEMS,
    ZERO_DIVISOR_PERIOD_KINDS,
    ZERO_DIVISOR_RATIOS,
    Coded,
    coded_warnings,
    pass_on,
    require_code,
)
from domains.analysis.dcf import QUARTERS, SEED, YEARS
from domains.analysis.misdated_facts import is_misdated
from domains.analysis.reading_rules import READING_RULES_VERSION
from domains.analysis.schemas import SINGLE, Assumption
from domains.analysis.statutory_tax import StatutoryRateError, statutory_rate
from domains.fundamentals.concepts import concept_map_sha256
from domains.fundamentals.facts import (
    MeaningChange,
    dating_changes,
    fact_moment,
    filing_dates,
    get_facts,
    mixes_meanings,
    rounding_unit,
    same_filing_annual_comparisons,
    state_for_change,
    tag_meaning_changes,
)
from domains.fundamentals.quality import CONSISTENCY_TOLERANCE
from domains.fundamentals.schemas import MINUEND_WORDS, Fact
from domains.fundamentals.universe import FISCAL_YEARS, SUPPORTED_FROM
from domains.market.coverage import run_covered_through
from domains.market.erp import equity_risk_premium
from domains.market.prices import MARKET_INDEX, PricePoint, aligned_weekly_returns, raw_close
from domains.market.prices import split_factor as price_split_factor
from domains.market.store import MarketDataError, loaded_fetch
from domains.market.yields import RISK_FREE_SERIES, risk_free_rate
from shared_kernel.calendar import case_today
from shared_kernel.database import one_row

USER_ASSUMPTIONS_PATH = Path(__file__).parent / "user_assumptions.csv"
# A choice added later needs a rule for runs made before it: see CHOICES_ADDED_LATER in runs.py.
USER_CHOICES = {
    "erp_method": {"historical_geometric"},
    "erp_first_year": None,  # a year
    "terminal_growth_method": {"risk_free"},
    "terminal_method": {"value_driver_ronic_wacc"},  # M4; runs without it are Gordon on FCFF
}

HISTORY_YEARS = 3
HISTORY_QUARTERS = 12
MIN_QUARTERS_PER_LABEL = 2
BETA_WEEKS = 104  # 2 years of weekly returns (D6)
COMPONENT_MAX_AGE = timedelta(days=370)  # a balance older than this before the balance date is 0
# Stale fundamentals (backlog #342): warn when the newest quarter ended longer ago than the next
# report's deadline allows. US SEC large accelerated filer deadlines: 40 days for a 10-Q (Form 10-Q,
# General Instruction A.1) and 60 for a 10-K (Form 10-K, General Instruction A(2)(a)); a deadline on
# a weekend or holiday moves to the next business day (Exchange Act Rule 0-3). After a third quarter
# the next report is the 10-K, which covers the fourth quarter. Working rules, Warren's own; a
# non-US source would bring its own deadlines.
QUARTER_DAYS = 92
LONG_QUARTER_DAYS = 98  # a 14-week fourth quarter in a 53-week year (JNJ FY2015)
DEADLINE_10Q_DAYS = 40
DEADLINE_10K_DAYS = 60
DEADLINE_SLACK_DAYS = 3
STALE_AFTER = timedelta(days=QUARTER_DAYS + DEADLINE_10Q_DAYS + DEADLINE_SLACK_DAYS)  # 135
STALE_AFTER_Q3 = timedelta(days=LONG_QUARTER_DAYS + DEADLINE_10K_DAYS + DEADLINE_SLACK_DAYS)  # 161
# A late-filing notice (Form NT 10-Q or NT 10-K, Exchange Act Rule 12b-25(b)) gives 5 or 15 more
# days, and a report filed within them counts as on time. The lines above do not add them: the
# stale lesson names the case instead (backlog #352).
NT_EXTENSION_10Q_DAYS = 5
NT_EXTENSION_10K_DAYS = 15
ANNUAL_MIN_DAYS = 300  # a flow longer than this is a fiscal year's (52 or 53 weeks)
TAX_RATE_BOUNDS = (0.0, 0.5)
# At or below this three-year pretax margin the effective tax rate means little, and the run uses
# the statutory rate instead (backlog #385). A working rule, not a sourced line.
PRETAX_MARGIN_FLOOR = 0.01
TAX_JURISDICTION = "US"  # every Phase 1 company files with the SEC as a US company
COST_OF_DEBT_BOUNDS = (0.0, 0.15)
SHARES_TOLERANCE = 0.10  # cover-page vs diluted shares
SHARE_SCALES = (1_000, 1_000_000)  # the steps between units a filing states (thousands, millions)
TERMINAL_SPREAD_WARNING = 0.03  # WACC − terminal growth below this: the terminal value dominates
MARGIN_SIGMAS = 2
ERP_INFO_FIRST_YEARS = (1999, 2009)  # alternative windows, shown for information only

# Alternatives, in order: the first whose items are all reported is used (D8).
CHAINS: dict[str, list[tuple[str, ...]]] = {
    "ebit": [("operating_income",), ("pretax_income", "interest_expense")],
    "d_and_a": [("depreciation_amortization",), ("depreciation", "amortization_intangibles")],
    "pretax": [
        ("pretax_income",),
        ("pretax_income_domestic", "pretax_income_foreign"),
        ("net_income_including_nci", "income_tax_expense"),
    ],
    "interest": [("interest_expense",), ("interest_paid",)],
    "revenue": [("revenue",)],
    "capex": [("capex",)],
    "tax": [("income_tax_expense",)],
}
BALANCE_ITEMS = (
    "current_assets",
    "current_liabilities",
    "cash",
    "marketable_securities_current",
    "marketable_securities_noncurrent",
    "other_short_term_investments",
    "debt_current",
    "debt_noncurrent",
    "short_term_borrowings",
    "commercial_paper",
    "finance_lease_liabilities",
    "minority_interest",
)
# What D3 subtracts from debt: cash and every marketable security, current and non-current.
CASH_ITEMS = (
    "cash",
    "marketable_securities_current",
    "marketable_securities_noncurrent",
    "other_short_term_investments",
)
REQUIRED_BALANCE = {"current_assets", "current_liabilities", "cash"}
SHARE_ITEMS = ("shares_outstanding", "diluted_shares")
ITEMS = sorted({n for chain in CHAINS.values() for alt in chain for n in alt})
# Read only to check whether short-term borrowings already include the current portion of
# long-term debt (backlog #408); never counted, so not a balance item.
CHECK_ITEMS = ("debt_current_total",)
# Added to interest in the cost of debt where the map reads it (backlog #497): Walmart's finance-
# lease interest, which its debt-only interest line leaves out while its debt includes the leases.
# Like a check item, read only when the map in force has it.
LEASE_INTEREST = "finance_lease_interest"
# Cash paid for interest on debt, before any interest is capitalised (backlog #527): Microsoft's
# interest expense is net of the interest it capitalises and it tags no capitalised amount, so its
# cost of debt reads this, plus its finance-lease interest, in place of the expense.
PAID_ON_DEBT = "interest_paid_on_debt"
# Interest capitalised into assets under construction (backlog #533): ExxonMobil's interest expense
# is net of it and it files the amount, so its cost of debt adds it back (interest incurred); J&J
# too from backlog #540.
CAPITALISED = "interest_capitalized"
# Interest expense that is not on debt (backlog #533, analyst): ExxonMobil's interest expense holds
# it (its segment note: "non-debt-related interest expense", 300M FY2025) and it files the amount,
# so its cost of debt takes it out.
NON_DEBT = "interest_not_on_debt"
# The gain or loss on paying debt off before maturity (backlog #610): Coca-Cola records it in its
# interest expense line and files the amount, so its cost of debt takes it out. A gain is
# positive. A fact listed in misdated_facts.csv (a filing put it under the wrong year) is left out.
EXTINGUISHMENT = "debt_extinguishment_in_interest"
# Interest tags that by their GAAP definition hold debt interest only, so a finance-lease interest
# read apart can be added to them without counting it twice (backlog #527)
DEBT_ONLY_INTEREST_TAGS = frozenset({"us-gaap:InterestExpenseDebt"})
OPTIONAL_ITEMS = (
    *CHECK_ITEMS,
    LEASE_INTEREST,
    PAID_ON_DEBT,
    CAPITALISED,
    NON_DEBT,
    EXTINGUISHMENT,
)
ITEMS += [*BALANCE_ITEMS, *SHARE_ITEMS, *OPTIONAL_ITEMS]


class EngineError(ValueError):
    """A run can't be built: a required input is missing or the data breaks an invariant.

    A refusal a student's run can reach has a `code` from `coded.ENGINE_REFUSAL_CODES` and
    `params` (backlog #376); every other one has `code` None and is text only.

    `accessions` are the filings behind a refusal that names a filed figure (backlog #509): set
    where the engine refuses, or for a missing line by `_build_inputs` from the run's history
    (None until then), and turned into the `filings` param by `build_inputs`, which can look up
    each filing's form and link. An attribute, not a param, so the callers that read `_balance`'s
    or `_operating_nwc`'s params into chart notes see them unchanged. `cik` is the company's,
    set by `_build_inputs` on every refusal out of its steps, so the filings are looked up for the
    company the run read (backlog #513); internal too."""

    def __init__(
        self,
        text: str,
        code: str | None = None,
        params: dict | None = None,
        accessions: list[str] | None = None,
    ):
        super().__init__(text)
        require_code(code, ENGINE_REFUSAL_CODES, "engine refusal")
        self.text, self.code, self.params = text, code, dict(params or {})
        self.accessions = accessions
        self.cik: str | None = None

    def coded(self) -> Coded | None:
        return None if self.code is None else Coded(self.code, self.params, self.text)


# -- user assumptions --------------------------------------------------------------------------


@dataclass(frozen=True)
class UserChoice:
    name: str
    value: str
    set_by: str
    set_on: str
    note: str

    def as_assumption(self) -> Assumption:
        try:
            number = float(self.value)
        except ValueError:
            number = None
        return Assumption(
            name=self.name,
            period=SINGLE,
            value=number,
            source="user",
            method=f"{self.value}: set by {self.set_by} on {self.set_on}. {self.note}",
        )

    @classmethod
    def from_assumption(cls, row: Assumption) -> "UserChoice":
        """The choice a run stored, read back from its row: the inverse of `as_assumption`."""
        match = _CHOICE_METHOD.fullmatch(row.method)
        if row.source != "user" or match is None:
            raise EngineError(f"{row.name}: not a stored choice of the owner ({row.method!r})")
        return cls(row.name, **match.groupdict())


# as_assumption's method text; the first " on <date>. " ends the name, so a note may hold dates
_CHOICE_METHOD = re.compile(
    r"(?P<value>.+?): set by (?P<set_by>.+?) on (?P<set_on>\d{4}-\d{2}-\d{2})\. (?P<note>.*)",
    re.DOTALL,
)


def load_user_assumptions(path: Path = USER_ASSUMPTIONS_PATH) -> dict[str, UserChoice]:
    """The owner's choices; a missing, unknown or invalid one is an error, never a default."""
    choices = {}
    with open(path, newline="") as f:
        for line, row in enumerate(csv.DictReader(f), start=2):
            if None in row or None in row.values():
                raise EngineError(f"{path.name} line {line}: wrong number of fields")
            choice = UserChoice(**{k: v.strip() for k, v in row.items()})
            if choice.name not in USER_CHOICES:
                raise EngineError(f"{path.name} line {line}: unknown assumption {choice.name}")
            allowed = USER_CHOICES[choice.name]
            if allowed is None and not choice.value.isdigit():
                raise EngineError(f"{path.name} line {line}: {choice.name} must be a year")
            if allowed is not None and choice.value not in allowed:
                raise EngineError(
                    f"{path.name} line {line}: {choice.name} must be one of {allowed}"
                )
            if not (choice.set_by and choice.set_on):
                raise EngineError(f"{path.name} line {line}: {choice.name} needs set_by and set_on")
            # a run stores the choice as text that UserChoice.from_assumption must read back
            try:
                date.fromisoformat(choice.set_on)
            except ValueError:
                raise EngineError(
                    f"{path.name} line {line}: set_on must be a date like 2026-10-26"
                ) from None
            if " on " in choice.set_by or ": set by " in choice.set_by:
                raise EngineError(
                    f"{path.name} line {line}: set_by can't hold ' on ' or ': set by '"
                )
            choices[choice.name] = choice
    missing = sorted(set(USER_CHOICES) - set(choices))
    if missing:
        raise EngineError(f"{path.name}: the owner has not set {missing}")
    return choices


# -- point-in-time history ---------------------------------------------------------------------


def _tag(fact: Fact) -> str:
    return fact.xbrl_concept.replace("us-gaap:", "").replace("dei:", "")


def trace(fact: Fact) -> str:
    """Item, tag, period and filing of one fact: enough to find it in EDGAR."""
    source = fact.accession_no or "derived from " + ", ".join(fact.inputs)
    if fact.one_basis:  # backlog #264
        source += " (year and year-to-date taken on one basis: a newer version of one was restated)"
    if fact.narrower_tag:  # backlog #324
        source += (
            f" (worked out on the year's tag: its own filing gives the quarter only under "
            f"{fact.narrower_tag.replace('us-gaap:', '')}, a tag ranked below it)"
        )
    if fact.kept_on_own_tag is not None:  # backlog #336
        source += (
            f" (kept as filed under a tag ranked below the year's "
            f"{fact.kept_on_own_tag.year_tag.replace('us-gaap:', '')}: on its own tag "
            f"{MINUEND_WORDS.get(fact.kept_on_own_tag.minuend, 'the year')} less the earlier "
            f"periods is {fact.kept_on_own_tag.on_own_tag:,.0f})"
        )
    return f"{fact.canonical_name} [{_tag(fact)}] {fact.period_end} {source}"


def basis_kind(fact: Fact) -> str:
    """Which basis a quarter fact the run reads sits on (backlog #279), from the flags
    `get_facts(one_basis=True)` sets:

    - `first_filed`: put back on the basis it was first filed on, because a newer version of an
      input was restated (#264 rule 3);
    - `restated`: on a newer basis than first filed (a restated reported quarter, a derivation
      from restated inputs only, or #264 rule 2);
    - `no_basis`: derived from restated and unrestated inputs and left so;
    - `unchanged`: not refiled, no second version public by the as-of date; it may still be on
      the old basis (analyst, #279 review).

    `restated` is Warren's name (`Fact.restated`); text a student reads says "recast".
    """
    if fact.one_basis:
        return "restated" if fact.restated else "first_filed"
    if fact.mixed_vintage:
        return "no_basis"
    return "restated" if fact.restated else "unchanged"


def two_bases(kinds: Iterable[str]) -> bool:
    """Facts sit on two bases when one was kept as first reported while another is recast, or one
    is on no basis (backlog #279). `unchanged` alone never makes a split: no filing public by the
    as-of date says which basis it is on, so a note lists it apart as `not_refiled`."""
    kinds = set(kinds)
    return {"first_filed", "restated"} <= kinds or "no_basis" in kinds


@dataclass(frozen=True)
class Resolved:
    value: float
    method: str  # which alternative, with each fact's trace
    fallback: bool
    facts: tuple[Fact, ...] = ()  # the facts summed, for the row's sources (backlog #175)


def resolve(chain: str, get: Callable[[str], Fact | None], where: str) -> Resolved:
    alternatives = CHAINS[chain]
    for i, items in enumerate(alternatives):
        facts = [f for f in (get(item) for item in items) if f is not None]
        if len(facts) == len(items):  # every item of the alternative is reported
            method = "; ".join(map(trace, facts))
            if i:
                method = f"fallback: {' + '.join(items)} = {method}"
            return Resolved(sum(f.value for f in facts), method, fallback=i > 0, facts=tuple(facts))
    tried = " | ".join(" + ".join(items) for items in alternatives)
    raise EngineError(
        f"{chain} for {where}: none of the alternatives is reported ({tried})",
        code="flow_item_not_reported",
        params={"item": chain, **where_params(where), "tried": [list(a) for a in alternatives]},
    )


def where_params(where: str) -> dict:
    """A refusal's period as params (backlog #376): "FY2020" or "FY2020 Q3" gives `fiscal_year`
    and `quarter` (None for a year), so the app never translates the English label."""
    match = re.fullmatch(r"FY(\d{4})(?: Q([1-4]))?", where)
    if not match:  # a slip in Warren's code, kept under python -O (backlog #522)
        raise RuntimeError(f"unreadable refusal period {where!r}")
    return {"fiscal_year": int(match[1]), "quarter": int(match[2]) if match[2] else None}


def fact_accessions(*facts: Fact | None) -> list[str]:
    """The filings behind facts, each once in order (backlog #509): a reported fact's own, a
    derived one's inputs (Q4 = year − nine months has no filing of its own)."""
    out: list[str] = []
    for fact in facts:
        if fact is None:
            continue
        for accession in [fact.accession_no] if fact.accession_no else fact.inputs:
            if accession not in out:
                out.append(accession)
    return out


@dataclass
class History:
    quarterly: dict[tuple[str, int, str], Fact]
    annual: dict[tuple[str, int], Fact]
    instants: dict[str, list[Fact]]  # balance-sheet facts by item, oldest first

    def quarter(self, fiscal_year: int, period: str) -> Callable[[str], Fact | None]:
        return lambda item: self.quarterly.get((item, fiscal_year, period))

    def year(self, fiscal_year: int) -> Callable[[str], Fact | None]:
        return lambda item: self.annual.get((item, fiscal_year))

    def on(self, item: str, day: date) -> Fact | None:
        """The balance of an item dated exactly `day`, if one was filed by the run's date."""
        return next((f for f in self.instants.get(item, []) if f.period_end == day), None)

    def latest_before(self, item: str, day: date) -> Fact | None:
        """The newest balance of an item dated on or before `day` and within a year of it."""
        facts = [f for f in self.instants.get(item, []) if f.period_end <= day]
        if not facts or facts[-1].period_end < day - COMPONENT_MAX_AGE:
            return None
        return facts[-1]


def load_history(conn: sqlite3.Connection, cik: str, as_of: date) -> History:
    # a check item (and the lease interest, #497) is read only when the map in force has it: a
    # rebuild through a map made before the item existed reads what that map read (backlog #408)
    mapped = {r[0] for r in conn.execute("SELECT DISTINCT canonical_name FROM concepts")}
    items = [i for i in ITEMS if i not in OPTIONAL_ITEMS or i in mapped]
    quarterly = get_facts(conn, cik, items, as_of, frequency="quarterly", one_basis=True)
    annual = get_facts(conn, cik, items, as_of, frequency="annual")
    instants: dict[str, list[Fact]] = defaultdict(list)
    for f in sorted(quarterly + annual, key=lambda f: f.period_end):
        if f.period_start is None and (
            not instants[f.canonical_name]
            or (instants[f.canonical_name][-1].period_end != f.period_end)
        ):
            instants[f.canonical_name].append(f)
    # every fact the facts layer gives here has a fiscal year and period (ingest sets them
    # together); one without could never be looked up by year, so leaving it out reads the same
    return History(
        quarterly={
            (f.canonical_name, f.fiscal_year, f.fiscal_period): f
            for f in quarterly
            if f.fiscal_year is not None and f.fiscal_period is not None
        },
        annual={(f.canonical_name, f.fiscal_year): f for f in annual if f.fiscal_year is not None},
        instants=dict(instants),
    )


def quarter_label(fiscal_year: int, quarter: int) -> str:
    return f"FY{fiscal_year}Q{quarter}"


def step_quarter(fiscal_year: int, quarter: int, step: int) -> tuple[int, int]:
    index = fiscal_year * 4 + (quarter - 1) + step
    return index // 4, index % 4 + 1


# -- the run -----------------------------------------------------------------------------------


@dataclass
class EngineResult:
    ticker: str
    cik: str
    as_of: date
    assumptions: list[Assumption] = field(default_factory=list)
    notes: list[Coded] = field(default_factory=list)  # warnings as codes (backlog #172)
    snapshot: dict = field(default_factory=dict)  # data the run was built from (hashes, ids)
    sources: dict[tuple[str, str], list[dict]] = field(default_factory=dict)  # by row (#175)
    # each revenue fact the run reads, by part then period label; never stored (#297)
    revenue_read: dict[str, dict[str, Fact]] = field(default_factory=dict, repr=False)
    seed_years_times_share: list[int] = field(default_factory=list, repr=False)

    def read(self, part: str, label: str, fact: Fact) -> None:
        self.revenue_read.setdefault(part, {})[label] = fact

    @property
    def warnings(self) -> list[str]:
        """The warnings' English texts, in order (as stored in `runs.notes`)."""
        return [n.text for n in self.notes]

    def warn(self, code: str, params: dict, text: str) -> None:
        self.notes.append(Coded(code, params, text))

    def add(
        self,
        name: str,
        value: float,
        method: str,
        period: str = SINGLE,
        *,
        sources: list[dict],
    ) -> float:
        """Add a computed row with its sources (backlog #175): every row names what it was made
        from, so the caller must say."""
        self.assumptions.append(
            Assumption(name=name, period=period, value=value, source="computed", method=method)
        )
        self._put(name, period, sources)
        return value

    def _put(self, name: str, period: str, sources: list[dict]) -> None:
        if (name, period) in self.sources:
            raise EngineError(f"{name} {period}: sources given twice")
        if not sources:
            raise EngineError(f"{name} {period}: a row needs at least one source")
        self.sources[(name, period)] = list(sources)

    def value_of(self, name: str, period: str = SINGLE) -> float:
        return next(a.number() for a in self.assumptions if (a.name, a.period) == (name, period))


def build_inputs(
    conn: sqlite3.Connection,
    ticker: str,
    as_of: date,
    choices: dict[str, UserChoice] | None = None,
    today: date | None = None,
) -> EngineResult:
    """Every assumption a baseline DCF of `ticker` as of `as_of` needs, known on that date.

    A refusal because a download is older than the date (`market_data_not_refreshed`) also
    carries `all_covered_through`: the newest date all the series a run reads can serve, so the
    app can offer one date sure to pass that check (backlog #381)."""
    try:
        return _build_inputs(conn, ticker, as_of, choices, today)
    except MarketDataError as e:
        if e.code == "market_data_not_refreshed":
            newest = run_covered_through(conn, ticker)
            e.params["all_covered_through"] = newest.isoformat() if newest else None
        raise
    except EngineError as e:
        if e.code in FILING_REFUSAL_CODES:
            e.params["filings"] = refusal_filings(conn, e.cik, e.accessions or [])
        raise


def refusal_filings(conn: sqlite3.Connection, cik: str | None, accessions: list[str]) -> list[dict]:
    """Each accession as the #140 filing shape, `{accession_no, form, filed_at, url}`, the same
    as a run source's filing (backlog #509). A filing's form and date never change, so reading
    them adds nothing that was not public when the accession was read. `cik` is the run's company
    (backlog #513); accessions without one are a programming error, never an empty list."""
    from domains.analysis.reported import _Filings
    from domains.analysis.sources import _filing

    if not accessions:
        return []
    if cik is None:  # not an assert: `python -O` would drop it and build wrong links
        raise RuntimeError("a refusal with filings must carry the run's CIK")
    filings = _Filings(conn, cik)
    return [_filing(filings.get(a)) for a in accessions]


def period_accessions(
    history: History, code: str, params: dict, filed_at: Mapping[str, date] | None = None
) -> list[str]:
    """The newest filing Warren read for a missing line's period (backlog #509): the balance
    sheet's date (`period_end`), else the fiscal year or quarter (`fiscal_year`, `quarter`), among
    the reported facts of the run's point-in-time history (a derived quarter has no filing of its
    own). A missing balance line looks among balances, a missing flow line among flows, so the
    filing is one whose statement should have had the line (a 10-K's income statement covers three
    years, its balance sheet two). Newest by filing date, then a same-day amendment after its
    original (`fact_moment` with the run's `filed_at`, backlog #765 item 1), then accession
    number; an empty list when none was read."""
    if params.get("fiscal_year") is None:
        day = date.fromisoformat(params["period_end"])
        facts = [f for fs in history.instants.values() for f in fs if f.period_end == day]
    elif params["quarter"] is None:
        facts = [f for (_n, y), f in history.annual.items() if y == params["fiscal_year"]]
    else:
        period = f"Q{params['quarter']}"
        facts = [
            f
            for (_n, y, p), f in history.quarterly.items()
            if (y, p) == (params["fiscal_year"], period)
        ]
    balance = code != "flow_item_not_reported"
    reported = [f for f in facts if f.accession_no and (f.period_start is None) == balance]
    if not reported:
        return []
    newest = max(reported, key=lambda f: (fact_moment(f, filed_at), f.accession_no))
    return [newest.own_accession()]  # `reported` keeps only facts with an accession


def _build_inputs(
    conn: sqlite3.Connection,
    ticker: str,
    as_of: date,
    choices: dict[str, UserChoice] | None,
    today: date | None,
) -> EngineResult:
    today = today or case_today(datetime.now(UTC))
    if not SUPPORTED_FROM <= as_of <= today:
        early = as_of < SUPPORTED_FROM
        raise EngineError(
            f"as-of date must be from {SUPPORTED_FROM} to {today}, got {as_of}",
            code="as_of_too_early" if early else "as_of_in_future",
            params={"as_of": as_of.isoformat()}
            | (
                {"supported_from": SUPPORTED_FROM.isoformat()}
                if early
                else {"today": today.isoformat()}
            ),
        )
    company = conn.execute("SELECT * FROM companies WHERE ticker = ?", (ticker.upper(),)).fetchone()
    if company is None:
        raise EngineError(
            f"{ticker} has not been ingested",
            code="company_not_ingested",
            params={"ticker": ticker.upper()},
        )
    choices = load_user_assumptions() if choices is None else choices
    result = EngineResult(company["ticker"], company["cik"], as_of)
    for choice in choices.values():
        result.assumptions.append(choice.as_assumption())
        result._put(
            choice.name,
            SINGLE,
            [src.owner_choice(choice.name, choice.value, choice.set_by, choice.set_on)],
        )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        history = load_history(conn, company["cik"], as_of)
        comparisons = same_filing_annual_comparisons(conn, company["cik"], "revenue", as_of)
        changes = tag_meaning_changes(conn, company["cik"], ["revenue"], as_of)
        filed_at = filing_dates(conn, company["cik"], as_of)
    result.notes += coded_warnings(caught)  # one per text
    pass_on(caught)  # a library's warning goes to the log, never into the notes (#196)

    try:
        last_year, last_quarter, base_date = _last_actual_quarter(history, result)
        fiscal_years = _history_years(history, last_year, result)
        _revenue_seed(history, last_year, last_quarter, result)
        _history_rows(history, fiscal_years, result)
        balance_date = _balance(history, base_date, result)
        price = _market(conn, history, result, choices, balance_date)
        _cost_of_debt(history, fiscal_years, result)
        _drivers(history, comparisons, fiscal_years, last_year, last_quarter, result)
    except EngineError as e:
        if e.code in FILING_REFUSAL_CODES and e.accessions is None:
            # a missing line (#509)
            e.accessions = period_accessions(history, e.code, e.params, filed_at)
        e.cik = company["cik"]  # the filings are looked up for this company (#513)
        raise
    if changes:
        _meaning_notes(result, changes, filed_at)
    last_seed = quarter_label(last_year, last_quarter)
    result.add(
        "roll_years",
        (as_of - base_date).days / 365.25,
        f"years from the end of the last actual quarter ({base_date}) to the as-of date",
        sources=[src.derived((SEED, last_seed))],
    )
    result.snapshot |= _snapshot(conn, company["cik"], result.ticker, price)
    if result.snapshot["concept_map_sha256"] != result.snapshot["ingest_concept_map_sha256"]:
        result.warn(
            "concept_map_changed",
            {},
            "concept_map.csv changed since the last ingest: re-run ingest",
        )
    return result


def _last_actual_quarter(history: History, result: EngineResult) -> tuple[int, int, date]:
    revenue = [f for (n, _y, _p), f in history.quarterly.items() if n == "revenue"]
    if not revenue:
        raise EngineError(
            f"{result.ticker}: no quarterly revenue reported by {result.as_of}",
            code="no_quarterly_revenue",
            params={"ticker": result.ticker, "as_of": result.as_of.isoformat()},
        )
    last = max(revenue, key=lambda f: f.period_end)
    days = (result.as_of - last.period_end).days
    newer = _newer_figure(history, last.period_end)
    if newer is not None:
        # A newer report is loaded but its revenue wasn't read or derived (backlog #352): say so
        # whatever the age; the stale line then keys on the newer period, since "ingest" would be
        # the wrong advice for the unread one.
        annual = _length(newer).days > ANNUAL_MIN_DAYS
        report = "the annual report for the year" if annual else "a report for the period"
        result.warn(
            "newer_report_not_read",
            {
                "last_quarter_end": last.period_end.isoformat(),
                "newer_period_end": newer.period_end.isoformat(),
                "newer_annual": annual,
                "newer_accession_no": newer.accession_no,
                "days": days,
            },
            f"The newest quarter with revenue ended {last.period_end}, but figures from {report} "
            f"ended {newer.period_end} are loaded: that period's revenue could not be read or "
            "derived, so the run starts at least one report behind (check that filing's revenue "
            "line).",
        )
        # A second fault, a report after the newer one missing too, is still stale (analyst).
        _warn_if_stale(result, newer.period_end, "Q4" if annual else newer.fiscal_period)
    else:
        _warn_if_stale(result, last.period_end, last.fiscal_period)
    year, period = last.fiscal()
    return year, int(period[1]), last.period_end


def _warn_if_stale(result: EngineResult, period_end: date, fiscal_period: str | None) -> None:
    """`fundamentals_stale` when the next report after the period ending `period_end` is past
    its line: after a Q3 the next report is the 10-K, otherwise a 10-Q (backlog #342)."""
    line = STALE_AFTER_Q3 if fiscal_period == "Q3" else STALE_AFTER
    days = (result.as_of - period_end).days
    if result.as_of - period_end > line:
        result.warn(
            "fundamentals_stale",
            {
                "last_quarter_end": period_end.isoformat(),
                "days": days,
                "threshold_days": line.days,
            },
            f"Fundamentals may be stale: the last reported quarter ended {period_end}, "
            f"{days} days before the as-of date (check that the newest filings are ingested).",
        )


def _newer_figure(history: History, last_quarter_end: date) -> Fact | None:
    """A flow figure (one over a period, quarterly or annual) in the history that ends after the
    newest revenue quarter, or None: the latest such end, the longest period on it, a reported
    figure before a derived one (so its filing can be named). Balances are left out: the cover
    page's share count is dated after the quarter it belongs to (backlog #352)."""
    newer = [
        f
        for f in (*history.quarterly.values(), *history.annual.values())
        if f.period_start is not None and f.period_end > last_quarter_end
    ]
    return max(
        newer,
        key=lambda f: (f.period_end, _length(f), not f.derived),
        default=None,
    )


def _length(fact: Fact) -> timedelta:
    """A flow figure's period, end less start; a ValueError for a balance (it has no start)."""
    if fact.period_start is None:
        raise ValueError(f"{fact.canonical_name} {fact.period_end}: a balance has no period")
    return fact.period_end - fact.period_start


def _history_years(history: History, last_year: int, result: EngineResult) -> list[int]:
    """The newest HISTORY_YEARS fiscal years with an annual report, oldest first."""
    years = sorted({y for (n, y) in history.annual if n == "revenue" and y <= last_year})
    if len(years) < HISTORY_YEARS:
        raise EngineError(
            f"{result.ticker}: {HISTORY_YEARS} fiscal years of history needed, found {years}",
            code="history_too_short",
            params={"ticker": result.ticker, "needed": HISTORY_YEARS, "found_years": years},
        )
    return years[-HISTORY_YEARS:]


def _revenue_seed(history: History, last_year: int, last_quarter: int, result: EngineResult):
    """The last 4 actual quarters, the base that forecast quarters grow from (D2)."""
    noted: dict[int, str] = {}  # a year whose quarters sit on two bases: its method words (#279)
    for step in range(-3, 1):
        year, quarter = step_quarter(last_year, last_quarter, step)
        period = f"Q{quarter}"
        fact = history.quarterly.get(("revenue", year, period))
        if fact is None:
            raise EngineError(
                f"{result.ticker}: revenue for FY{year} {period} is not reported",
                code="seed_quarter_not_reported",
                params={"ticker": result.ticker, "fiscal_year": year, "quarter": quarter},
            )
        value, method, used, shared = fact.value, trace(fact), [fact], False
        result.read("seed", quarter_label(year, quarter), fact)
        # a fiscal year whose quarters don't add up to it mixes restatement bases: use the
        # year (newest basis) times this quarter's share of it
        found = [history.quarterly.get(("revenue", year, f"Q{q}")) for q in range(1, 5)]
        quarters = [q for q in found if q is not None]
        complete = len(quarters) == 4  # all four quarters reported
        annual = history.annual.get(("revenue", year))
        if annual is not None and complete:
            total = sum(q.value for q in quarters)
            _nonzero(result, annual.value, "revenue_seed", "revenue", f"FY{year}", "year", annual)
            gap = (total - annual.value) / abs(annual.value)
            if abs(gap) > CONSISTENCY_TOLERANCE:
                _nonzero(result, total, "revenue_seed", "revenue", f"FY{year}", "quarters_sum")
                shared = True
                value = annual.value * fact.value / total
                method = (
                    f"FY{year} quarters differ from the year by {gap:+.1%}: year × this "
                    f"quarter's share ({fact.value / total:.4f}); {trace(annual)}; {method}"
                )
                # the share's denominator is all four quarters (analyst, #175)
                used = [annual, fact] + [q for q in quarters if q is not fact]
                result.read("seed", f"FY{year}", annual)
                for q, other in enumerate(quarters, start=1):
                    result.read("seed", quarter_label(year, q), other)
                if year not in result.seed_years_times_share:
                    result.seed_years_times_share.append(year)
        if complete and two_bases(basis_kind(q) for q in quarters):
            if year not in noted:
                noted[year] = _seed_basis_note(result, year, quarters, shared)
            method = f"{noted[year]}; {method}"
        result.add(
            SEED,
            value,
            method,
            quarter_label(year, quarter),
            sources=[src.filing(f) for f in used],
        )


def _seed_basis_note(
    result: EngineResult, year: int, quarters: list[Fact], year_times_share: bool
) -> str:
    """One note for a seed year whose revenue quarters sit on two bases (backlog #279); returns
    the words the year's seed rows put in their method. The seed rule is unchanged (#265)."""
    kinds = {f"Q{q}": basis_kind(f) for q, f in enumerate(quarters, start=1)}
    groups = {
        BASIS_PARAMS[k]: sorted(q for q, kind in kinds.items() if kind == k) for k in BASIS_WORDS
    }
    words = "; ".join(
        f"{', '.join(groups[BASIS_PARAMS[k]])} {BASIS_WORDS[k]}"
        for k in BASIS_WORDS
        if groups[BASIS_PARAMS[k]]
    )
    text = (
        f"FY{year}'s revenue quarters are not on one basis: {words}. The forecast grows from "
        "these quarters"
        + (
            ", and because they don't add up to the year it splits the year by their shares, "
            "so the mix also sets those shares."
            if year_times_share
            else "."
        )
    )
    result.warn(
        "seed_year_two_bases",
        {"fiscal_year": year, **groups, "year_times_share": year_times_share},
        text,
    )
    return f"FY{year}'s quarters are not on one basis ({words})"


def _history_rows(history: History, fiscal_years: list[int], result: EngineResult) -> None:
    """Reported annual values the drivers are computed from, one row per item and year."""
    for year in fiscal_years:
        get = history.year(year)
        if (revenue := get("revenue")) is not None:
            result.read("history", f"FY{year}", revenue)
        for chain in ("revenue", "ebit", "pretax", "tax", "d_and_a", "capex"):
            r = resolve(chain, get, f"FY{year}")
            result.add(
                f"history:{chain}",
                r.value,
                r.method,
                f"FY{year}",
                sources=[src.filing(f) for f in r.facts],
            )
        nwc, method, used, missing = _operating_nwc(get, f"FY{year}")
        result.add(
            "history:nwc",
            nwc,
            method,
            f"FY{year}",
            sources=[src.filing(f) for f in used]
            + ([src.rule("not_in_annual_report_zero")] if missing else []),
        )


def _operating_nwc(
    get: Callable[[str], Fact | None], where: str
) -> tuple[float, str, list[Fact], list[str]]:
    """(Current assets − cash and short-term investments) − (current liabilities − debt in them)."""
    parts, missing = {}, []
    for item in (
        "current_assets",
        "cash",
        "marketable_securities_current",
        "other_short_term_investments",
        "current_liabilities",
        "debt_current",
        "short_term_borrowings",
        "commercial_paper",
    ):
        fact = get(item)
        if fact is None and item in REQUIRED_BALANCE:
            raise EngineError(
                f"{item} for {where} is not reported (needed for working capital)",
                code="balance_item_not_reported",
                params={"item": item, **where_params(where)},
            )
        parts[item] = fact
        if fact is None:
            missing.append(item)
    in_place = total_in_place(get)
    if in_place:
        # the filing's total stands for every part (backlog #415)
        for item in CURRENT_DEBT_PARTS:
            parts[item] = None
        missing = [m for m in missing if m not in CURRENT_DEBT_PARTS]
        parts["debt_current_total"] = in_place.total
    v = {k: (f.value if f else 0.0) for k, f in parts.items()}
    short_term = (
        v["short_term_borrowings"] if parts["short_term_borrowings"] else v["commercial_paper"]
    )
    inside = current_debt_inside(
        parts["debt_current"], parts["short_term_borrowings"], _on_date(get)
    )
    current = in_place.total.value if in_place else 0.0 if inside else v["debt_current"]
    beside = paper_beside(
        parts["short_term_borrowings"], parts["commercial_paper"], _on_date(get), inside
    )
    if beside:
        short_term = beside.short_value + beside.paper.value
        if beside.stale:
            parts["short_term_borrowings"] = None  # left out: not tagged at the paper's date
    nwc = (
        v["current_assets"]
        - v["cash"]
        - v["marketable_securities_current"]
        - v["other_short_term_investments"]
    ) - (v["current_liabilities"] - current - short_term)
    method = "; ".join(trace(f) for f in parts.values() if f)
    if in_place:
        method += f"; {in_place.text}"
    if inside:
        method += f"; {inside.text}"
    if beside:
        method += f"; {beside.text}"
    if missing:
        method += f"; counted as zero: {', '.join(missing)}"
    return nwc, method, [f for f in parts.values() if f], missing


@dataclass(frozen=True)
class CurrentDebtInside:
    """The current portion of long-term debt is already inside short-term borrowings (#408)."""

    current: Fact  # the current portion left out
    total: Fact  # the filing's total debt due within one year (DebtCurrent), same date
    short_term: Fact  # short-term borrowings at the same date

    @property
    def text(self) -> str:
        return (
            f"current portion of long-term debt left out: already inside short-term borrowings "
            f"(debt due within one year {self.total.value:,.0f} = short-term borrowings "
            f"{self.short_term.value:,.0f}, not {self.short_term.value + self.current.value:,.0f}, "
            f"at {self.current.period_end})"
        )


def _on_date(get: Callable[[str], Fact | None]) -> Callable[[str, date], Fact | None]:
    """An item's fact dated exactly `day`, from a lookup that returns one fact per item."""

    def on(item: str, day: date) -> Fact | None:
        fact = get(item)
        return fact if fact is not None and fact.period_end == day else None

    return on


def current_debt_inside(
    current: Fact | None,
    short_term: Fact | None,
    on: Callable[[str, date], Fact | None],
) -> CurrentDebtInside | None:
    """Whether the short-term borrowings counted already include the current portion of
    long-term debt (backlog #408), judged at the current portion's own date: there, the filing's
    total debt due within one year (DebtCurrent) is nearer short-term borrowings alone than
    short-term borrowings plus the current portion, and within half the current portion of
    short-term borrowings alone. A company that presents its loans and notes
    payable with the current portion inside them (JNJ) tags the parts in a note, and adding them
    would count the current portion twice.

    Needs all three figures on that date and the short-term borrowings counted to be no older:
    when commercial paper stands in for short-term borrowings, nothing counted holds the current
    portion. A later short-term figure (a quarter end beside a year-end current portion carried
    forward) is taken to be presented the same way as at the year end."""
    if current is None or short_term is None or current.value <= 0:
        return None
    if short_term.period_end < current.period_end:
        return None
    day = current.period_end
    total, short_then = on("debt_current_total", day), on("short_term_borrowings", day)
    if total is None or short_then is None:
        return None
    alone = abs(total.value - short_then.value)
    together = abs(total.value - short_then.value - current.value)
    # nearer the short-term line alone, and within half the current portion of it: a total far
    # below short-term borrowings is a broken figure, not proof of either presentation
    inside = alone < together and alone < current.value / 2
    return CurrentDebtInside(current, total, short_then) if inside else None


@dataclass(frozen=True)
class PaperBeside:
    """Commercial paper is a separate line beside short-term borrowings, not inside them (#412)."""

    paper: Fact  # the commercial paper counted beside short-term borrowings
    short_term: Fact  # the short-term borrowings figure the run would read
    total: Fact  # the filing's total debt due within one year (DebtCurrent), at the paper's date
    current: float  # the current portion of long-term debt counted at that date (0 if none)

    @property
    def stale(self) -> bool:
        """Short-term borrowings were not tagged at the paper's date: the figure the run would
        read is an older one, carried forward, and the total shows none is due then."""
        return self.short_term.period_end < self.paper.period_end

    @property
    def short_value(self) -> float:
        return 0.0 if self.stale else self.short_term.value

    @property
    def text(self) -> str:
        parts = self.short_value + self.current
        out = (
            f"commercial paper counted beside short-term borrowings: a separate line (debt due "
            f"within one year {self.total.value:,.0f} is nearer {parts + self.paper.value:,.0f} "
            f"with it than {parts:,.0f} without it, at {self.paper.period_end})"
        )
        if self.stale:
            out += (
                f"; short-term borrowings of {self.short_term.value:,.0f} at "
                f"{self.short_term.period_end} left out: not tagged at {self.paper.period_end}"
            )
        return out


def paper_beside(
    short_term: Fact | None,
    paper: Fact | None,
    on: Callable[[str, date], Fact | None],
    inside: CurrentDebtInside | None = None,
) -> PaperBeside | None:
    """Whether commercial paper is a line of its own beside the short-term borrowings counted
    (backlog #412), judged at the paper's date: there, the filing's total debt due within one
    year (DebtCurrent) is nearer short-term borrowings + the current portion + commercial paper
    than the same without commercial paper, and within half the commercial paper of the sum with
    it. Exxon's "Notes and loans payable" and P&G's "Debt due within one year" list commercial
    paper apart from short-term bank loans; Microsoft, Coca-Cola and Walmart tag commercial paper
    as a part of short-term borrowings, and none of them tags the total, so for them nothing
    changes: without the total, commercial paper counts only in place of short-term borrowings.

    Needs commercial paper above zero, a short-term figure no newer than it, and the total at the
    paper's date. A short-term figure older than the paper was not tagged at that date, so it
    counts as zero there (P&G tags its bank loans only at 2017 and 2018 year ends, its paper every
    year end; review of #412); when the check holds, that older figure is left out. The current
    portion is the one dated that day (zero when there is none, or when #408 found it inside
    short-term borrowings)."""
    if short_term is None or paper is None or paper.value <= 0:
        return None
    day = paper.period_end
    if short_term.period_end > day:
        return None
    total = on("debt_current_total", day)
    if total is None:
        return None
    current_fact = None if inside is not None else on("debt_current", day)
    current = current_fact.value if current_fact is not None else 0.0
    short_value = short_term.value if short_term.period_end == day else 0.0
    without = short_value + current
    gap = abs(total.value - without - paper.value)
    # nearer the sum with commercial paper, and close to it: a total that fits neither sum is not
    # evidence of either presentation
    beside = gap < abs(total.value - without) and gap < paper.value / 2
    return PaperBeside(paper, short_term, total, current) if beside else None


def paper_params(beside: PaperBeside, assumptions: bool = True) -> dict:
    """The note's params (backlog #412); the reported view leaves out `assumptions`."""
    left_out = beside.short_term if beside.stale else None
    params = {
        "period_end": beside.paper.period_end.isoformat(),
        "commercial_paper": beside.paper.value,
        "short_term_borrowings": beside.short_value,
        "debt_current": beside.current,
        "debt_current_total": beside.total.value,
        "currency": beside.paper.unit,
        "accession_no": beside.paper.accession_no,
        # an older short-term figure left out (null when short-term borrowings share the date)
        "short_term_left_out": left_out.value if left_out else None,
        "short_term_left_out_period_end": left_out.period_end.isoformat() if left_out else None,
    }
    if assumptions:
        params["assumptions"] = ["debt", "cost_of_debt", "nwc_pct"]
    return params


# The parts of debt due within one year that the filing's total (DebtCurrent) adds up.
CURRENT_DEBT_PARTS = ("debt_current", "short_term_borrowings", "commercial_paper")
# A part dated with the total and above this multiple of it is not one of its parts (#415).
# A working rule, like #408's and #412's "within half": no rounding comes near it.
TOO_BIG = 1.5


@dataclass(frozen=True)
class TotalInPlace:
    """The filing's total debt due within one year counted in place of its parts (#415)."""

    total: Fact  # DebtCurrent at the balance date
    left_out: tuple[Fact, ...]  # the older parts not counted (empty when none was ever filed)

    @property
    def text(self) -> str:
        out = (
            f"debt due within one year {self.total.value:,.0f} at {self.total.period_end} "
            "counted in place of its parts: "
        )
        if not self.left_out:
            return out + "no part filed for that date or before it"
        parts = ", ".join(
            f"{f.canonical_name} {f.value:,.0f} at {f.period_end}"
            + (
                " (larger than the total, so not one of its parts)"
                if _too_big(f, self.total)
                else ""
            )
            for f in self.left_out
        )
        return out + f"no part of it is filed for that date (left out: {parts})"


def total_in_place(
    get: Callable[[str], Fact | None], day: date | None = None
) -> TotalInPlace | None:
    """Whether the filing's own total debt due within one year (DebtCurrent) is counted in
    place of the current portion, short-term borrowings and commercial paper (backlog #415):
    the total is dated at the balance date (`day`; the total's own date when None) and no part
    is. Exxon and P&G tag the parts only in the 10-K's debt note and only the total at quarter
    ends, so a quarter-end run would carry year-end parts beside quarter-end figures (Exxon at
    2020-06-30: parts 20,494M, total 22,952M); and before 2011 Exxon's parts were not yet
    filed in XBRL, only its total, so its current debt counted as zero. A part dated with the
    total but more than half as large again (`_too_big`) is not one of its parts and doesn't
    keep the parts: it is left out with the older ones.

    The parts stay what a student reads whenever one of them is dated at the balance date: the
    #408 and #412 checks then judge them as before. A total below zero is not used."""
    total = get("debt_current_total")
    if total is None or total.value < 0 or (day is not None and total.period_end != day):
        return None
    parts = [p for p in (get(item) for item in CURRENT_DEBT_PARTS) if p is not None]
    if any(p.period_end >= total.period_end and not _too_big(p, total) for p in parts):
        return None
    return TotalInPlace(total, tuple(parts))


def _too_big(part: Fact, total: Fact) -> bool:
    """A part dated with the total and more than half as large again can't be inside it: a
    figure under the wrong tag (Exxon's 10-Q for 2011-03-31 tags its long-term debt, 12,316M,
    as the current portion beside a total of 3,560M; design review of #415). A total rounded
    to a tenth of a billion (JNJ's 7,600M beside short-term borrowings of 7,617M) is far
    inside the margin."""
    return part.period_end == total.period_end and part.value > total.value * TOO_BIG


def total_params(in_place: TotalInPlace, assumptions: bool = True) -> dict:
    """The note's params (backlog #415); the reported view leaves out `assumptions`."""
    params = {
        "period_end": in_place.total.period_end.isoformat(),
        "debt_current_total": in_place.total.value,
        "currency": in_place.total.unit,
        "accession_no": in_place.total.accession_no,
        # each older part left out (current portion, short-term borrowings, commercial paper)
        "parts_left_out": [
            {
                "item": f.canonical_name,
                "value": f.value,
                "period_end": f.period_end.isoformat(),
                # "older": filed for an earlier date; "larger_than_total": dated with the total
                # but more than half as large again, so a figure under the wrong tag
                "reason": "larger_than_total" if _too_big(f, in_place.total) else "older",
            }
            for f in in_place.left_out
        ],
    }
    if assumptions:
        params["assumptions"] = ["debt", "cost_of_debt", "nwc_pct"]
    return params


LEASES_SKIPPED = "finance leases skipped: the debt tag already includes them"


def _lease_inclusive(*facts: Fact | None) -> bool:
    return any(
        f and ("CapitalLease" in f.xbrl_concept or "FinanceLease" in f.xbrl_concept) for f in facts
    )


# the balance sheet's figure feeds debt and working capital; the cost of debt reads fiscal year
# ends, so it is added only when one of them is the same figure (backlog #451)
BALANCE_NOTE_ASSUMPTIONS = ["debt", "nwc_pct"]


ROUNDING_USES = ("balance_sheet", "cost_of_debt_average", "net_debt")


def rounding_note(
    fact: Fact | None,
    balance_date: date,
    used_for: str,
    assumptions: list[str] | None = None,
) -> Coded | None:
    """Note `debt_current_within_rounding` for a counted current portion of long-term debt that
    the rounding margin chose (`Fact.rounded_plain`, backlog #430), or None. `balance_date` is
    the date whose debt counts the figure: later than the figure's own date when it is carried
    forward (backlog #451). `used_for` (one of `ROUNDING_USES`) says where it is counted: the
    balance sheet a run values from, a fiscal year end of the cost of debt's average debt
    (with that year in `fiscal_year`), or the reported view's net debt. Without `assumptions`
    (the reported view) the param is left out."""
    if used_for not in ROUNDING_USES:
        raise ValueError(f"unknown use {used_for!r}")
    if fact is None or fact.canonical_name != "debt_current" or fact.rounded_plain is None:
        return None
    unit = rounding_unit(fact.rounded_plain)
    gap = fact.rounded_plain - fact.value
    params = {
        "period_end": fact.period_end.isoformat(),
        "balance_date": balance_date.isoformat(),
        "debt_current": fact.value,
        "debt_current_plain": fact.rounded_plain,
        "rounding_unit": unit,
        "rounding_margin": unit / 2,
        "gap": gap,
        "currency": fact.unit,
        "accession_no": fact.accession_no,
        "used_for": used_for,
    }
    if used_for == "cost_of_debt_average":
        params["fiscal_year"] = fact.fiscal_year
    if assumptions is not None:
        params["assumptions"] = list(assumptions)
    where = (
        f" (a year end of the average debt behind the FY{fact.fiscal_year} cost of debt)"
        if used_for == "cost_of_debt_average"
        else ""
    )
    carried = (
        f" (carried forward to the {balance_date} balance sheet)"
        if fact.period_end < balance_date
        else ""
    )
    text = (
        f"Current portion of long-term debt read as {fact.value:,.0f} with finance leases "
        f"at {fact.period_end}{carried}{where}, below the {fact.rounded_plain:,.0f} filed "
        "without them: "
        f"that figure looks rounded to {unit:,.0f} (inferred from its trailing zeros), so the "
        f"precise one, {gap:,.0f} below, lies inside it"
    )
    return Coded("debt_current_within_rounding", params, text)


def debt_parts(
    get: Callable[[str], Fact | None],
    on: Callable[[str, date], Fact | None] | None = None,
    day: date | None = None,
) -> tuple[float, list[Fact], list[str], str]:
    """Debt (D3): long-term debt, current and non-current, short-term borrowings (or commercial
    paper when there are none, and beside them when the filing's total shows it is a separate
    line, backlog #412), and finance leases unless a debt tag already includes them; the
    current portion is left out when short-term borrowings already include it (backlog #408).
    `on(item, day)` gives an item's fact dated exactly `day` (default: `get`'s fact if so dated).
    When the filing's total debt due within one year is dated at the balance date `day` (the
    total's own date when None) and none of its parts is, the total is counted in their place
    (backlog #415; `total_in_place`). Returns (total, facts used, items counted as zero, notes)."""
    used, zero, notes = [], [], []
    noncurrent = get("debt_noncurrent")
    in_place = total_in_place(get, day)
    current: Fact | None
    if in_place:
        # the filing's total stands for every part; none is judged or counted (backlog #415)
        notes.append(in_place.text)
        current, short_term, inside, beside = in_place.total, None, None, None
    else:
        current, short_term = get("debt_current"), get("short_term_borrowings")
        on = on or _on_date(get)
        inside = current_debt_inside(current, short_term, on)
        if inside:
            notes.append(inside.text)
        beside = paper_beside(short_term, get("commercial_paper"), on, inside)
        if beside:
            notes.append(beside.text)
        if short_term is None:
            short_term = get("commercial_paper")
            if short_term is None:
                zero.append("short_term_borrowings/commercial_paper")
    leases = get("finance_lease_liabilities")
    if leases is not None and _lease_inclusive(current, noncurrent):
        notes.append(LEASES_SKIPPED)
        leases = None
    elif leases is None:
        zero.append("finance_lease_liabilities")
    for item, fact in (("debt_current", current), ("debt_noncurrent", noncurrent)):
        if fact is None:
            zero.append(item)
    paper = beside.paper if beside else None
    if beside and beside.stale:
        short_term = None  # not tagged at the paper's date; the paper is counted in its place
    for fact in (None if inside else current, noncurrent, short_term, paper, leases):
        if fact is not None:
            used.append(fact)
    return sum(f.value for f in used), used, zero, "; ".join(notes)


def _balance(history: History, base_date: date, result: EngineResult) -> date:
    """Net debt, minority interest and the invariants, from the latest balance sheet (D3, D11)."""
    assets = history.latest_before("current_assets", result.as_of)
    if assets is None:
        raise EngineError(
            f"{result.ticker}: no balance sheet within a year of {result.as_of}",
            code="no_balance_sheet",
            params={"ticker": result.ticker, "as_of": result.as_of.isoformat()},
        )
    balance_date = assets.period_end
    get = lambda item: history.latest_before(item, balance_date)  # noqa: E731
    facts = {item: get(item) for item in BALANCE_ITEMS}
    for item in REQUIRED_BALANCE:
        if facts[item] is None:
            raise EngineError(
                f"{result.ticker}: {item} not reported at {balance_date}",
                code="balance_item_not_reported",
                params={
                    "ticker": result.ticker,
                    "item": item,
                    "period_end": balance_date.isoformat(),
                },
            )
    for item, fact in facts.items():
        if fact is not None and fact.value < 0 and item != "minority_interest":
            raise EngineError(
                f"{result.ticker}: {trace(fact)} is negative",
                code="balance_item_negative",
                accessions=fact_accessions(fact),
                params={
                    "ticker": result.ticker,
                    "item": item,
                    "period_end": fact.period_end.isoformat(),
                    "value": fact.value,
                    "currency": fact.unit,
                },
            )
    in_place = total_in_place(get, balance_date)
    if in_place:
        # the older parts are neither counted nor carried forward (backlog #415)
        for item in CURRENT_DEBT_PARTS:
            facts[item] = None
        result.warn("debt_current_total_in_place", total_params(in_place), in_place.text)
    inside = current_debt_inside(facts["debt_current"], facts["short_term_borrowings"], history.on)
    if inside:
        # never counted, so never carried forward (backlog #408)
        facts["debt_current"] = None
        result.warn(
            "debt_current_inside_short_term",
            {
                "period_end": inside.current.period_end.isoformat(),
                "debt_current": inside.current.value,
                "short_term_borrowings": inside.short_term.value,
                "debt_current_total": inside.total.value,
                "currency": inside.current.unit,
                "accession_no": inside.current.accession_no,
                "assumptions": ["debt", "cost_of_debt", "nwc_pct"],
            },
            f"Current portion of long-term debt ({inside.current.value:,.0f} at "
            f"{inside.current.period_end}) left out: short-term borrowings already include it",
        )
    rounded = rounding_note(
        facts["debt_current"], balance_date, "balance_sheet", BALANCE_NOTE_ASSUMPTIONS
    )
    if rounded:  # counted: not left out above
        result.notes.append(rounded)
    beside = paper_beside(
        facts["short_term_borrowings"], facts["commercial_paper"], history.on, inside
    )
    if beside:
        if beside.stale:
            facts["short_term_borrowings"] = None  # left out, so never carried forward
        result.warn("commercial_paper_beside_short_term", paper_params(beside), beside.text)
    carried = [
        f"{i} ({f.period_end})" for i, f in facts.items() if f and f.period_end < balance_date
    ]
    if carried:
        items = [
            {"item": i, "period_end": f.period_end.isoformat()}
            for i, f in facts.items()
            if f and f.period_end < balance_date
        ]
        result.warn(
            "balance_carried_forward",
            {"balance_date": balance_date.isoformat(), "items": items},
            f"Carried forward to the {balance_date} balance sheet: {', '.join(carried)}",
        )

    def val(item: str) -> float:
        fact = facts[item]
        return fact.value if fact else 0.0

    current_assets = facts["current_assets"]
    if current_assets is None:  # required: refused above
        raise ValueError(f"{result.ticker}: current_assets missing at {balance_date}")

    short_term_investments = val("marketable_securities_current") + val(
        "other_short_term_investments"
    )
    securities = (facts["marketable_securities_current"], facts["other_short_term_investments"])
    if short_term_investments > val("current_assets"):
        raise EngineError(
            f"{result.ticker}: current securities ({short_term_investments:,.0f}) exceed current "
            f"assets ({val('current_assets'):,.0f}) at {balance_date}: a tag picks up the wrong "
            "measure",
            code="securities_exceed_current_assets",
            accessions=fact_accessions(facts["current_assets"], *securities),
            params={
                "ticker": result.ticker,
                "period_end": balance_date.isoformat(),
                "with_cash": False,
                "securities": short_term_investments,
                "current_assets": val("current_assets"),
                "currency": current_assets.unit,
            },
        )
    if val("cash") + short_term_investments > val("current_assets"):
        raise EngineError(
            f"{result.ticker}: cash and current securities exceed current assets at {balance_date}",
            code="securities_exceed_current_assets",
            accessions=fact_accessions(facts["current_assets"], facts["cash"], *securities),
            params={
                "ticker": result.ticker,
                "period_end": balance_date.isoformat(),
                "with_cash": True,
                "securities": val("cash") + short_term_investments,
                "current_assets": val("current_assets"),
                "currency": current_assets.unit,
            },
        )

    debt, used, zero, notes = debt_parts(get, history.on, balance_date)
    for fact in used:
        result.add(
            f"balance:{fact.canonical_name}",
            fact.value,
            trace(fact),
            sources=[src.filing(fact)],
        )
    result.add(
        "debt",
        debt,
        "D3 debt = " + " + ".join(f.canonical_name for f in used) + (f"; {notes}" if notes else ""),
        sources=[src.derived(*((f"balance:{f.canonical_name}", SINGLE) for f in used))]
        if used
        else [src.rule("not_reported_zero")],
    )
    cash_rows = []
    for item in CASH_ITEMS:
        if (cash := facts[item]) is not None:
            result.add(
                f"balance:{item}",
                cash.value,
                trace(cash),
                sources=[src.filing(cash)],
            )
            cash_rows.append((f"balance:{item}", SINGLE))
        else:
            zero.append(item)
    result.add(
        "cash_and_investments",
        sum(val(i) for i in CASH_ITEMS),
        "cash + marketable securities (current, non-current) + other short-term investments",
        sources=[src.derived(*cash_rows)] if cash_rows else [src.rule("not_reported_zero")],
    )
    minority = facts["minority_interest"]
    if minority is None:
        zero.append("minority_interest")
    result.add(
        "minority_interest",
        minority.value if minority else 0.0,
        trace(minority) if minority else "not reported within a year: counted as zero",
        sources=[src.filing(minority)] if minority else [src.rule("not_reported_zero")],
    )
    if zero:
        result.warn(
            "balance_counted_zero",
            {"balance_date": balance_date.isoformat(), "items": sorted(set(zero))},
            f"Counted as zero (not reported within a year of the {balance_date} balance sheet): "
            f"{', '.join(sorted(set(zero)))}",
        )
    if balance_date != base_date:
        result.warn(
            "balance_date_differs",
            {"balance_date": balance_date.isoformat(), "last_quarter_end": base_date.isoformat()},
            f"Balance sheet date {balance_date} differs from the last quarter end {base_date}",
        )
    return balance_date


def share_scale(a: float, b: float) -> int | None:
    """1,000 or 1,000,000 when two share counts, either way round, are that many times apart
    within `SHARES_TOLERANCE`: one of them was filed in the wrong unit (backlog #343); else None.

    A thousand is the step between the units filings state (thousands, millions); no split or
    buyback comes near it, so a gap of that size is a unit error, not a change in the count."""
    if not (a > 0 and b > 0):
        return None
    ratio = max(a, b) / min(a, b)
    for scale in SHARE_SCALES:
        if abs(ratio / scale - 1) <= SHARES_TOLERANCE:
            return scale
    return None


def _shares(
    conn: sqlite3.Connection, history: History, result: EngineResult, price: PricePoint
) -> float:
    """Cover-page shares outstanding, split-adjusted to the price date (D4); diluted as fallback,
    skipping a diluted count filed in the wrong unit (backlog #343) and any count of zero or below
    (backlog #364)."""

    def basis(fact: Fact) -> date:
        # a cover-page count is as of its own date; statement share counts in a filing made
        # after a split are already restated for it, so only later splits apply
        return fact.period_end if fact.canonical_name == "shares_outstanding" else fact.filed_at

    def adjusted(fact: Fact) -> tuple[float, float]:
        factor = price_split_factor(conn, result.ticker, basis(fact), price.date)
        return fact.value * factor, factor

    def wrong_unit(params: dict, fact: Fact, value: float, scale: int) -> dict:
        return params | {
            "diluted_shares_adjusted": value,
            "scale": scale,
            "diluted_accession_no": fact.accession_no,
            "diluted_period_end": fact.period_end.isoformat(),
        }

    def positive(facts: list[Fact], count: str, label: str, divisor: bool) -> list[Fact]:
        """The counts above zero, newest first. A count of zero or below is never used (backlog
        #364). Each one newer than the newest count above zero, which it would have replaced, is
        noted; with none above zero, only the newest is. An older one is left out silently (it
        only leaves the fallback's middle count). `divisor`: whether the newest such count
        would have been the run's share count, not only a check beside it."""
        kept = [f for f in facts if f.value > 0]
        skipped = [f for f in facts if f.value <= 0]
        if kept:
            skipped = [f for f in skipped if f.period_end > kept[0].period_end]
        for fact in skipped if kept else skipped[:1]:
            result.warn(
                "shares_not_positive",
                {
                    "count": count,
                    "value": fact.value,
                    "accession_no": fact.accession_no,
                    "period_end": fact.period_end.isoformat(),
                    "divisor": divisor,
                },
                f"{label} for {fact.period_end} are filed as {fact.value:g} "
                f"({fact.accession_no}); a share count must be above zero, so that count is not "
                "used",
            )
        return kept

    cover_filed = sorted(
        history.instants.get("shares_outstanding", []), key=lambda f: f.period_end, reverse=True
    )
    cover = positive(cover_filed, "cover", "Cover-page shares", True)[:1]  # the newest, as before
    diluted = [f for (n, _y, _p), f in history.quarterly.items() if n == "diluted_shares"]
    diluted += [f for (n, _y), f in history.annual.items() if n == "diluted_shares"]
    diluted.sort(key=lambda f: f.period_end, reverse=True)
    diluted = positive(diluted, "diluted", "Diluted shares", not cover)
    latest_diluted = diluted[0] if diluted else None
    if cover:
        shares, factor = adjusted(cover[-1])
        method = f"cover page: {trace(cover[-1])}"
        counted = cover[-1]
    elif latest_diluted is not None:
        # the newest diluted count whose unit agrees with the history's middle count (the lower
        # middle one, so it is a filed count and always agrees with itself)
        values = [adjusted(f)[0] for f in diluted]
        middle = sorted(values)[(len(values) - 1) // 2]
        for fact, value in zip(diluted, values, strict=True):
            scale = share_scale(value, middle) if len(diluted) > 1 else None
            if scale is None:
                counted = fact
                break
            result.warn(
                "shares_scale_mismatch",
                wrong_unit(
                    {"median_diluted_adjusted": middle, "tolerance": SHARES_TOLERANCE},
                    fact,
                    value,
                    scale,
                ),
                f"Diluted shares for {fact.period_end} ({value:,.0f}) look filed in the wrong "
                f"unit: the history's middle count ({middle:,.0f}) is about {scale:,} times "
                f"{'larger' if middle > value else 'smaller'}; that count is not used",
            )
        shares, factor = adjusted(counted)
        method = f"fallback: weighted diluted shares {trace(counted)}"
    else:
        if cover_filed or any(n.code == "shares_not_positive" for n in result.notes):
            skipped = [n.params for n in result.notes if n.code == "shares_not_positive"]
            raise EngineError(
                f"{result.ticker}: no share count above zero reported",
                code="no_share_count",
                accessions=list(
                    dict.fromkeys(s["accession_no"] for s in skipped if s["accession_no"])
                ),
                params={
                    "ticker": result.ticker,
                    "reason": "none_above_zero",
                    # the counts left out (their notes' params), since a refused run stores none
                    "skipped": skipped,
                },
            )
        raise EngineError(
            f"{result.ticker}: neither shares_outstanding nor diluted_shares reported",
            code="no_share_count",
            accessions=[],
            params={"ticker": result.ticker, "reason": "none_reported"},
        )
    if factor != 1:
        method += f"; × {factor:g} for splits up to {price.date}"
    if cover and latest_diluted is not None:
        diluted_now, _ = adjusted(latest_diluted)
        scale = share_scale(shares, diluted_now)
        if scale is not None:
            result.warn(
                "shares_scale_mismatch",
                wrong_unit(
                    {"cover_shares_adjusted": shares, "tolerance": SHARES_TOLERANCE},
                    latest_diluted,
                    diluted_now,
                    scale,
                ),
                f"Cover-page shares ({shares:,.0f}) and diluted shares ({diluted_now:,.0f}) are "
                f"about {scale:,} times apart, so one was filed in the wrong unit; the cover-page "
                "count is used",
            )
        elif abs(shares / diluted_now - 1) > SHARES_TOLERANCE:
            result.warn(
                "shares_cover_differs",
                {
                    "cover_shares_adjusted": shares,
                    "diluted_shares_adjusted": diluted_now,
                    "tolerance": SHARES_TOLERANCE,
                },
                f"Cover-page shares ({shares:,.0f}) differ from diluted shares ({diluted_now:,.0f})"
                f" by more than {SHARES_TOLERANCE:.0%}",
            )
    sources = [src.filing(counted)]
    if factor != 1:
        sources.append(src.market("yahoo", result.ticker, "splits", basis(counted), price.date))
    return result.add("shares", shares, method, sources=sources)


def _market(
    conn: sqlite3.Connection,
    history: History,
    result: EngineResult,
    choices: dict[str, UserChoice],
    balance_date: date,
) -> PricePoint:
    """Price, market value, risk-free rate, beta, equity risk premium and terminal growth."""
    price = raw_close(conn, result.ticker, result.as_of)
    result.add(
        "price",
        price.close,
        f"close on {price.date} (Yahoo), as it traded; not used in the valuation",
        sources=_price_sources(conn, result.ticker, price),
    )
    shares = _shares(conn, history, result, price)
    result.add(
        "equity_market_value",
        price.close * shares,
        f"price on {price.date} × shares",
        sources=[src.derived(("price", SINGLE), ("shares", SINGLE))],
    )

    rf = risk_free_rate(conn, result.as_of)
    result.add(
        "risk_free",
        rf.rate,
        f"{rf.series} on {rf.date} (FRED)",
        sources=[src.market("fred", rf.series, "yield", rf.date, rf.date)],
    )

    pairs = aligned_weekly_returns(conn, result.ticker, result.as_of, BETA_WEEKS)
    raw = fm.ols_beta(pairs.stock, pairs.market)
    result.add(
        "beta",
        fm.blume_adjusted_beta(raw),
        f"Blume-adjusted OLS beta of {BETA_WEEKS} weekly total returns vs {MARKET_INDEX}, weeks "
        f"ending {pairs.first_week} to {pairs.last_week}; raw beta {raw:.4f}",
        sources=[
            src.market("yahoo", series, "weekly_total_return", pairs.first_week, pairs.last_week)
            for series in (result.ticker, MARKET_INDEX)
        ],
    )

    first_year = int(choices["erp_first_year"].value)
    erp = equity_risk_premium(conn, result.as_of, first_year)
    years = f"{erp.first_year}-{erp.last_year}"
    erp_sources = _erp_sources(erp.first_year, erp.last_year)
    result.add(
        "erp",
        erp.premium.geometric,
        f"historical geometric premium, {years} ({erp.premium.years} years): {MARKET_INDEX} total "
        f"return vs 10-year Treasury total return from {RISK_FREE_SERIES}",
        sources=erp_sources,
    )
    result.add(
        "erp_std_error",
        erp.premium.std_error,
        f"standard error of the premium, {years}",
        sources=erp_sources,
    )
    result.add(
        "info:erp_arithmetic",
        erp.premium.arithmetic,
        f"arithmetic premium, {years}; information only",
        sources=erp_sources,
    )
    for info_year in ERP_INFO_FIRST_YEARS:
        try:
            alt = equity_risk_premium(conn, result.as_of, info_year)
        except MarketDataError as e:  # an information line never refuses the run (#376 review)
            if e.code != "erp_too_few_years":
                raise
            continue
        result.add(
            f"info:erp_from_{info_year}",
            alt.premium.geometric,
            f"geometric premium {alt.first_year}-{alt.last_year}; information only, not used",
            sources=_erp_sources(alt.first_year, alt.last_year),
        )
    result.add(
        "terminal_growth",
        rf.rate,
        f"= risk-free rate ({rf.series} on {rf.date}), terminal_growth_method risk_free",
        sources=[src.derived(("risk_free", SINGLE), ("terminal_growth_method", SINGLE))],
    )
    result.snapshot |= {
        "index_fetch_sha256": erp.price_fetch_sha256,
        "yield_fetch_sha256": erp.yield_fetch_sha256,
    }
    return price


def _price_sources(conn: sqlite3.Connection, ticker: str, price: PricePoint) -> list[dict]:
    """The close, and when the download has since applied a split, the adjustment that puts it
    back on that day's basis (`raw_close`): its window runs to the download's last date, after
    the as-of date, but it only undoes a later restatement of the same public close."""
    out = [src.market("yahoo", ticker, "close", price.date, price.date)]
    last = one_row(
        conn.execute("SELECT last_date FROM market_fetches WHERE fetch_id = ?", (price.fetch_id,)),
        f"market fetch {price.fetch_id}",
    )["last_date"]
    if price_split_factor(conn, ticker, price.date, date.fromisoformat(last)) != 1:
        out.append(src.market("yahoo", ticker, "splits", price.date, date.fromisoformat(last)))
    return out


def _erp_sources(first_year: int, last_year: int) -> list[dict]:
    """The index and the 10-year yield, year-end to year-end: the first return starts from the
    close and yield at the end of the year before `first_year`."""
    start, end = date(first_year - 1, 12, 31), date(last_year, 12, 31)
    return [
        src.market("yahoo", MARKET_INDEX, "annual_total_return", start, end),
        src.market("fred", RISK_FREE_SERIES, "yield", start, end),
    ]


def cost_of_debt_year(history: History, year: int):
    """D8 for one fiscal year: interest over the average of the two year-end debts (the closing
    debt alone when the opening is not reported). None when the year reports no interest or the
    average is not above zero. Returns (rate, interest, (opening, its facts), (closing, its
    facts)); shared with the inputs' history (backlog #476) so the rule exists once."""
    try:
        interest = resolve("interest", history.year(year), f"FY{year}")
    except EngineError:
        return None
    end, end_used, _, _ = debt_parts(history.year(year))
    start, start_used, _, _ = debt_parts(history.year(year - 1))
    interest = d8_interest(interest, history.year(year), start_used, end_used)
    average = (start + end) / 2 if start_used else end
    if average <= 0:
        return None
    return fm.cost_of_debt(interest.value, average), interest, (start, start_used), (end, end_used)


def _leases_at(opening_debt: list[Fact], closing_debt: list[Fact]) -> tuple[bool, ...]:
    """Whether each year-end debt the average used counted the finance-lease liability (the
    closing one alone when the opening is not reported)."""
    return tuple(
        any(f.canonical_name == "finance_lease_liabilities" for f in debt)
        for debt in ((closing_debt, opening_debt) if opening_debt else (closing_debt,))
    )


def _short_term_at(opening_debt: list[Fact], closing_debt: list[Fact]) -> bool:
    """Whether either year-end debt counted short-term borrowings or commercial paper above zero
    (backlog #527: Microsoft's cash paid for interest on debt leaves out its paper's interest,
    which is paid as a discount at maturity)."""
    return any(
        f.canonical_name in ("short_term_borrowings", "commercial_paper") and f.value
        for f in (*opening_debt, *closing_debt)
    )


def _without_extinguishment(interest: Resolved, extinguishment: Fact | None) -> Resolved:
    """The interest without the gain or loss on paying debt off early that the filing records
    inside it (backlog #610; Coca-Cola): a loss (negative) is taken out and a gain added back, so
    the interest is `interest + value`. Left out, with the figure's trace in the method, when the
    fact is listed in misdated_facts.csv (no older version stands in) or when the interest would
    be at or below zero; a left-out figure is not one of the row's facts."""
    if extinguishment is None:
        return interest
    if is_misdated(EXTINGUISHMENT, extinguishment.fiscal_year, extinguishment.accession_no):
        why = "the filing put another year's figure under this year, misdated_facts.csv"
    elif interest.value + extinguishment.value <= 0:
        why = "it would leave no interest"
    else:
        return Resolved(
            interest.value + extinguishment.value,
            f"{interest.method} - gain or loss on early extinguishment of debt (recorded in "
            f"interest expense; a loss is taken out, a gain added back): {trace(extinguishment)}",
            interest.fallback,
            (*interest.facts, extinguishment),
        )
    return Resolved(
        interest.value,
        f"{interest.method} (gain or loss on early extinguishment of debt left out, {why}: "
        f"{trace(extinguishment)})",
        interest.fallback,
        interest.facts,
    )


def _incurred(
    interest: Resolved,
    capitalised: Fact | None,
    non_debt: Fact | None,
    extinguishment: Fact | None = None,
) -> Resolved:
    """The interest on debt incurred in the year (backlog #533; ExxonMobil, and J&J from #540): the
    interest without the gain or loss on paying debt off early (backlog #610, Coca-Cola), less
    the part the filing says is not on debt, plus the interest capitalised. A non-debt figure
    below zero or not below the interest, or a negative capitalised figure, is left out, and the
    method says so with the figure's trace (backlog #540); a left-out figure is not one of the
    row's facts."""
    interest = _without_extinguishment(interest, extinguishment)
    if non_debt is not None:
        if 0 <= non_debt.value < interest.value:
            interest = Resolved(
                interest.value - non_debt.value,
                f"{interest.method} - interest not on debt: {trace(non_debt)}",
                interest.fallback,
                (*interest.facts, non_debt),
            )
        else:
            why = "below zero" if non_debt.value < 0 else "not below the interest"
            interest = Resolved(
                interest.value,
                f"{interest.method} (interest not on debt left out, {why}: {trace(non_debt)})",
                interest.fallback,
                interest.facts,
            )
    if capitalised is not None:
        if capitalised.value >= 0:
            interest = Resolved(
                interest.value + capitalised.value,
                f"{interest.method} + interest capitalised (interest incurred = expensed + "
                f"capitalised, ASC 835-20): {trace(capitalised)}",
                interest.fallback,
                (*interest.facts, capitalised),
            )
        else:
            interest = Resolved(
                interest.value,
                f"{interest.method} (interest capitalised left out, below zero: "
                f"{trace(capitalised)})",
                interest.fallback,
                interest.facts,
            )
    return interest


def d8_interest(
    interest: Resolved,
    get: Callable[[str], Fact | None],
    opening_debt: list[Fact],
    closing_debt: list[Fact],
) -> Resolved:
    """D8's interest on the same basis as the average debt it is divided by. Never on the cash
    `interest_paid` fallback, and never mixing bases: a year whose average debt counted the
    finance-lease liability at one year end only keeps its interest.

    1. Interest paid on debt, where the map reads it (backlog #527: Microsoft, whose interest
       expense is net of the interest it capitalises): summed with the year's finance-lease
       interest, when the leases were counted at both year ends and no short-term borrowings or
       commercial paper at either (the cash paid leaves out the paper's interest). Any other year
       keeps its interest: without leases the 10-Ks name no capitalising, and a cash figure that
       misses part of the debt would mix bases.
    2. Otherwise, where the map reads them (backlog #533: ExxonMobil, whose interest expense is
       net of the interest it capitalises and holds some that is not on debt; backlog #540: J&J,
       capitalised interest only), the interest less
       the part not on debt plus the interest capitalised: interest incurred on debt = expensed
       on debt + capitalised (ASC 835-20), on the basis of its debt. First, where the map reads
       it (backlog #610: Coca-Cola), the gain or loss on paying debt off early that the interest
       line holds is taken out (ASC 470-50-40-2: it belongs to the year of the extinguishment, not
       to the cost of carrying the debt).
    3. Then the year's finance-lease interest added to an interest line that is debt only by its
       tag (backlog #497: Walmart), when the leases were counted at both year ends. An interest
       with no facts is never debt only (backlog #534).
    4. Otherwise the interest as resolved."""
    if interest.fallback:
        return interest
    leases = _leases_at(opening_debt, closing_debt)
    lease, paid = get(LEASE_INTEREST), get(PAID_ON_DEBT)
    if paid is not None:
        if all(leases) and lease is not None and not _short_term_at(opening_debt, closing_debt):
            return Resolved(
                paid.value + lease.value,
                f"interest paid on debt (cash, before capitalised interest): {trace(paid)} + "
                f"finance lease interest: {trace(lease)} (in place of {interest.method})",
                False,
                (paid, lease),
            )
        return interest
    debt_only = bool(interest.facts) and all(
        f.xbrl_concept in DEBT_ONLY_INTEREST_TAGS for f in interest.facts
    )
    interest = _incurred(interest, get(CAPITALISED), get(NON_DEBT), get(EXTINGUISHMENT))
    if lease is None or not debt_only or not all(leases):
        return interest
    return Resolved(
        interest.value + lease.value,
        f"{interest.method} + finance lease interest: {trace(lease)}",
        interest.fallback,
        (*interest.facts, lease),
    )


def _cost_of_debt(history: History, fiscal_years: list[int], result: EngineResult) -> None:
    """Interest over average debt, from the newest fiscal year that reports both (D8)."""
    if result.value_of("debt") == 0:
        result.add(
            "cost_of_debt",
            0.0,
            "no debt at the balance date: not used (weight 0)",
            sources=[src.rule("no_debt")],
        )
        return
    for year in reversed(fiscal_years):
        found = cost_of_debt_year(history, year)
        if found is None:
            continue
        kd, interest, (start, start_used), (end, end_used) = found
        opening = f"FY{year - 1} {start:,.0f}" if start_used else f"FY{year - 1} not reported"
        result.add(
            "cost_of_debt",
            kd,
            f"FY{year} interest / average debt ({opening}, FY{year} {end:,.0f}); {interest.method}",
            sources=[src.filing(f) for f in (*interest.facts, *start_used, *end_used)],
        )
        _year_end_rounding_notes(start_used, end_used, result=result)
        if not COST_OF_DEBT_BOUNDS[0] <= kd <= COST_OF_DEBT_BOUNDS[1]:
            low, high = COST_OF_DEBT_BOUNDS
            result.warn(
                "cost_of_debt_out_of_bounds",
                {"cost_of_debt": kd, "low": low, "high": high},
                f"Cost of debt {kd:.2%} is outside {COST_OF_DEBT_BOUNDS}",
            )
        break
    else:
        raise EngineError(
            f"{result.ticker}: no fiscal year in {fiscal_years} reports interest "
            "(interest_expense | interest_paid) with debt",
            code="no_interest_with_debt",
            params={"ticker": result.ticker, "fiscal_years": list(fiscal_years)},
        )


def _year_end_rounding_notes(*used: list[Fact], result: EngineResult) -> None:
    """A rounding note for each counted current portion at a fiscal year end the cost of debt
    averages over (backlog #451). When the balance sheet's note names the same figure (same
    date and filing), that note gains `cost_of_debt` in its assumptions instead of a second
    note. A year's facts are its own fiscal-year facts, so each is dated at its year end."""
    named = {
        (n.params["period_end"], n.params["accession_no"]): n
        for n in result.notes
        if n.code == "debt_current_within_rounding"
    }
    for facts in used:
        for fact in facts:
            note = rounding_note(fact, fact.period_end, "cost_of_debt_average", ["cost_of_debt"])
            if note is None:
                continue
            key = (note.params["period_end"], note.params["accession_no"])
            if key not in named:
                named[key] = note
                result.notes.append(note)
            elif "cost_of_debt" not in named[key].params["assumptions"]:
                named[key].params["assumptions"].insert(1, "cost_of_debt")


def _sum(result: EngineResult, item: str, years: list[int]) -> float:
    return sum(result.value_of(f"history:{item}", f"FY{y}") for y in years)


def _nonzero(
    result: EngineResult,
    divisor: float,
    ratio: str,
    divisor_item: str,
    period: str,
    period_kind: str,
    fact: Fact | None = None,
) -> None:
    """Refuse with a code when a divisor on the way to a run is exactly zero (backlog #383): a
    `ZeroDivisionError` would carry no reason the app can show. `period_kind` says what `period`
    is (one quarter, one year, or a sum over quarters or years), so the app never parses it.

    One quarter or year comes with the divisor's `fact`, and the refusal names its period end and
    the filing that gives it (`accession_no`; None for a figure Warren derived, whose filings are
    `inputs`), so the app can show the date and link the report (backlog #381). A sum has no
    single filing and takes none."""
    # closed sets, checked with a RuntimeError that python -O keeps (backlog #522); unlike
    # `require_code`, None is refused too: every one of these params is required
    for kind, value, allowed in (
        ("ratio", ratio, ZERO_DIVISOR_RATIOS),
        ("item", divisor_item, ZERO_DIVISOR_ITEMS),
        ("period kind", period_kind, ZERO_DIVISOR_PERIOD_KINDS),
    ):
        if value not in allowed:
            raise RuntimeError(f"unknown zero_divisor {kind} {value!r}")
    if (fact is not None) != (period_kind in ("quarter", "year")):
        # one quarter or year names its filing, a sum names none
        raise RuntimeError(f"zero_divisor period kind {period_kind!r} with fact={fact is not None}")
    if divisor == 0:
        filing = (
            {
                "period_end": fact.period_end.isoformat(),
                "accession_no": fact.accession_no,
                "inputs": list(fact.inputs),
            }
            if fact is not None
            else {}
        )
        raise EngineError(
            f"{result.ticker}: {divisor_item} is zero in {period}, so {ratio} can't be computed",
            code="zero_divisor",
            accessions=fact_accessions(fact),
            params={
                "ticker": result.ticker,
                "ratio": ratio,
                "divisor": divisor_item,
                "period": period,
                "period_kind": period_kind,
            }
            | filing,
        )


def _ratio(
    result: EngineResult,
    numerator: float,
    divisor: float,
    ratio: str,
    divisor_item: str,
    period: str,
    period_kind: str,
    fact: Fact | None = None,
) -> float:
    """`numerator / divisor` for a forecast ratio, refused by `_nonzero` on a zero divisor."""
    _nonzero(result, divisor, ratio, divisor_item, period, period_kind, fact)
    return numerator / divisor


def _drivers(
    history: History,
    comparisons: list,
    fiscal_years: list[int],
    last_year: int,
    last_quarter: int,
    result: EngineResult,
) -> None:
    span = f"FY{fiscal_years[0]}-FY{fiscal_years[-1]}"
    periods = [
        quarter_label(*step_quarter(last_year, last_quarter, step))
        for step in range(1, QUARTERS + 1)
    ] + list(YEARS)

    # revenue growth (D2): same-filing 10-K comparatives, averaged, fading to terminal growth
    recent = comparisons[:HISTORY_YEARS]
    if len(recent) < HISTORY_YEARS:
        raise EngineError(
            f"{result.ticker}: {HISTORY_YEARS} annual reports with comparatives needed",
            code="too_few_comparatives",
            params={"ticker": result.ticker, "needed": HISTORY_YEARS, "found": len(recent)},
        )
    for c in recent:
        _nonzero(
            result,
            c.prior.value,
            "revenue_growth",
            "revenue",
            f"FY{c.fiscal_year - 1}",
            "year",
            c.prior,
        )
    start = sum(c.growth for c in recent) / len(recent)
    terminal = result.value_of("terminal_growth")
    detail = "; ".join(
        f"FY{c.fiscal_year} {c.growth:+.2%} ({_tag(c.current)}, {c.current.accession_no})"
        for c in recent
    )
    growth_sources = [src.filing(f) for c in recent for f in (c.current, c.prior)]
    growth_sources.append(src.derived(("terminal_growth", SINGLE)))
    for i, period in enumerate(periods):
        year = i // 4 + 1 if i < QUARTERS else QUARTERS // 4 + 1 + (i - QUARTERS)
        growth = start + (terminal - start) * (year - 1) / 4
        result.add(
            "revenue_growth",
            growth,
            f"forecast year {year} of 5: 3-year same-filing average {start:+.2%} fading linearly "
            f"to terminal growth {terminal:.2%}"
            + (" (vs the same quarter a year earlier)" if i < QUARTERS else "")
            + f". {detail}",
            period,
            sources=growth_sources,
        )

    # operating margin: by fiscal quarter over the last 12 quarters; annual for Y3-Y5
    margins: dict[int, list[float]] = defaultdict(list)
    margin_rows: dict[int, list[tuple[str, str]]] = defaultdict(list)
    used = []
    for step in range(-HISTORY_QUARTERS + 1, 1):
        year, quarter = step_quarter(last_year, last_quarter, step)
        get = history.quarter(year, f"Q{quarter}")
        revenue = get("revenue")
        if revenue is None:
            continue
        ebit = resolve("ebit", get, f"FY{year} Q{quarter}")
        label = quarter_label(year, quarter)
        margins[quarter].append(
            _ratio(
                result,
                ebit.value,
                revenue.value,
                "operating_margin",
                "revenue",
                label,
                "quarter",
                revenue,
            )
        )
        result.read("operating_margin", label, revenue)
        used.append(
            label
            + (" (fallback)" if ebit.fallback else "")
            + _basis_mark(result, label, revenue, ebit.facts)
        )
        result.add(
            "history:ebit",
            ebit.value,
            ebit.method,
            label,
            sources=[src.filing(f) for f in ebit.facts],
        )
        result.add(
            "history:revenue", revenue.value, trace(revenue), label, sources=[src.filing(revenue)]
        )
        margin_rows[quarter] += [("history:ebit", label), ("history:revenue", label)]
    annual_margin = _ratio(
        result,
        _sum(result, "ebit", fiscal_years),
        _sum(result, "revenue", fiscal_years),
        "operating_margin",
        "revenue",
        span,
        "years_sum",
    )
    for period in periods:
        if period in YEARS:
            margin = annual_margin
            method = f"Σ EBIT / Σ revenue, {span}"
            inputs = _yearly(("ebit", "revenue"), fiscal_years)
        else:
            quarter = int(period[-1])
            if len(margins[quarter]) < MIN_QUARTERS_PER_LABEL:
                raise EngineError(
                    f"{result.ticker}: fewer than {MIN_QUARTERS_PER_LABEL} reported Q{quarter} in "
                    f"the last {HISTORY_QUARTERS} quarters",
                    code="too_few_quarters",
                    params={
                        "ticker": result.ticker,
                        "quarter": quarter,
                        "needed": MIN_QUARTERS_PER_LABEL,
                        "found": len(margins[quarter]),
                        "window": HISTORY_QUARTERS,
                    },
                )
            margin = sum(margins[quarter]) / len(margins[quarter])
            method = f"average Q{quarter} EBIT / revenue of the last {HISTORY_QUARTERS} quarters"
            inputs = margin_rows[quarter]
        result.add(
            "operating_margin",
            margin,
            method + f" (quarters used: {', '.join(used)})" if period not in YEARS else method,
            period,
            sources=[src.derived(*inputs)],
        )

    # tax rate, reinvestment and working capital: 3-year annual ratios
    revenue_sum = _sum(result, "revenue", fiscal_years)
    tax_inputs = _yearly(("tax", "pretax"), fiscal_years)
    tax_sources = [src.derived(*tax_inputs)]
    tax_sum = _sum(result, "tax", fiscal_years)
    pretax_sum = _sum(result, "pretax", fiscal_years)
    if uses_statutory_tax(pretax_sum, revenue_sum):
        clipped, tax_method = _statutory_tax(
            result, fiscal_years, span, tax_sum, pretax_sum, revenue_sum
        )
        tax_inputs = _yearly(("tax", "pretax", "revenue"), fiscal_years)
        tax_sources = [src.rule("statutory_tax_rate"), src.derived(*tax_inputs)]
    else:
        years = tax_years(
            {
                y: (
                    result.value_of("history:pretax", f"FY{y}"),
                    result.value_of("history:tax", f"FY{y}"),
                )
                for y in fiscal_years
            }
        )
        if years.loss or years.outside:
            tax, tax_method = _tax_kept_years(
                result, fiscal_years, years, span, tax_sum, pretax_sum
            )
        else:
            tax = _ratio(result, tax_sum, pretax_sum, "tax_rate", "pretax", span, "years_sum")
            tax_method = f"Σ income tax / Σ pretax income, {span}"
        clipped = min(max(tax, TAX_RATE_BOUNDS[0]), TAX_RATE_BOUNDS[1])
        if clipped != tax:
            low, high = TAX_RATE_BOUNDS
            result.warn(
                "tax_rate_clipped",
                {"tax_rate": tax, "clipped_to": clipped, "low": low, "high": high},
                f"Effective tax rate {tax:.1%} clipped to {clipped:.0%}",
            )
            tax_method += f"; {tax:.2%} clipped to {TAX_RATE_BOUNDS}"
    ratio_inputs = {
        "da_pct": _yearly(("d_and_a", "revenue"), fiscal_years),
        "capex_pct": _yearly(("capex", "revenue"), fiscal_years),
        "nwc_pct": _yearly(("nwc", "revenue"), fiscal_years),
    }
    ratios = {
        "tax_rate": (clipped, tax_method),
        "da_pct": (
            _ratio(
                result,
                _sum(result, "d_and_a", fiscal_years),
                revenue_sum,
                "da_pct",
                "revenue",
                span,
                "years_sum",
            ),
            f"Σ D&A / Σ revenue, {span}",
        ),
        "capex_pct": (
            _ratio(
                result,
                _sum(result, "capex", fiscal_years),
                revenue_sum,
                "capex_pct",
                "revenue",
                span,
                "years_sum",
            ),
            f"Σ capex / Σ revenue, {span}",
        ),
        "nwc_pct": (
            sum(
                _ratio(
                    result,
                    result.value_of("history:nwc", f"FY{y}"),
                    result.value_of("history:revenue", f"FY{y}"),
                    "nwc_pct",
                    "revenue",
                    f"FY{y}",
                    "year",
                    history.year(y)("revenue"),
                )
                for y in fiscal_years
            )
            / len(fiscal_years),
            f"average year-end operating working capital / revenue, {span}",
        ),
    }
    for name, (value, method) in ratios.items():
        for period in periods:
            sources = tax_sources if name == "tax_rate" else [src.derived(*ratio_inputs[name])]
            result.add(name, value, method, period, sources=sources)
    statutory = any(s["kind"] == "rule" for s in tax_sources)
    kept_years_note = any(n.code in KEPT_YEARS_NOTES for n in result.notes)
    result.add(
        "debt_tax_rate",
        clipped,
        tax_method if statutory or kept_years_note else f"effective tax rate, {span}",
        sources=tax_sources,
    )


@dataclass(frozen=True)
class TaxYears:
    """Which of the window's fiscal years the tax rate reads (backlogs #393 and #400)."""

    loss: list[int]  # pretax of zero or below
    outside: list[int]  # profitable, with an own rate outside TAX_RATE_BOUNDS
    outside_left_out: bool  # False when every profitable year is outside
    kept: list[int]


def tax_years(pretax_tax: dict[int, tuple[float, float]]) -> TaxYears:
    """Sort the window's years, given `{year: (pretax, tax)}`, for a window above
    `PRETAX_MARGIN_FLOOR`. A loss year (pretax ≤ 0) is left out (#393): its tax benefit is a refund
    on a loss, not the rate profits pay. A profitable year whose own rate is outside
    `TAX_RATE_BOUNDS` is left out too (#400): a rate that far out comes from a one-off (the 2017
    tax reform's charge or remeasurement, a settlement), not from the rate profits pay; unless every
    profitable year is outside, when there would be nothing left to read and all are kept. The kept
    years are never empty and their pretax is above zero: a window above the floor has a
    profitable year (#393's proof), and either one of them is inside or all are kept."""
    low, high = TAX_RATE_BOUNDS
    years = sorted(pretax_tax)
    loss = [y for y in years if pretax_tax[y][0] <= 0]
    profitable = [y for y in years if y not in loss]
    # pretax > 0, so the division is safe
    outside = [y for y in profitable if not low <= pretax_tax[y][1] / pretax_tax[y][0] <= high]
    left_out = len(outside) < len(profitable)
    kept = [y for y in profitable if not (left_out and y in outside)]
    return TaxYears(loss, outside, bool(outside) and left_out, kept)


def uses_statutory_tax(pretax_sum: float, revenue_sum: float) -> bool:
    """Whether a window's tax rate is the statutory rate (backlog #385): its pretax income is at
    or below `PRETAX_MARGIN_FLOOR` of its revenue. A multiplication, so a zero pretax sum never
    reaches a division. Shared by the engine and `inputs`' `kept_years_differ_today` (#489)."""
    return pretax_sum <= PRETAX_MARGIN_FLOOR * revenue_sum


# The notes that say the tax rate reads only some of the window's years.
KEPT_YEARS_NOTES = ("tax_rate_loss_year_left_out", "tax_rate_outside_year_left_out")


def _tax_kept_years(
    result: EngineResult,
    fiscal_years: list[int],
    years: TaxYears,
    span: str,
    tax_sum: float,
    pretax_sum: float,
) -> tuple[float, str]:
    """The effective rate of the window's kept years (`tax_years`) and its notes, for a window
    above `PRETAX_MARGIN_FLOOR` that holds a loss year (#393) or a profitable year whose own rate
    is outside `TAX_RATE_BOUNDS` (#400). Both notes carry the same kept years and rates."""
    kept = years.kept
    kept_tax = _sum(result, "tax", kept)
    kept_pretax = _sum(result, "pretax", kept)
    rate = _ratio(result, kept_tax, kept_pretax, "tax_rate", "pretax", span, "years_sum")
    effective = tax_sum / pretax_sum
    units = [
        s["unit"]
        for s in result.sources.get(("history:pretax", f"FY{fiscal_years[-1]}"), [])
        if s["kind"] == "filing"
    ]
    low, high = TAX_RATE_BOUNDS
    kept_labels = [f"FY{y}" for y in kept]
    kept_text = ", ".join(kept_labels)
    shared = {
        "kept_years": kept_labels,
        "tax_sum": tax_sum,
        "pretax_sum": pretax_sum,
        "effective_rate": effective,
        "kept_tax_sum": kept_tax,
        "kept_pretax_sum": kept_pretax,
        "rate": rate,
        "rate_used": min(max(rate, low), high),
        "clipped": not low <= rate <= high,
        "currency": units[0] if units else None,
        "assumptions": ["tax_rate", "debt_tax_rate"],
    }
    reasons = []
    if years.loss:
        loss_labels = [f"FY{y}" for y in years.loss]
        loss_text = ", ".join(loss_labels)
        were = "was a loss year" if len(years.loss) == 1 else "were loss years"
        # with an outside year left out too, say where the missing year went (product lead)
        also = ""
        if years.outside_left_out:
            out = [f"FY{y}" for y in years.outside]
            verb = "is" if len(out) == 1 else "are"
            also = f" ({', '.join(out)} {verb} also left out, see the next note)"
        result.warn(
            "tax_rate_loss_year_left_out",
            {"period": span, "loss_years": loss_labels, **shared},
            f"{loss_text} {were}, so the tax rate is read from {kept_text} only{also}: "
            f"{rate:.1%} instead of {effective:.1%} over {span}",
        )
        reasons.append(f"{loss_text}, {'a loss year' if len(years.loss) == 1 else 'loss years'}")
    if years.outside:
        labels = [f"FY{y}" for y in years.outside]
        own = [
            result.value_of("history:tax", y) / result.value_of("history:pretax", y) for y in labels
        ]
        one = len(labels) == 1
        bounds = f"{low:.0%} to {high:.0%}"
        head = (
            f"{', '.join(labels)}'s own tax rate{'' if one else 's'} "
            f"{'was' if one else 'were'} {', '.join(f'{r:.1%}' for r in own)}"
        )
        if years.outside_left_out:
            text = (
                f"{head}, outside {bounds}, so the tax rate is read from {kept_text} only: "
                f"{rate:.1%} instead of {effective:.1%} over {span}"
            )
            reasons.append(f"{', '.join(labels)}, own rate outside {bounds}")
        else:
            every = "the only profitable year" if one else "every profitable year"
            text = (
                f"{head}, outside {bounds}, but {'it is' if one else 'they are'} {every}, so "
                f"none is left out: the tax rate is read from {kept_text}: {rate:.1%}"
            )
        result.warn(
            "tax_rate_outside_year_left_out",
            {
                "period": span,
                "outside_years": labels,
                "outside_rates": own,
                "low": low,
                "high": high,
                "outside_left_out": years.outside_left_out,
                **shared,
            },
            text,
        )
    if not reasons:
        return rate, f"Σ income tax / Σ pretax income, {kept_text}"
    return (
        rate,
        f"Σ income tax / Σ pretax income, {kept_text} ({', left out; '.join(reasons)}, left out)",
    )


def _statutory_tax(
    result: EngineResult,
    fiscal_years: list[int],
    span: str,
    tax_sum: float,
    pretax_sum: float,
    revenue: float,
) -> tuple[float, str]:
    """The statutory rate and its note, for a run whose three-year pretax income is at or below
    `PRETAX_MARGIN_FLOOR` of its revenue (backlog #385): the effective rate on such a sum is noise
    (or its sign is meaningless), and future profits pay the statutory rate. No clip applies."""
    try:
        law = statutory_rate(TAX_JURISDICTION, result.as_of)
    except StatutoryRateError as e:
        # Warren's table of laws has no row for this country and date (backlog #395)
        raise EngineError(
            f"{e}; the run's three-year pretax income is at or below "
            f"{PRETAX_MARGIN_FLOOR:.0%} of revenue, so it needs the statutory rate",
            code="no_statutory_rate",
            params={"jurisdiction": TAX_JURISDICTION, "as_of": result.as_of.isoformat()},
        ) from e
    units = [
        s["unit"]
        for s in result.sources.get(("history:pretax", f"FY{fiscal_years[-1]}"), [])
        if s["kind"] == "filing"
    ]
    margin = pretax_sum / revenue if revenue else None
    shown = f"{margin:.1%} of revenue" if margin is not None else "with no revenue"
    result.warn(
        "tax_rate_statutory",
        {
            "tax_sum": tax_sum,
            "pretax_sum": pretax_sum,
            "revenue_sum": revenue,
            "currency": units[0] if units else None,
            "pretax_margin": margin,
            "effective_rate": tax_sum / pretax_sum if pretax_sum else None,
            "floor": PRETAX_MARGIN_FLOOR,
            "period": span,
            "rate": law.rate,
            "jurisdiction": law.jurisdiction,
            "law": law.law,
            "enacted_on": law.enacted_on.isoformat(),
            "applies_from": law.applies_from.isoformat(),
            "source": law.source,
            "assumptions": ["tax_rate", "debt_tax_rate"],
        },
        f"Pretax income over {span} is {shown}, at or below {PRETAX_MARGIN_FLOOR:.0%}, so the "
        f"effective tax rate means little; the {law.jurisdiction} federal statutory rate of "
        f"{law.rate:.0%} is used instead",
    )
    return law.rate, (
        f"{law.jurisdiction} federal statutory rate ({law.law}, enacted {law.enacted_on}, "
        f"applies from {law.applies_from}); "
        f"Σ pretax income {span} at or below {PRETAX_MARGIN_FLOOR:.0%} of Σ revenue"
    )


# the run parts that read revenue (backlog #297), in note order, with their English words
MEANING_PARTS = {
    "seed": "the revenue the forecast starts from",
    "operating_margin": "the quarterly operating margins",
    "history": "the annual margin and the D&A, capex and working-capital shares",
}


def _label_order(label: str) -> tuple[int, int]:
    """FY2019Q3 -> (2019, 3); a year FY2019 sorts after its Q4."""
    return int(label[2:6]), int(label[7]) if len(label) > 6 else 5


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _meaning_notes(
    result: EngineResult, changes: list[MeaningChange], filed_at: dict[str, date]
) -> None:
    """One `run_mixes_meanings` note per change of meaning whose revenue figures the run reads
    together are not like for like (backlog #297 item 1; the rule of the series note, v0.9.50).
    Values, rows and methods are unchanged: a note only."""
    facts = {k: f for part in result.revenue_read.values() for k, f in part.items()}
    for change in dating_changes(facts.values(), changes, filed_at):
        state = {k: state_for_change(f, change, changes, filed_at) for k, f in facts.items()}
        if not mixes_meanings(state.values()):
            continue
        parts = [
            p
            for p in MEANING_PARTS
            if mixes_meanings(state[k] for k in result.revenue_read.get(p, {}))
        ]
        split = [
            y
            for y in sorted(result.seed_years_times_share)
            if mixes_meanings(state[k] for k in state if k == f"FY{y}" or k.startswith(f"FY{y}Q"))
        ]
        result.notes.append(_meaning_note(change, state, parts, split))


def _meaning_note(
    change: MeaningChange, state: Mapping[str, str], parts: list[str], split: list[int]
) -> Coded:
    groups = {
        s: sorted((k for k, v in state.items() if v == s), key=_label_order)
        for s in ("old", "new", "mixed", "other")
    }
    day = change.filed_at.isoformat()
    gap = max(abs(new / old - 1) for _s, _e, old, new in change.periods)
    said = []
    if groups["old"]:
        verb = "carries" if len(groups["old"]) == 1 else "carry"
        said.append(f"{_and(groups['old'])} {verb} the tag's earlier meaning")
    if groups["new"]:
        said.append(f"{_and(groups['new'])} the meaning the {change.form} filed {day} gave it")
    if groups["mixed"]:
        said.append(
            f"{_and(groups['mixed'])} a mix of both (worked out from figures filed on both sides)"
        )
    if groups["other"]:
        said.append(f"{_and(groups['other'])} another tag, of unknown meaning")
    if parts:
        where = (
            "These are worked out on revenue that is not like for like: "
            f"{_and([MEANING_PARTS[p] for p in parts])}."
        )
    else:
        where = (
            "Each part of the run is on one meaning, but not the same one, so the margins and "
            "shares may not match the revenue the forecast starts from."
        )
    if split:
        years = _and([f"FY{y}" for y in split])
        where += (
            f" For {years} the forecast starts from the year's total as filed, split by its "
            "quarters' shares, so only the split between quarters mixes the two."
        )
    text = (
        f"This run reads revenue as {change.xbrl_concept} with more than one meaning: "
        f"{'; '.join(said)}. {where} On the periods the change shows, the two meanings differ "
        f"by up to {gap:.1%}; there the earlier meaning is still filed, under "
        f"{change.other_concept}. This says nothing about other changes within either side."
    )
    return Coded(
        "run_mixes_meanings",
        {
            "item": change.canonical_name,
            "tag": change.xbrl_concept,
            "other_tag": change.other_concept,
            "changed_on": day,
            "form": change.form,
            "accession_no": change.accession_no,
            "old_periods": groups["old"],
            "new_periods": groups["new"],
            "mixed_periods": groups["mixed"],
            "other_tag_periods": groups["other"],
            "parts": parts,
            "seed_split_years": split,
            "largest_gap": gap,
        },
        text,
    )


def _basis_mark(result: EngineResult, label: str, revenue: Fact, ebit: Iterable[Fact]) -> str:
    """A margin quarter's mark in the margin method, and a note when its revenue and EBIT sit on
    two bases (backlog #279): "(two bases)", "(one basis)" when a fact was put on one basis, or
    nothing."""
    facts = [revenue, *ebit]
    kinds = {f.canonical_name: basis_kind(f) for f in facts}
    if not two_bases(kinds.values()):
        return " (one basis)" if any(f.one_basis for f in facts) else ""
    groups = {
        BASIS_PARAMS[k]: sorted(n for n, kind in kinds.items() if kind == k) for k in BASIS_WORDS
    }
    words = [
        f"{' and '.join(n.replace('_', ' ') for n in groups[BASIS_PARAMS[k]])} {BASIS_WORDS[k]}"
        for k in BASIS_WORDS
        if groups[BASIS_PARAMS[k]]
    ]
    result.warn(
        "margin_quarter_two_bases",
        {"period": label, **groups},
        f"{label}'s operating margin divides figures that are not on one basis: "
        f"{'; '.join(words)}. It is one of the {HISTORY_QUARTERS} quarters the quarterly "
        "margins average.",
    )
    return " (two bases)"


# the basis kinds a note names, in order, with their English words (professor, #279 review:
# "restated" is kept for the code, the text says "recast", the term for a change of basis).
# `unchanged` only means no second version is public yet, so a figure not given again may still
# be on the old basis (analyst, #279 review): a note lists it apart, never as fine.
BASIS_WORDS = {
    "first_filed": "as first reported",
    "restated": "as recast",
    "no_basis": "worked out from recast and unrecast figures together",
    "unchanged": "not given again since first reported, so possibly still on the old basis",
}
BASIS_PARAMS = {
    "first_filed": "first_filed",
    "restated": "restated",
    "no_basis": "no_basis",
    "unchanged": "not_refiled",
}


def _yearly(items: tuple[str, ...], fiscal_years: list[int]) -> list[tuple[str, str]]:
    """The history rows of `items` for each fiscal year, as derived inputs."""
    return [(f"history:{item}", f"FY{y}") for y in fiscal_years for item in items]


def _snapshot(conn: sqlite3.Connection, cik: str, ticker: str, price: PricePoint) -> dict:
    ingest = conn.execute(
        "SELECT * FROM ingest_runs WHERE cik = ? ORDER BY run_id DESC LIMIT 1", (cik,)
    ).fetchone()
    if ingest is None:
        raise EngineError(
            f"{ticker}: no ingest run recorded", code="no_ingest_run", params={"ticker": ticker}
        )
    return {
        "ingest_run_id": ingest["run_id"],
        "concept_map_sha256": concept_map_sha256(),
        "ingest_concept_map_sha256": ingest["concept_map_sha256"],
        "reading_rules_version": READING_RULES_VERSION,
        "price_fetch_sha256": loaded_fetch(conn, "yahoo", ticker)["content_sha256"],
    }


def post_checks(
    assumptions: Iterable[Assumption], outputs: dict[tuple[str, str], float]
) -> list[str]:
    """The texts of `post_check_notes`, as stored in `runs.notes`."""
    return [n.text for n in post_check_notes(assumptions, outputs)]


def post_check_notes(
    assumptions: Iterable[Assumption], outputs: dict[tuple[str, str], float]
) -> list[Coded]:
    """Warnings about a valuation, from its rows and outputs alone, as codes (backlog #172).

    They read nothing but the run, so they apply to any row set: a baseline, or (M4) one whose
    drivers were shocked.
    """
    assumptions = list(assumptions)
    rows: dict[str, dict[str, float]] = defaultdict(dict)
    for a in assumptions:
        if a.value is not None:  # a choice of method has no number to check
            rows[a.name][a.period] = a.value
    out = []

    # forecast margins far outside the reported quarterly margins behind them
    history = [
        rows["history:ebit"][p] / rows["history:revenue"][p]
        for p in rows.get("history:ebit", {})
        if "Q" in p and rows["history:revenue"].get(p)
    ]
    if len(history) > 1:
        mean = sum(history) / len(history)
        sd = math.sqrt(sum((m - mean) ** 2 for m in history) / (len(history) - 1))
        for period, margin in sorted(rows.get("operating_margin", {}).items()):
            if sd > 0 and abs(margin - mean) > MARGIN_SIGMAS * sd:
                params = {
                    "period": period,
                    "margin": margin,
                    "mean": mean,
                    "sd": sd,
                    "sigmas": MARGIN_SIGMAS,
                    "n_quarters": len(history),
                }
                out.append(
                    Coded(
                        "margin_outside_history",
                        params,
                        f"Operating margin {margin:.1%} in {period} is outside the historical "
                        f"range ({mean:.1%} ± {MARGIN_SIGMAS} × {sd:.1%}, {len(history)} quarters)",
                    )
                )

    # WACC set directly on a what-if (backlog #171): it is an override, not a weighted average,
    # so say when it lies outside the two costs it would average, and that the ERP is out of it
    if dcf.wacc_is_set(assumptions):
        out += _wacc_set_notes(rows, outputs)

    # under the value-driver terminal value the spread no longer drives the value (M4)
    if dcf.terminal_method(assumptions) != dcf.GORDON:
        return out
    growth = rows["terminal_growth"][SINGLE]
    spread = outputs[("wacc", SINGLE)] - growth
    if _thin(spread):
        share = outputs[("terminal_share", SINGLE)]
        params = {
            "spread": spread,
            "threshold": TERMINAL_SPREAD_WARNING,
            "wacc": outputs[("wacc", SINGLE)],
            "terminal_growth": growth,
            "terminal_share": share,
        }
        out.append(
            Coded(
                "thin_terminal_spread",
                params,
                f"WACC − terminal growth is {spread * 100:.2f} points (below "
                f"{TERMINAL_SPREAD_WARNING * 100:.0f}): terminal value is "
                f"{share:.0%} of enterprise value, so the result depends "
                "mostly on terminal growth and WACC",
            )
        )
    # the same check at ERP ± 1 SE (backlog #10): revalue the run's own rows with the ERP moved,
    # the path that made the stored sensitivity; a bound with no value is noted elsewhere (#9)
    std_error = rows.get("erp_std_error", {}).get(SINGLE)
    # with WACC set directly (a what-if, backlog #171) the ERP doesn't enter the rate: no bounds
    if std_error is None or dcf.wacc_is_set(assumptions):
        return out
    erp = rows["erp"][SINGLE]
    bounds = (
        (-1, "erp_minus_1se", "ERP − 1 SE", "lower"),
        (1, "erp_plus_1se", "ERP + 1 SE", "higher"),
    )
    for sign, bound, label, word in bounds:
        try:
            shifted = dcf.value(dcf.with_value(assumptions, "erp", erp + sign * std_error))
        except fm.FinancialMathError:
            continue
        spread = shifted.wacc - growth
        if _thin(spread):
            params = {
                "bound": bound,
                "spread": spread,
                "threshold": TERMINAL_SPREAD_WARNING,
                "wacc": shifted.wacc,
                "terminal_growth": growth,
                "terminal_share": shifted.dcf.terminal_share,
            }
            out.append(
                Coded(
                    "thin_terminal_spread_at_erp_bound",
                    params,
                    f"At {label}, WACC − terminal growth is {spread * 100:.2f} points (below "
                    f"{TERMINAL_SPREAD_WARNING * 100:.0f}): terminal value is "
                    f"{shifted.dcf.terminal_share:.0%} of enterprise value there, so this bound "
                    f"mostly shows how the terminal value reacts to the {word} ERP",
                )
            )
    return out


def _wacc_set_notes(rows: dict, outputs: dict) -> list[Coded]:
    wacc = rows[dcf.WACC_SET][SINGLE]
    cost_of_equity = outputs[("cost_of_equity", SINGLE)]
    debt_after_tax = fm.after_tax_cost_of_debt(
        rows["cost_of_debt"][SINGLE], rows["debt_tax_rate"][SINGLE]
    )
    out = []
    low, high = sorted((debt_after_tax, cost_of_equity))
    if not low <= wacc <= high:
        params = {
            "wacc": wacc,
            "cost_of_equity": cost_of_equity,
            "after_tax_cost_of_debt": debt_after_tax,
        }
        out.append(
            Coded(
                "wacc_outside_its_parts",
                params,
                f"The WACC set here ({wacc:.2%}) is outside the two costs a weighted average "
                f"would lie between (debt after tax {debt_after_tax:.2%}, equity "
                f"{cost_of_equity:.2%}): it is an override, not a weighted average of this "
                "run's costs",
            )
        )
    out.append(
        Coded(
            "erp_bounds_not_computed",
            {},
            "Value per share at ERP ± 1 standard error is not computed: with WACC set directly "
            "the ERP no longer enters the discount rate",
        )
    )
    return out


def _thin(spread: float) -> bool:
    """Below the warning line; a spread of exactly 3 points that floating point lands a hair
    under still counts as 3."""
    return spread < TERMINAL_SPREAD_WARNING - 1e-12


# -- fallback back-test (D11) ------------------------------------------------------------------

FALLBACK_TOLERANCE = 0.05  # median gap between a fallback and its primary item


@dataclass(frozen=True)
class FallbackCheck:
    chain: str
    primary: str
    fallback: str
    gaps: list[tuple[str, int, float]]  # (ticker, fiscal year, (fallback − primary) / |primary|)

    @property
    def median(self) -> float:
        values = sorted(abs(g) for _t, _y, g in self.gaps)
        n = len(values)
        return (values[n // 2] + values[(n - 1) // 2]) / 2 if n else float("nan")

    @property
    def worst(self) -> tuple[str, int, float] | None:
        return max(self.gaps, key=lambda g: abs(g[2])) if self.gaps else None

    @property
    def flagged(self) -> bool:
        return bool(self.gaps) and self.median > FALLBACK_TOLERANCE


def fallback_backtest(conn: sqlite3.Connection, as_of: date) -> list[FallbackCheck]:
    """Each fallback against its primary item, for every company and fiscal year (FY2016-FY2025)
    that reports both."""
    companies = conn.execute("SELECT ticker, cik FROM companies ORDER BY ticker").fetchall()
    annual: dict[str, dict[tuple[str, int], Fact]] = {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for c in companies:
            facts = get_facts(conn, c["cik"], ITEMS, as_of, frequency="annual")
            annual[c["ticker"]] = {
                (f.canonical_name, f.fiscal_year): f for f in facts if f.fiscal_year is not None
            }
    checks = []
    for chain, alternatives in CHAINS.items():
        primary = alternatives[0]
        for fallback in alternatives[1:]:
            gaps = []
            for ticker, by_key in annual.items():
                for year in FISCAL_YEARS:
                    p = [by_key[(n, year)] for n in primary if (n, year) in by_key]
                    f = [by_key[(n, year)] for n in fallback if (n, year) in by_key]
                    if len(p) != len(primary) or len(f) != len(fallback):
                        continue  # the year does not report both
                    base = sum(x.value for x in p)
                    if base:
                        gaps.append((ticker, year, (sum(x.value for x in f) - base) / abs(base)))
            checks.append(FallbackCheck(chain, " + ".join(primary), " + ".join(fallback), gaps))
    return checks
