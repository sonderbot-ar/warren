import re
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from shared_kernel.config import DB_PATH

MIGRATIONS_DIR = Path(__file__).parent / "migrations"

# migration files are named NNNN_description.sql, e.g. 0001_init.sql
MIGRATION_PATTERN = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")
# a migration that rebuilds a table other tables reference starts with this line; it runs with
# foreign keys off and commits only if PRAGMA foreign_key_check finds nothing (SQLite's
# documented procedure for changing a table's schema, "Making Other Kinds Of Table Schema Changes")
FOREIGN_KEYS_OFF = "-- foreign_keys: off"


class MissingRow(LookupError):
    """A query that must find a row found none; the message names the row (backlog #907)."""


def one_row(cursor: sqlite3.Cursor, what: str) -> sqlite3.Row:
    """The one row an executed query must find, or `MissingRow("no <what>")`.

    `what` names the table and key, e.g. `"proposal set 12"`, so a missing row is named instead of
    surfacing as `TypeError: 'NoneType' object is not subscriptable`. A NULL column in a row that
    exists is returned as is. `tests/shared_kernel/test_fetchone_guard.py` refuses a keyed
    `fetchone()[...]` that skips this."""
    row = cursor.fetchone()
    if row is None:
        raise MissingRow(f"no {what}")
    return row


def inserted_id(cursor: sqlite3.Cursor, what: str) -> int:
    """The rowid an executed `INSERT` gave its row, or `MissingRow("no <what>")`.

    `cursor.lastrowid` is typed `int | None`; after an `INSERT` on a rowid table it is always the
    new row's id, so this never raises on Warren's tables. It exists so a function that returns an
    id says so in its type, and a cursor that inserted nothing is named instead of returning
    `None` (backlog #905)."""
    rowid = cursor.lastrowid
    if rowid is None:
        raise MissingRow(f"no {what}")
    return rowid


@contextmanager
def get_db_connection(db_path: Path | None = None) -> Generator[sqlite3.Connection, None, None]:
    """Atomic context manager that ensures a connection is SAFELY closed even if an agent crashes.

    Every connection runs in WAL mode (readers are not blocked by a writer) with foreign keys on.
    """
    path = Path(db_path) if db_path is not None else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(path, timeout=10.0)  # seconds to wait for a lock before raising
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")  # persists in the file; cheap to repeat
        conn.execute("PRAGMA foreign_keys=ON;")  # per connection; SQLite defaults it to OFF
        yield conn
    finally:
        conn.close()


def list_migrations(migrations_dir: Path = MIGRATIONS_DIR) -> list[tuple[int, Path]]:
    """Return (version, path) for every migration file, sorted by version. Fails on bad names."""
    migrations = []
    for path in migrations_dir.glob("*.sql"):
        match = MIGRATION_PATTERN.match(path.name)
        if match is None:
            raise ValueError(f"Migration file name must look like 0001_name.sql: {path.name}")
        migrations.append((int(match.group(1)), path))

    migrations.sort()
    versions = [version for version, _ in migrations]
    if len(versions) != len(set(versions)):
        raise ValueError(f"Duplicate migration versions in {migrations_dir}")
    return migrations


def applied_versions(conn: sqlite3.Connection) -> set[int]:
    """Every migration version recorded in schema_version (empty for an empty database)."""
    table = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'schema_version'"
    ).fetchone()
    if table is None:
        return set()
    return {row[0] for row in conn.execute("SELECT version FROM schema_version")}


def current_schema_version(conn: sqlite3.Connection) -> int:
    """Highest applied migration version, or 0 for an empty database."""
    table = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'schema_version'"
    ).fetchone()
    if table is None:
        return 0
    row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
    return row[0] or 0


def apply_migrations(conn: sqlite3.Connection, migrations_dir: Path = MIGRATIONS_DIR) -> list[int]:
    """Apply every migration not yet recorded, in order, each in its own transaction.

    "Not yet recorded", not "above the highest applied": parallel tracks number their migrations
    ahead of merging (backlog #141 took 0019 while M10's 0018 waited on its branch), so a version
    that lands after a higher one must still apply.

    Returns the versions applied (empty when the schema is already up to date).
    A failing migration is rolled back and re-raised; earlier migrations stay applied.
    """
    applied = []
    done = applied_versions(conn)
    for version, path in list_migrations(migrations_dir):
        if version in done:
            continue
        sql = path.read_text()
        keys_off = sql.startswith(FOREIGN_KEYS_OFF)
        # executescript() commits any open transaction before running, so BEGIN lives inside
        # the script. path.stem is safe to inline: MIGRATION_PATTERN allows [a-z0-9_].
        script = (
            f"BEGIN;\n{sql}\n;"
            f"INSERT INTO schema_version (version, name) VALUES ({version}, '{path.stem}');\n"
        )
        if keys_off:
            conn.execute("PRAGMA foreign_keys=OFF;")  # a no-op inside a transaction, so first
        try:
            conn.executescript(script)
            if keys_off and conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise sqlite3.IntegrityError(f"{path.name} leaves rows with broken foreign keys")
            conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            if keys_off:
                conn.execute("PRAGMA foreign_keys=ON;")
        applied.append(version)
    return applied
