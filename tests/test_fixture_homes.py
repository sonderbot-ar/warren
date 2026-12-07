"""A fixture two test files share lives in a conftest above both (backlogs #757 and #759).

Pytest makes a conftest's fixtures visible to every test below it, so a fixture two files need
belongs in the conftest above both. Importing one from another file, a conftest
(`from tests.analysis.conftest import company`) or a test module
(`from tests.news.test_store import conn`), ties one file to another, can shadow a fixture of the
same name, and lets two copies drift apart. This test reads every Python file under tests/ with
`ast`, lists the functions each declares as fixtures, and fails if any file imports one of them by
name from the file that declares it. Constants and helpers (`CHOICES`, `make_db`, `MSFT`) stay
importable."""

import ast
from pathlib import Path

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent


def _fixture_names(tree: ast.Module) -> set[str]:
    """Bare names that mean pytest's `fixture` in this module: `fixture` itself and any
    `from pytest import fixture as <name>` (#759)."""
    names = {"fixture"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "pytest" and not node.level:
            names |= {a.asname for a in node.names if a.name == "fixture" and a.asname}
    return names


def _is_fixture(decorator: ast.expr, bare: set[str]) -> bool:
    """`@pytest.fixture` and `@pytest.fixture(...)` under any alias of the pytest module (only
    the attribute's name is read), and a bare name in `bare`, called or not."""
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    if isinstance(target, ast.Attribute):
        return target.attr == "fixture"
    return isinstance(target, ast.Name) and target.id in bare


def fixtures_in(source: str) -> set[str]:
    """Names of the module-level functions in `source` declared as pytest fixtures."""
    tree = ast.parse(source)
    bare = _fixture_names(tree)
    return {
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and any(_is_fixture(d, bare) for d in node.decorator_list)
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
    source: str, importer: str, homes: dict[str, set[str]]
) -> list[tuple[int, str, str]]:
    """(line, module, fixture) for each fixture `source` imports from the module that declares
    it. `from tests.x import conftest` then `conftest.fixture` is not a pytest pattern, so only
    `from <module> import <name>` is read."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.ImportFrom):
            continue
        module = _imported_module(node, importer)
        for alias in node.names:
            if alias.name in homes.get(module, set()):
                found.append((node.lineno, module, alias.name))
    return found


def fixture_homes() -> dict[str, set[str]]:
    """Fixtures declared in each Python file under tests/, by module name."""
    return {
        module_name(path): fixtures_in(path.read_text(encoding="utf-8"))
        for path in TESTS.rglob("*.py")
    }


def test_no_file_imports_a_fixture_from_another_file():
    homes = fixture_homes()
    problems = [
        f"{path.relative_to(ROOT)}:{line} imports the fixture {name!r} from {module}; "
        "a fixture two test files share belongs in the conftest above both"
        for path in sorted(TESTS.rglob("*.py"))
        for line, module, name in fixture_imports(
            path.read_text(encoding="utf-8"), module_name(path), homes
        )
    ]
    assert not problems, "\n".join(problems)


def test_test_corp_fixtures_are_defined_once_at_the_root():
    homes = fixture_homes()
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


def test_an_aliased_decorator_counts_as_a_fixture():
    source = (
        "import pytest as pt\n"
        "from pytest import fixture as fx\n"
        "@fx\n"
        "def bare():\n    return 1\n"
        "@fx(scope='module')\n"
        "def called():\n    return 2\n"
        "@pt.fixture\n"
        "def attribute():\n    return 3\n"
        "def helper():\n    return 4\n"
    )
    assert fixtures_in(source) == {"bare", "called", "attribute"}


def test_an_alias_from_another_module_is_not_a_fixture():
    """`from mylib import fixture as fx` is not pytest's."""
    source = "from mylib import fixture as fx\n@fx\ndef thing():\n    return 1\n"
    assert fixtures_in(source) == set()


TEST_STORE = """
import pytest

MSFT = "0000789019"

@pytest.fixture
def conn(db_path):
    yield db_path
"""

LOSS_YEAR_TAX = """
import pytest

YEARS = (2017, 2018, 2019)

def build(conn):
    return conn

@pytest.fixture
def base(company):
    return {}
"""


def test_the_imports_backlog_759_removed_would_fail():
    """Two of the seven imports as main had them before #759: from a test module, not a conftest."""
    homes = {
        "tests.news.test_store": fixtures_in(TEST_STORE),
        "tests.analysis.test_loss_year_tax": fixtures_in(LOSS_YEAR_TAX),
    }
    news = "from tests.news.test_store import MSFT, conn  # noqa: F401 - the conn fixture\n"
    tax = "from tests.analysis.test_loss_year_tax import YEARS, base, build\n"
    assert fixture_imports(news, "tests.llm.test_extract", homes) == [
        (1, "tests.news.test_store", "conn")
    ]
    assert fixture_imports(tax, "tests.analysis.test_outside_year_tax", homes) == [
        (1, "tests.analysis.test_loss_year_tax", "base")
    ]
