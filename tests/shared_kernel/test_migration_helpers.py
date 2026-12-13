"""The versions still to apply come from the migrations folder, and no test writes today's head
out by hand (backlog #835)."""

import ast
from pathlib import Path

import pytest

from shared_kernel.database import list_migrations
from tests.shared_kernel.migration_helpers import latest_version, versions_after

TESTS_DIR = Path(__file__).resolve().parents[1]


def test_versions_after_zero_is_every_migration_in_order():
    every = [v for v, _ in list_migrations()]
    assert versions_after(0) == every
    assert every[0] == 1
    assert every == sorted(set(every))


def test_nothing_follows_the_head():
    assert versions_after(latest_version()) == []
    assert latest_version() == max(v for v, _ in list_migrations())


def test_versions_after_starts_above_the_given_version():
    after = versions_after(17)
    assert after and min(after) == 18 and after[-1] == latest_version()


def _name(call):
    func = call.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)


def _int_literal(node):
    return isinstance(node, ast.Constant) and type(node.value) is int


def _int_value(node):
    """The integer that int literals joined by `+`, `-` or a leading `-` stand for, else None."""
    if _int_literal(node):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        inner = _int_value(node.operand)
        return None if inner is None else -inner
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
        left, right = _int_value(node.left), _int_value(node.right)
        if left is None or right is None:
            return None
        return left + right if isinstance(node.op, ast.Add) else left - right
    return None


def _is_real_folder(node):
    """`MIGRATIONS_DIR`, bare or as an attribute (`database.MIGRATIONS_DIR`)."""
    if isinstance(node, ast.Name):
        return node.id == "MIGRATIONS_DIR"
    return isinstance(node, ast.Attribute) and node.attr == "MIGRATIONS_DIR"


def _upgrades_real_folder(node):
    """`apply_migrations` on the real folder: one argument, or `MIGRATIONS_DIR` passed as the
    second argument or as `migrations_dir=`."""
    if not (isinstance(node, ast.Call) and _name(node) == "apply_migrations"):
        return False
    n_args = len(node.args) + len(node.keywords)
    if n_args == 1:
        return True
    folders = node.args[1:] + [k.value for k in node.keywords if k.arg == "migrations_dir"]
    return n_args == 2 and len(folders) == 1 and _is_real_folder(folders[0])


def _reaches(node, head):
    """A literal sequence holding `head`: a list or tuple literal with the integer (or unpacking a
    sequence that reaches it), or `range()` of integer literals (bare, or inside `list()` or
    `tuple()`) that includes it."""
    if isinstance(node, (ast.List, ast.Tuple)):
        return any(
            _reaches(e.value, head) if isinstance(e, ast.Starred) else _int_value(e) == head
            for e in node.elts
        )
    if not isinstance(node, ast.Call) or node.keywords:
        return False
    name = _name(node)
    if name in ("list", "tuple") and len(node.args) == 1:
        return _reaches(node.args[0], head)
    if name == "range" and 1 <= len(node.args) <= 3:
        bounds = [_int_value(a) for a in node.args]
        if None in bounds or (len(bounds) == 3 and bounds[2] == 0):
            return False
        return head in range(*bounds)
    return False


_SCOPES = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef)


def _own_nodes(scope):
    """The nodes of `scope`, without those of functions defined inside it."""
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, _SCOPES):
            stack.extend(ast.iter_child_nodes(node))


def _upgrade_names(scope):
    """Names bound exactly once in `scope`, by `name = apply_migrations(...)` on the real folder.
    A name bound twice is not followed, so a later reassignment can't be misread."""
    stores, upgrades = {}, set()
    for node in _own_nodes(scope):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            stores[node.id] = stores.get(node.id, 0) + 1
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and _upgrades_real_folder(node.value)
        ):
            upgrades.add(node.targets[0].id)
    return {name for name in upgrades if stores[name] == 1}


def _equal_runs(compare):
    """The operands of each run of consecutive `==` in a comparison chain: all equal if it holds."""
    operands = [compare.left, *compare.comparators]
    runs, run = [], [operands[0]]
    for op, right in zip(compare.ops, operands[1:], strict=True):
        if isinstance(op, ast.Eq):
            run.append(right)
        else:
            runs.append(run)
            run = [right]
    runs.append(run)
    return [r for r in runs if len(r) > 1]


