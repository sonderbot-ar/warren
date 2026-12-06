"""A fixture shared across test packages lives in tests/conftest.py (backlog #757).

Pytest makes a conftest's fixtures visible to every test below it, so a fixture two packages need
belongs in the conftest above both. Importing one from another package's conftest
(`from tests.analysis.conftest import company`) ties one test package to another and lets two
copies drift apart. This test reads every conftest under tests/ with `ast`, lists the functions
it declares as fixtures, and fails if any Python file under tests/ imports one of them by name.
Constants and helpers in a conftest (`CHOICES`, `make_db`) stay importable."""

import ast
from pathlib import Path

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent


def _is_fixture(decorator: ast.expr) -> bool:
    """`@pytest.fixture`, `@pytest.fixture(...)`, `@fixture` and `@fixture(...)` (any alias of
    the pytest module, since only the final name is read)."""
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    if isinstance(target, ast.Attribute):
        return target.attr == "fixture"
    return isinstance(target, ast.Name) and target.id == "fixture"


def fixtures_in(source: str) -> set[str]:
    """Names of the module-level functions in `source` declared as pytest fixtures."""
    return {
        node.name
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and any(_is_fixture(d) for d in node.decorator_list)
    }


def module_name(path: Path) -> str:
    return ".".join(path.relative_to(ROOT).with_suffix("").parts)


def _imported_module(node: ast.ImportFrom, importer: str) -> str:
    """The absolute module an `ImportFrom` reads, relative imports resolved from `importer`."""
    if not node.level:
        return node.module or ""
    package = importer.split(".")[: -node.level]
    return ".".join(package + ([node.module] if node.module else []))


def fixture_imports(
    source: str, importer: str, conftest_fixtures: dict[str, set[str]]
) -> list[tuple[int, str, str]]:
    """(line, conftest module, fixture) for each fixture `source` imports from a conftest.
    `from tests.x import conftest` then `conftest.fixture` is not a pytest pattern, so only
    `from <conftest> import <name>` is read."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.ImportFrom):
            continue
        module = _imported_module(node, importer)
        for alias in node.names:
            if alias.name in conftest_fixtures.get(module, set()):
                found.append((node.lineno, module, alias.name))
    return found


def conftest_fixtures() -> dict[str, set[str]]:
    return {
        module_name(path): fixtures_in(path.read_text(encoding="utf-8"))
        for path in TESTS.rglob("conftest.py")
    }


def test_no_file_imports_a_fixture_from_a_conftest():
    homes = conftest_fixtures()
    problems = [
        f"{path.relative_to(ROOT)}:{line} imports the fixture {name!r} from {module}; "
        "a fixture two test packages share belongs in tests/conftest.py"
        for path in sorted(TESTS.rglob("*.py"))
        for line, module, name in fixture_imports(
            path.read_text(encoding="utf-8"), module_name(path), homes
        )
    ]
    assert not problems, "\n".join(problems)


def test_test_corp_fixtures_are_defined_once_at_the_root():
    homes = conftest_fixtures()
    for name in ("company", "make_company"):
        assert [m for m, names in homes.items() if name in names] == ["tests.conftest"], name


# The checker on made-up sources.

CONFTEST = """
import pytest
from pytest import fixture

CHOICES = {}

def make_db(path):
    return path

@pytest.fixture
def company(db_path):
    yield db_path

@pytest.fixture(autouse=True)
def _quiet():
    yield

@fixture
def bare():
    return 1

@fixture(scope="module")
def called():
    return 2
"""


def test_every_decorator_form_counts_as_a_fixture():
    assert fixtures_in(CONFTEST) == {"company", "_quiet", "bare", "called"}


def test_a_fixture_import_is_found_and_a_constant_or_helper_is_not():
    homes = {"tests.analysis.conftest": fixtures_in(CONFTEST)}
    source = (
        "from tests.analysis.conftest import CHOICES, make_db\n"
        "from tests.analysis.conftest import company as c, bare\n"
    )
    found = fixture_imports(source, "tests.cases.test_grid", homes)
    home = "tests.analysis.conftest"
    assert found == [(2, home, "company"), (2, home, "bare")]


def test_a_relative_import_is_resolved():
    homes = {"tests.analysis.conftest": fixtures_in(CONFTEST)}
    from_sibling = fixture_imports(
        "from .conftest import company\n", "tests.analysis.test_x", homes
    )
    from_cousin = fixture_imports(
        "from ..analysis.conftest import called\n", "tests.cases.conftest", homes
    )
    assert from_sibling == [(1, "tests.analysis.conftest", "company")]
    assert from_cousin == [(1, "tests.analysis.conftest", "called")]


def test_the_re_export_backlog_757_removed_would_fail():
    """tests/cases/conftest.py, as #751 left it."""
    homes = {"tests.evaluation.conftest": {"company", "make_company"}}
    source = "from tests.evaluation.conftest import company  # noqa: F401\n"
    assert fixture_imports(source, "tests.cases.conftest", homes) == [
        (1, "tests.evaluation.conftest", "company")
    ]
