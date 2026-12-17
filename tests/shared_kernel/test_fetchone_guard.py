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


def _sql_parts(node: ast.expr) -> tuple[str, list[str], bool] | None:
    """(the text the prefix rule reads, every constant part, whether it has a placeholder that is
    not a whole quoted token) of a literal query, else None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value, [node.value], False
    if isinstance(node, ast.JoinedStr):
        parts = [v.value for v in node.values if isinstance(v, ast.Constant)]
        first = node.values[0] if node.values else None
        lead = first.value if isinstance(first, ast.Constant) else ""
        return (
            lead,
            parts,
            not all(
                _quoted(node.values, i)
                for i, v in enumerate(node.values)
                if not isinstance(v, ast.Constant)
            ),
        )
    return None


def _quoted(values: list[ast.expr], i: int) -> bool:
    """Whether placeholder i sits alone inside an open SQL quote (backlog #909): the text before it
    ends with a quote that is open (an odd count of that quote so far; SQL's escaped `''` counts
    two, so it keeps the count even) and the text after it starts with the same quote."""
    before, after = values[i - 1] if i else None, values[i + 1] if i + 1 < len(values) else None
    if not (isinstance(before, ast.Constant) and isinstance(after, ast.Constant)):
        return False  # at an edge, or next to another placeholder
    quote = before.value[-1:]
    if quote not in ("'", '"') or not after.value.startswith(quote):
        return False
    text = "".join(v.value for v in values[:i] if isinstance(v, ast.Constant))
    return text.count(quote) % 2 == 1


def always_one_row(sql: tuple[str, list[str], bool]) -> bool:
    lead, parts, placeholder = sql
    lead = lead.lstrip()
    if _AGGREGATE.match(lead):
        return not placeholder and not any(_FORBIDDEN.search(p) for p in parts)
    pragma = _PRAGMA.fullmatch(lead.strip())
    # a PRAGMA must be the whole literal: an f-string's placeholder could add anything
    return not placeholder and pragma is not None and pragma.group(1).lower() in _PRAGMAS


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


def _fetch(node: ast.AST) -> str | None:
    """The fetch method a node calls (`fetchone`, `fetchall`, `fetchmany`), else None."""
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in ("fetchone", "fetchall", "fetchmany")
    ):
        return node.func.attr
    return None


def _index(node: ast.AST) -> tuple[ast.Call, ast.expr] | None:
    """(the fetch call, the index) of `<fetch>[i]` or `<fetch>.__getitem__(i)`, else None."""
    if isinstance(node, ast.Subscript) and _fetch(node.value):
        return node.value, node.slice
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "__getitem__"
        and _fetch(node.func.value)
        and len(node.args) == 1
    ):
        return node.func.value, node.args[0]
    return None


def _first_or_last(index: ast.expr) -> bool:
    """`0` or `-1`: the only places in a one-row list."""
    if isinstance(index, ast.UnaryOp) and isinstance(index.op, ast.USub):
        return isinstance(index.operand, ast.Constant) and index.operand.value == 1
    return isinstance(index, ast.Constant) and index.value == 0 and type(index.value) is int


def _safe(fetch: ast.Call, index: ast.expr) -> bool:
    kind = _fetch(fetch)
    if kind == "fetchone":
        # a slice of None raises too; any key is fine on a row that is always there
        return _allowed(fetch)
    if isinstance(index, ast.Slice):
        return True  # a slice of a list never raises
    if kind == "fetchmany":
        return False  # fetchmany(0) is [] even on a COUNT
    return _first_or_last(index) and _allowed(fetch)


def keyed_reads(source: str, filename: str) -> list[tuple[int, str]]:
    """(line, enclosing function) of every index into a fetch that may find no row."""
    tree = ast.parse(source, filename)
    found = []

    def walk(node: ast.AST, func: str) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            func = node.name
        read = _index(node)
        if read is not None and not _safe(*read):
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
    assert not seen, (
        "a fetchone() subscript that may find no row; use shared_kernel.database.one_row "
        "or check for None: "
        + ", ".join(f"{rel}:{ln} ({func})" for (rel, func) in seen for ln in where[(rel, func)])
    )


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
        'conn.execute(f"PRAGMA journal_mode{x}").fetchone()[0]',
        'conn.execute("SELECT run_id FROM runs").fetchone()["run_id"]',
        # backlog #909
        'conn.execute(f"SELECT COUNT(*) FROM t {g}").fetchone()[0]',
        'conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]',
        "conn.execute(f'SELECT COUNT(*) FROM \"{a}{b}\"').fetchone()[0]",
        "conn.execute(f\"SELECT COUNT(*) FROM t WHERE a = 'x'{g}'y'\").fetchone()[0]",
        "conn.execute(f'SELECT COUNT(*) FROM \"{n=}\"').fetchone()[0]",
        'conn.execute(f"SELECT COUNT({c}) FROM t").fetchone()[0]',
        'conn.execute(f"{q}").fetchone()[0]',
        'conn.execute("SELECT k FROM t").fetchone().__getitem__(0)',
        'conn.execute("SELECT k FROM t").fetchone()[:1]',
        'conn.execute("SELECT k FROM t").fetchall()[0]',
        'conn.execute("SELECT k FROM t").fetchall().__getitem__(0)',
        'conn.execute("SELECT COUNT(*) FROM t GROUP BY k").fetchall()[0]',
        'conn.execute("SELECT COUNT(*) FROM t").fetchall()[1]',
        'conn.execute("SELECT COUNT(*) FROM t").fetchall()[i]',
        'conn.execute("SELECT COUNT(*) FROM t").fetchmany(5)[0]',
        "cur.fetchall()[0]",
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
        # backlog #909
        "conn.execute(f'SELECT COUNT(*) FROM \"{n}\"').fetchone()[0]",
        "conn.execute(f\"SELECT COUNT(*) FROM t WHERE d = '{d}'\").fetchone()[0]",
        "conn.execute(f\"SELECT COUNT(*) FROM t WHERE a = 'it''s' AND d = '{d}'\").fetchone()[0]",
        'conn.execute("SELECT COUNT(*) FROM t").fetchall()[0]',
        'conn.execute("SELECT MAX(x) FROM t").fetchall()[-1]',
        'conn.execute("SELECT k FROM t").fetchall()[1:]',
        'conn.execute("SELECT k FROM t").fetchmany(5)[:2]',
        'conn.execute("PRAGMA journal_mode").fetchone().__getitem__(0)',
        'conn.execute("PRAGMA journal_mode").fetchall()[0]',
    ],
)
def test_guard_passes(line):
    assert keyed_reads(line, "x.py") == []


def test_guard_names_the_function():
    src = 'def f(conn):\n    return conn.execute("SELECT k FROM t").fetchone()[0]\n'
    assert keyed_reads(src, "x.py") == [(2, "f")]
