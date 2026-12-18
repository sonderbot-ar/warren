"""Bookkeeping shared by the market-data adapters: one market_fetches row per download.

Every download is kept (migration 0006). Queries read a symbol's latest fetch, unless the caller
pins fetches with pin_fetches(): rebuilding a stored run pins the downloads it was built from,
so later refreshes don't change what it sees.
"""

import hashlib
import json
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, date, datetime
from types import MappingProxyType
from typing import Any

from shared_kernel.calendar import known_by, last_ended_day
from shared_kernel.coded import Coded, require_code
from shared_kernel.database import inserted_id

ROWS_TABLE = {"yahoo": ("prices", "ticker"), "fred": ("yields", "series")}

# (source, symbol) -> fetch_id, set only inside pin_fetches()
_pins: ContextVar[Mapping[tuple[str, str], int]] = ContextVar(
    "market_fetch_pins", default=MappingProxyType({})
)


# Every code a market refusal can carry (backlog #749): market owns its codes, and a test checks
# each is in the run refusal catalogue (`analysis.coded.ENGINE_REFUSAL_CODES`) the app's text
# covers, so market never imports analysis.
MARKET_REFUSAL_CODES = frozenset(
    {
        "market_data_not_loaded",
        "market_data_not_refreshed",
        "market_year_end_missing",
        "no_price_on_date",
        "too_few_return_weeks",
        "no_risk_free_rate",
        "erp_too_few_years",
    }
)


class MarketDataError(RuntimeError):
    """Market data is missing, unusable, or older than the date a query asks about.

    A refusal a student's run can reach has a `code` from `MARKET_REFUSAL_CODES` and
    `params` (backlog #376); every other one (downloads, pins) has `code` None and is text only."""

    def __init__(self, text: str, code: str | None = None, params: dict | None = None):
        super().__init__(text)
        require_code(code, MARKET_REFUSAL_CODES, "engine refusal")
        self.text, self.code, self.params = text, code, dict(params or {})

    def coded(self) -> Coded | None:
        return None if self.code is None else Coded(self.code, self.params, self.text)


def utc_now() -> datetime:
    return datetime.now(UTC)


def content_sha256(rows: list[Any]) -> str:
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()


def record_fetch(
    conn: sqlite3.Connection, source: str, symbol: str, rows: list[dict], fetched_at: datetime
) -> int:
    """Insert the market_fetches row for a download (inside the caller's transaction)."""
    dates = [r["date"] for r in rows]
    cursor = conn.execute(
        "INSERT INTO market_fetches (source, symbol, fetched_at, first_date, last_date, "
        "row_count, content_sha256) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            source,
            symbol,
            fetched_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            min(dates),
            max(dates),
            len(rows),
            content_sha256(rows),
        ),
    )
    return inserted_id(cursor, f"market_fetches row for the {source} download of {symbol}")


def latest_fetch(conn: sqlite3.Connection, source: str, symbol: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM market_fetches WHERE source = ? AND symbol = ? "
        "ORDER BY fetch_id DESC LIMIT 1",
        (source, symbol),
    ).fetchone()


@contextmanager
def pin_fetches(pins: Mapping[tuple[str, str], int]) -> Iterator[None]:
    """Inside the block, queries on a pinned (source, symbol) read that fetch, not the latest."""
    token = _pins.set({**_pins.get(), **pins})
    try:
        yield
    finally:
        _pins.reset(token)


def selected_fetch(conn: sqlite3.Connection, source: str, symbol: str) -> sqlite3.Row | None:
    """The fetch queries read: the pinned one if there is a pin, else the latest."""
    pinned = _pins.get().get((source, symbol))
    if pinned is None:
        return latest_fetch(conn, source, symbol)
    fetch = conn.execute(
        "SELECT * FROM market_fetches WHERE fetch_id = ? AND source = ? AND symbol = ?",
        (pinned, source, symbol),
    ).fetchone()
    if fetch is None:
        raise MarketDataError(f"Pinned fetch {pinned} is not a {source} download of {symbol}")
    return fetch


