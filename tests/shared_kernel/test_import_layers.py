"""Which Warren package may import which (backlog #730, Decision 11 guardrails 1 and 4).

One `ast` walk over every first-party file collects every import, at module level and inside
functions, and maps it to a package: `domains.<name>`, `shared_kernel`, `webapp` or `main`
(`main.py`). Anything else (the standard library, third-party packages) is ignored.
"""

import ast
from collections import defaultdict
from pathlib import Path

import pytest

from tests.shared_kernel.test_calendar import ROOT, _source_files

FIRST_PARTY = {"domains", "shared_kernel", "webapp", "main"}
DYNAMIC = {"import_module", "__import__"}


class UnreadableImport(Exception):
    """An import the walk cannot follow: a relative name it cannot resolve, or a dynamic
    import whose module is not a literal absolute name."""


def _module_name(path: Path) -> str:
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _resolve(node: ast.ImportFrom, module: str, is_package: bool, where: str) -> str:
    if not node.level:
        return node.module or ""
    base = module.split(".") if is_package else module.split(".")[:-1]
    if node.level - 1 > len(base) - 1 or not base or base == [""]:
        raise UnreadableImport(f"{where}: relative import above the top package")
    base = base[: len(base) - (node.level - 1)]
    return ".".join(base + ([node.module] if node.module else []))


def imports_of(source: str, module: str, is_package: bool = False, where: str = "x.py"):
    """Every import in one file as (imported names, line). A `from a import b` gives both `a`
    and `a.b`, since `b` may be a module (`from domains import news`)."""
    out: list[tuple[list[str], int]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            out += [([a.name], node.lineno) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            mod = _resolve(node, module, is_package, f"{where}:{node.lineno}")
            out.append(([mod] + [f"{mod}.{a.name}" for a in node.names], node.lineno))
        elif isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name not in DYNAMIC:
                continue
            arg = node.args[0] if node.args else None
            literal = isinstance(arg, ast.Constant) and isinstance(arg.value, str)
            if not literal or arg.value.startswith("."):
                raise UnreadableImport(f"{where}:{node.lineno}: {name} with a non-literal name")
            out.append(([arg.value], node.lineno))
    return out


def package_of(name: str) -> str | None:
    parts = name.split(".")
    if parts[0] not in FIRST_PARTY:
        return None
    if parts[0] == "domains":
        return f"domains.{parts[1]}" if len(parts) > 1 else None
    return parts[0]


def _crossings(source: str, path_module: str, is_package: bool, where: str):
    """(from package, to package, names, line) for every import that leaves its package."""
    here = package_of(path_module)
    for names, line in imports_of(source, path_module, is_package, where):
        targets = {package_of(n) for n in names} - {None, here}
        # `from domains import news` names `domains` (no package) and `domains.news`
        for target in sorted(targets):
            yield here, target, names, line


def all_crossings() -> list[tuple[str, str, list[str], str]]:
    out = []
    for path in _source_files():
        rel = path.relative_to(ROOT).as_posix()
        source = path.read_text(encoding="utf-8")
        module = _module_name(path)
        for here, target, names, line in _crossings(
            source, module, path.name == "__init__.py", rel
        ):
            out.append((here, target, names, f"{rel}:{line}"))
    return out


# --- Step 1: the three rules ---------------------------------------------------------------


def rule_breaks(crossings) -> dict[str, list[str]]:
    """R1: the kernel imports no other package. R2: market and news never import each other
    (guardrail 1, a source's adapter is its own). R3: nothing in the engine imports the app
    (guardrail 4, the app calls the engine as a library)."""
    broken: dict[str, list[str]] = defaultdict(list)
    for here, target, _, where in crossings:
        if here == "shared_kernel":
            broken["R1"].append(f"{where} imports {target}")
        if {here, target} == {"domains.market", "domains.news"}:
            broken["R2"].append(f"{where} imports {target}")
        if target == "webapp" and here != "webapp":
            broken["R3"].append(f"{where} imports webapp")
    return dict(broken)


@pytest.fixture(scope="module")
def crossings():
    return all_crossings()


def test_the_three_rules_hold(crossings):
    assert rule_breaks(crossings) == {}


def test_the_walk_reads_the_real_imports(crossings):
    # a walk that read nothing could not pass: 231 crossings on dec.06.2026
    assert len(crossings) >= 200
    store = [c for c in crossings if c[3].startswith("domains/market/store.py:")]
    assert any(target == "shared_kernel" for _, target, _, _ in store)


def _breaks(source: str, module: str, is_package: bool = False) -> dict[str, list[str]]:
    return rule_breaks(
        [(h, t, n, f"x.py:{line}") for h, t, n, line in _crossings(source, module, is_package, "x")]
    )


@pytest.mark.parametrize(
    "source, module, rule",
    [
        ("import domains.news.gdelt", "shared_kernel.calendar", "R1"),
        ("from webapp import app", "shared_kernel.calendar", "R1 R3"),
        ("from domains import news", "domains.market.store", "R2"),
        ("from domains.market.store import x", "domains.news.gdelt", "R2"),
        ("def f():\n    from domains.news import gdelt\n", "domains.market.store", "R2"),
        ("from ..news import gdelt", "domains.market.store", "R2"),
        (
            "import importlib\nimportlib.import_module('domains.news.gdelt')",
            "domains.market.x",
            "R2",
        ),
        ("__import__('domains.market')", "domains.news.cluster", "R2"),
        ("from webapp.app import create_app", "domains.analysis.runs", "R3"),
        ("import webapp", "main", "R3"),
        ("from . import x", "shared_kernel", "none"),  # inside the kernel's own package
    ],
)
def test_each_rule_catches_its_import(source, module, rule):
    is_package = module == "shared_kernel"
    found = _breaks(source, module, is_package)
    if rule == "none":
        assert found == {}
    else:
        assert sorted(found) == rule.split()


@pytest.mark.parametrize(
    "source",
    [
        "import importlib\nimportlib.import_module(name)",
        "import importlib\nimportlib.import_module('.gdelt', 'domains.news')",
        "__import__(f'domains.{x}')",
    ],
)
def test_an_import_the_walk_cannot_follow_fails(source):
    with pytest.raises(UnreadableImport):
        _breaks(source, "domains.market.store")


def test_a_relative_import_in_main_fails():
    with pytest.raises(UnreadableImport):
        _breaks("from . import x", "main")


def test_stdlib_and_third_party_are_ignored():
    assert (
        list(
            _crossings(
                "import calendar\nimport pandas\nfrom datetime import date",
                "domains.market.store",
                False,
                "x",
            )
        )
        == []
    )
