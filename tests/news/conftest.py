"""The news tests' database: migrated, with the eight Phase 1 companies and their aliases
(backlog #759; the fixture lived in test_store.py, and six files imported it from there)."""

import json

import pytest

from shared_kernel.database import apply_migrations, get_db_connection

COMPANIES = [
    ("0000320193", "AAPL", ["Apple Inc.", "APPLE INC"]),
    ("0000789019", "MSFT", ["MICROSOFT CORP"]),
    ("0000104169", "WMT", ["Walmart Inc.", "WAL MART STORES INC"]),
    ("0000021344", "KO", ["COCA COLA CO"]),
    ("0000080424", "PG", ["PROCTER & GAMBLE Co"]),
    ("0000200406", "JNJ", ["JOHNSON & JOHNSON"]),
    ("0000018230", "CAT", ["CATERPILLAR INC"]),
    ("0000034088", "XOM", ["EXXON MOBIL CORP"]),
]


def add_companies(conn) -> None:
    """Insert COMPANIES into a migrated database and commit."""
    for cik, ticker, names in COMPANIES:
        conn.execute(
            "INSERT INTO companies (cik, ticker, name, aliases_json) VALUES (?, ?, ?, ?)",
            (cik, ticker, names[0], json.dumps(names)),
        )
    conn.commit()


@pytest.fixture
def conn(db_path):
    with get_db_connection(db_path) as conn:
        apply_migrations(conn)
        add_companies(conn)
        yield conn