def loaded_fetch(conn: sqlite3.Connection, source: str, symbol: str) -> sqlite3.Row:
    """`selected_fetch`, or `MarketDataError` (`market_data_not_loaded`) when nothing is loaded."""
    fetch = selected_fetch(conn, source, symbol)
    if fetch is None:
        raise MarketDataError(
            f"No {source} data for {symbol}: load it first",
            code="market_data_not_loaded",
            params={"source": source, "symbol": symbol},
        )
    return fetch


def fetch_with_hash(conn: sqlite3.Connection, source: str, symbol: str, sha256: str) -> sqlite3.Row:
    """The newest kept download of a symbol with this content hash (to rebuild a stored run)."""
    table, key = ROWS_TABLE[source]
    fetch = conn.execute(
        "SELECT * FROM market_fetches f WHERE source = ? AND symbol = ? AND content_sha256 = ? "
        f"AND EXISTS (SELECT 1 FROM {table} r WHERE r.{key} = f.symbol "
        "AND r.fetch_id = f.fetch_id) ORDER BY fetch_id DESC LIMIT 1",
        (source, symbol, sha256),
    ).fetchone()
    if fetch is None:
        raise MarketDataError(
            f"No kept {source} download of {symbol} with hash {sha256[:12]}: it was replaced "
            "before downloads were kept (migration 0006)"
        )
    return fetch


def fetch_time(fetch: sqlite3.Row) -> datetime:
    """When a download was made, in UTC (rows stored without a zone are UTC)."""
    fetched = datetime.fromisoformat(fetch["fetched_at"].replace("Z", "+00:00"))
    return fetched if fetched.tzinfo else fetched.replace(tzinfo=UTC)


def covered_through(fetch: sqlite3.Row) -> date:
    """The newest as-of date a download can serve: the last day that had ended in New York when
    it was made (backlog #112). `require_coverage` refuses any later date."""
    return last_ended_day(fetch_time(fetch))


def require_coverage(
    conn: sqlite3.Connection, source: str, symbol: str, as_of: date
) -> sqlite3.Row:
    """The fetch a query on `as_of` reads from; it must have been downloaded after as_of ended.

    The day ends at New York midnight (`known_by`), so a download made during the as-of day,
    whose last row may be a mid-session price, is refused like an older one (backlog #112).
    """
    fetch = loaded_fetch(conn, source, symbol)
    fetched = fetch_time(fetch)
    if fetched < known_by(as_of):
        raise MarketDataError(
            f"{source} data for {symbol} was fetched {fetch['fetched_at']}, before the as-of "
            f"date {as_of} ended in New York: refresh it",
            code="market_data_not_refreshed",
            params={
                "source": source,
                "symbol": symbol,
                "fetched_at": fetch["fetched_at"],
                "as_of": as_of.isoformat(),
                "covered_through": covered_through(fetch).isoformat(),
            },
        )
    return fetch


def year_end_values(
    conn: sqlite3.Connection,
    sql: str,
    keys: tuple,
    first_year: int,
    last_year: int,
    what: str,
) -> dict[int, float]:
    """The last value of each calendar year first_year..last_year from (date, value) rows.

    `sql` takes `keys`, then the first and last date. Each year must end with an observation in
    its last week, so a year-end is never taken from a gap or from a partial year.
    """
    values: dict[int, tuple[str, float]] = {}
    for day, value in conn.execute(sql, (*keys, f"{first_year}-01-01", f"{last_year}-12-31")):
        values[int(day[:4])] = (day, value)
    out = {}
    for year in range(first_year, last_year + 1):
        if year not in values or values[year][0] < f"{year}-12-24":
            raise MarketDataError(
                f"{what}: no observation in the last week of {year}",
                code="market_year_end_missing",
                params={"what": what, "year": year},
            )
        out[year] = values[year][1]
    return out
