"""No keyed `fetchone()[...]` in first-party code (backlog #907).

`conn.execute(...).fetchone()[...]` on a key with no row raises `TypeError: 'NoneType' object is
not subscriptable`, naming neither the table nor the key (#513). A type checker can't see it
(`fetchone()` is `Any`). This `ast` scan allows a direct subscript only on a query that always
returns exactly one row; everything else uses `shared_kernel.database.one_row` or checks for
`None`. Rules: `docs/designs/backlog-907-missing-row.md`, Step 1.
"""

import ast
import re
from collections import Counter

import pytest

from tests.shared_kernel.test_calendar import ROOT, _source_files

# an aggregate with no GROUP BY (and none of the words below) returns exactly one row
_AGGREGATE = re.compile(r"SELECT\s+(COUNT|MAX|MIN|SUM|TOTAL)\s*\(", re.IGNORECASE)
_FORBIDDEN = re.compile(
    r"\b(GROUP\s+BY|HAVING|LIMIT|UNION|OFFSET|EXCEPT|INTERSECT|OVER)\b", re.IGNORECASE
)
# listed, not matched by prefix: PRAGMA table_info(x) returns no row for a missing table
_PRAGMAS = {"journal_mode", "database_list", "user_version", "foreign_keys"}
_PRAGMA = re.compile(r"PRAGMA\s+(\w+)\s*;?", re.IGNORECASE)

# Step 1 only: today's keyed reads, by file and function, emptied in Step 2
KNOWN = Counter(
    {
        ("domains/evaluation/backtest_batch.py", "reproduce_batch"): 1,
        ("domains/orchestration/report.py", "render"): 2,
        ("domains/orchestration/nodes.py", "simulate"): 1,
        ("domains/llm/review.py", "review_set"): 1,
        ("domains/orchestration/__main__.py", "cmd_reproduce"): 1,
        ("domains/news/__main__.py", "cmd_events"): 1,
        ("domains/analysis/__main__.py", "cmd_reproduce"): 1,
        ("domains/analysis/math_engine.py", "_price_sources"): 1,
    }
)


def _sql_parts(node: ast.expr) -> tuple[str, list[str]] | None:
    """(the text the prefix rule reads, every constant part) of a literal query, else None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value, [node.value]
    if isinstance(node, ast.JoinedStr):
        parts = [v.value for v in node.values if isinstance(v, ast.Constant)]
        first = node.values[0] if node.values else None
        lead = first.value if isinstance(first, ast.Constant) else ""
        return lead, parts
    return None


def always_one_row(sql: tuple[str, list[str]]) -> bool:
    lead, parts = sql
    lead = lead.lstrip()
    if _AGGREGATE.match(lead):
        return not any(_FORBIDDEN.search(p) for p in parts)
    pragma = _PRAGMA.fullmatch(lead.strip())
    return len(parts) == 1 and pragma is not None and pragma.group(1).lower() in _PRAGMAS


def _allowed(fetch: ast.Call) -> bool:
    cursor = fetch.func.value  # the thing fetchone() is called on
    if not (
        isinstance(cursor, ast.Call)
        and isinstance(cursor.func, ast.Attribute)
        and cursor.func.attr == "execute"
        and cursor.args
    ):
        return False  # a cursor kept in a variable, or not an execute call
    sql = _sql_parts(cursor.args[0])
    return sql is not None and always_one_row(sql)


def keyed_reads(source: str, filename: str) -> list[tuple[int, str]]:
    """(line, enclosing function) of every subscript of a `fetchone()` that may find no row."""
    tree = ast.parse(source, filename)
    found = []

    def walk(node: ast.AST, func: str) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            func = node.name
        if (
            isinstance(node, ast.Subscript)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Attribute)
            and node.value.func.attr == "fetchone"
            and not _allowed(node.value)
        ):
            found.append((node.lineno, func))
        for child in ast.iter_child_nodes(node):
            walk(child, func)

    walk(tree, "<module>")
    return found


def test_no_new_keyed_fetchone_reads():
    seen: Counter = Counter()
    where: dict = {}
    for path in _source_files():
        rel = path.relative_to(ROOT).as_posix()
        for line, func in keyed_reads(path.read_text(encoding="utf-8"), rel):
            seen[(rel, func)] += 1
            where.setdefault((rel, func), []).append(line)
    new = seen - KNOWN
    assert not new, (
        "a fetchone() subscript that may find no row; use shared_kernel.database.one_row "
        "or check for None: "
        + ", ".join(f"{rel}:{ln} ({func})" for (rel, func) in new for ln in where[(rel, func)])
    )
    gone = KNOWN - seen
    assert not gone, f"fixed, so remove from KNOWN: {sorted(gone)}"


# the guard's own tests: source fed as strings


@pytest.mark.parametrize(
    "line",
    [
        'conn.execute("SELECT cik FROM companies WHERE ticker = ?", (t,)).fetchone()[0]',
        'cur = conn.execute("SELECT COUNT(*) FROM t")\ncur.fetchone()[0]',
        'conn.execute("SELECT MAX(x) FROM t GROUP BY y").fetchone()[0]',
        'conn.execute("SELECT COUNT(*) OVER () FROM t").fetchone()[0]',
        'conn.execute("select count(*) from t limit 1").fetchone()[0]',
        'conn.execute("PRAGMA table_info(t)").fetchone()[0]',
        "conn.execute(sql).fetchone()[0]",
        'conn.execute(sql="SELECT COUNT(*) FROM t").fetchone()[0]',
        'conn.execute(f"SELECT COUNT(*) FROM {t} GROUP BY y").fetchone()[0]',
        'conn.execute(f"{q} FROM t").fetchone()[0]',
        'conn.execute("SELECT run_id FROM runs").fetchone()["run_id"]',
    ],
)
def test_guard_flags(line):
    assert keyed_reads(line, "x.py")


@pytest.mark.parametrize(
    "line",
    [
        'conn.execute("SELECT COUNT(*) FROM t WHERE k = ?", (k,)).fetchone()[0]',
        'conn.execute(\n    "SELECT COUNT(DISTINCT a) FROM t "\n    "WHERE b = ?", (b,)\n'
        ").fetchone()[0]",
        'conn.execute("""\n  SELECT MAX(filed_at) FROM f""").fetchone()[0]',
        "conn.execute(f'SELECT COUNT(*) FROM \"{n}\"').fetchone()[0]",
        'conn.execute("SELECT SUM(time_limit) FROM t").fetchone()[0]',
        'conn.execute("PRAGMA journal_mode").fetchone()[0]',
        'conn.execute("PRAGMA database_list").fetchone()["file"]',
        'row = conn.execute("SELECT k FROM t").fetchone()\nif row is None:\n    pass',
    ],
)
def test_guard_passes(line):
    assert keyed_reads(line, "x.py") == []


def test_guard_names_the_function():
    src = 'def f(conn):\n    return conn.execute("SELECT k FROM t").fetchone()[0]\n'
    assert keyed_reads(src, "x.py") == [(2, "f")]
