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


def hard_coded_heads(source, head):
    """Line numbers where `source` asserts today's head (`head`) as a literal: an upgrade to the
    real folder (`apply_migrations` with one argument) equal to a list literal holding `head`, or
    `current_schema_version(...)` equal to the integer `head`. Either side of `==` is read."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Compare) and len(node.ops) == 1):
            continue
        if not isinstance(node.ops[0], ast.Eq):
            continue
        for call, other in ((node.left, node.comparators[0]), (node.comparators[0], node.left)):
            if not isinstance(call, ast.Call):
                continue
            name = _name(call)
            if name == "apply_migrations" and len(call.args) + len(call.keywords) == 1:
                if isinstance(other, ast.List) and any(
                    _int_literal(e) and e.value == head for e in other.elts
                ):
                    found.append(node.lineno)
            elif name == "current_schema_version":
                if _int_literal(other) and other.value == head:
                    found.append(node.lineno)
    return found


@pytest.mark.parametrize(
    "source",
    [
        "assert apply_migrations(conn) == [26, 27]",
        "assert apply_migrations(conn) == [\n    27,\n]",
        "assert [27] == apply_migrations(conn)",
        "assert database.apply_migrations(conn) == [25, 26, 27]",
        "assert current_schema_version(conn) == 27",
        "assert 27 == current_schema_version(conn)",
    ],
)
def test_the_guard_finds_a_literal_head(source):
    assert hard_coded_heads(source, 27) == [1]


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