def hard_coded_heads(source, head):
    """Line numbers where `source` asserts today's head (`head`) as a literal: an upgrade to the
    real folder (`apply_migrations` with one argument, or with `MIGRATIONS_DIR`) equal to a list
    or tuple literal holding `head` or a `range()` of literals reaching it, or
    `current_schema_version(...)` equal to the integer `head`. Every operand of a chain of `==`
    is read, in either order, and so is a name bound once in the same function to such an
    upgrade (backlog #835, #837)."""
    found = []
    for scope in ast.walk(ast.parse(source)):
        if not isinstance(scope, _SCOPES):
            continue
        tracked = _upgrade_names(scope)
        for node in _own_nodes(scope):
            if not isinstance(node, ast.Compare):
                continue
            for run in _equal_runs(node):
                upgrade = any(
                    _upgrades_real_folder(e) or (isinstance(e, ast.Name) and e.id in tracked)
                    for e in run
                )
                version = any(
                    isinstance(e, ast.Call) and _name(e) == "current_schema_version" for e in run
                )
                if (upgrade and any(_reaches(e, head) for e in run)) or (
                    version and any(_int_value(e) == head for e in run)
                ):
                    found.append(node.lineno)
                    break
    return sorted(found)


@pytest.mark.parametrize(
    "source",
    [
        "assert apply_migrations(conn) == [26, 27]",
        "assert apply_migrations(conn) == [\n    27,\n]",
        "assert [27] == apply_migrations(conn)",
        "assert database.apply_migrations(conn) == [25, 26, 27]",
        "assert current_schema_version(conn) == 27",
        "assert 27 == current_schema_version(conn)",
        # backlog #837: the real folder named, chains, range() and tuples, a stored result
        "assert apply_migrations(conn, MIGRATIONS_DIR) == [26, 27]",
        "assert apply_migrations(conn, database.MIGRATIONS_DIR) == [27]",
        "assert apply_migrations(conn, migrations_dir=MIGRATIONS_DIR) == [27]",
        "assert apply_migrations(conn) == expected == [26, 27]",
        "assert [26, 27] == expected == apply_migrations(conn)",
        "assert head == current_schema_version(conn) == 27",
        "assert apply_migrations(conn) == list(range(18, 28))",
        "assert apply_migrations(conn) == list(range(18, 27 + 1))",
        "assert apply_migrations(conn) == range(27, 28)",
        "assert tuple(range(18, 28)) == apply_migrations(conn)",
        "assert apply_migrations(conn) == (26, 27)",
        "assert apply_migrations(conn) == [*range(18, 28)]",
        "def t(conn):\n    applied = apply_migrations(conn)\n    assert applied == [26, 27]",
        "async def t(conn):\n    applied = apply_migrations(conn)\n    assert applied == [27]",
    ],
)
def test_the_guard_finds_a_literal_head(source):
    """Each banned shape is found once, on the line where its `assert` starts."""
    lines = source.splitlines()
    line = next(i for i, text in enumerate(lines, 1) if text.lstrip().startswith("assert"))
    assert hard_coded_heads(source, 27) == [line]


@pytest.mark.parametrize(
    "source",
    [
        "assert apply_migrations(conn) == [18]",
        "assert apply_migrations(conn, folder) == [2, 27]",
        "assert apply_migrations(conn) == []",
        "assert apply_migrations(conn) == versions_after(17)",
        "assert max(apply_migrations(conn, old)) == 27",
        "assert current_schema_version(conn) == 25",
        "assert current_schema_version(conn) == latest_version()",
        "x = '''assert apply_migrations(conn) == [27]'''",
        # backlog #837: shapes that stay allowed
        "assert apply_migrations(conn, folder) == list(range(18, 28))",
        "assert apply_migrations(conn, migrations_dir=folder) == [27]",
        "assert apply_migrations(conn) == list(range(18, 27))",
        "assert apply_migrations(conn) == list(range(18, head + 1))",
        "assert apply_migrations(conn) != [26, 27]",
        "assert apply_migrations(conn) == expected != [26, 27]",
        "assert 0 < current_schema_version(conn) == 25 < 27",
        "def t(conn):\n    applied = apply_migrations(conn)\n    applied = []\n"
        "    assert applied == [27]",
        "def t(conn, f):\n    applied = apply_migrations(conn, f)\n    assert applied == [27]",
        "def a(conn):\n    applied = apply_migrations(conn)\n\n\n"
        "def b(applied):\n    assert applied == [27]",
    ],
)
def test_the_guard_allows_other_shapes(source):
    assert hard_coded_heads(source, 27) == []


def test_no_test_writes_todays_head_by_hand():
    """Each new migration would otherwise edit every upgrade test; use `versions_after(v)` and
    `latest_version()` from `tests/shared_kernel/migration_helpers.py`."""
    head = latest_version()
    found = [
        f"{path.relative_to(TESTS_DIR.parent)}:{line}"
        for path in sorted(TESTS_DIR.rglob("*.py"))
        for line in hard_coded_heads(path.read_text(encoding="utf-8"), head)
    ]
    assert found == []
