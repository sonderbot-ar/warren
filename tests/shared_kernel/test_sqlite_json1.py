"""Warren's SQLite must have the JSON1 functions (backlog #826 item 1).

Migrations 0020 and 0021 check stored JSON with `json_valid` and `json_type`, and the run's
simulations list (`domains/orchestration/simulations.py`, `_traced`) reads its shock ids with
`json_each`. Stock SQLite has had JSON1 built in since 3.38; this test says so out loud, so a
build without it fails here with a reason instead of deep inside a migration or a query.
"""

import json

from shared_kernel.database import get_db_connection

WHY = (
    "SQLite without JSON1: migrations 0020 and 0021 (json_valid, json_type) and the "
    "simulations list (json_each) need it"
)


def test_the_connection_has_json_each_and_json_valid(db_path):
    with get_db_connection(db_path) as conn:
        try:
            ids = [
                r[0]
                for r in conn.execute(
                    "SELECT value FROM json_each(?) ORDER BY key", (json.dumps(["a", "b:c"]),)
                )
            ]
            checks = conn.execute(
                "SELECT json_valid('{\"x\": 1}'), json_valid('{x'), json_type('{\"x\": 1}')"
            ).fetchone()
        except Exception as e:  # sqlite3.OperationalError: no such function
            raise AssertionError(f"{WHY}: {e}") from e
    assert ids == ["a", "b:c"], WHY
    assert tuple(checks) == (1, 0, "object"), WHY
