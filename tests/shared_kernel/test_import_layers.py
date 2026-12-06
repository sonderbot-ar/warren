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
    tree = ast.parse(source)
    # `from importlib import import_module as load` binds a new name for the same call
    dynamic = DYNAMIC | {
        a.asname
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "importlib"
        for a in node.names
        if a.name == "import_module" and a.asname
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [([a.name], node.lineno) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            mod = _resolve(node, module, is_package, f"{where}:{node.lineno}")
            out.append(([mod] + [f"{mod}.{a.name}" for a in node.names], node.lineno))
        elif isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name not in dynamic:
                continue
            arg = node.args[0] if node.args else None
            literal = isinstance(arg, ast.Constant) and isinstance(arg.value, str)
            if not literal or arg.value.startswith("."):
                raise UnreadableImport(f"{where}:{node.lineno}: {name} with a non-literal name")
            out.append(([arg.value], node.lineno))
    return out


def package_of(name: str) -> str | None:
    """The package a name belongs to, or None for stdlib and third party. `domains` alone (or
    `domains/__init__.py`) has no package: R1 and R3 skip it, and the level test refuses it."""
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
    # a walk that read nothing could not pass: 235 crossings (one per imported package per
    # statement) on dec.06.2026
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
        (
            "from importlib import import_module as load\nload('domains.news')",
            "domains.market.x",
            "R2",
        ),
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
        "from importlib import import_module as load\nload(name)",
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


# --- Step 2: a declared order, and today's wrong-way edges pinned ----------------------------

# lowest first; a package may import only packages on a lower level (backlog #730)
LAYERS = [
    {"shared_kernel"},
    {"domains.fundamentals"},  # the universe is company data every source reads
    {"domains.cases"},  # the case library and the grid: companies and dates (backlog #751)
    {"domains.market", "domains.news"},  # sources, side by side (R2)
    {"domains.analysis"},
    {"domains.llm"},
    {"domains.evaluation"},
    {"domains.orchestration"},
    {"webapp", "main"},
]
LEVEL = {package: i for i, level in enumerate(LAYERS) for package in level}

# the shared calculator every package may use: it imports no Warren module, so importing it ties
# no package to the analysis layer (CLAUDE.md: it computes every number)
LEAF = "domains.analysis.financial_math"

# every import that points to the same or a higher level today, each with how it goes away; the
# list only shrinks: a new one fails, and so does one that no longer exists
BACK_EDGES: dict[tuple[str, str], str] = {}  # empty since backlog #751


def _is_leaf(names: list[str]) -> bool:
    """`import domains.analysis.financial_math`, `from domains.analysis import financial_math`
    and `from domains.analysis.financial_math import x` name the leaf; `from domains.analysis
    import financial_math, runs` names `runs` too, so it is an edge."""
    first, rest = names[0], names[1:]
    if first == LEAF or first.startswith(LEAF + "."):
        return True
    return bool(rest) and all(n == LEAF for n in rest)


def edges(crossings) -> dict[tuple[str, str], list[str]]:
    out: dict[tuple[str, str], list[str]] = defaultdict(list)
    for here, target, names, where in crossings:
        if target == "domains.analysis" and _is_leaf(names):
            continue
        out[(here, target)].append(where)
    return dict(out)


def wrong_way(graph: dict[tuple[str, str], list[str]]) -> dict[tuple[str, str], list[str]]:
    """Every edge to the same or a higher level; an unknown package counts as wrong-way, so a new
    package must be given its level first."""
    return {
        (a, b): where
        for (a, b), where in graph.items()
        if a not in LEVEL or b not in LEVEL or LEVEL[b] >= LEVEL[a]
    }


def drift(graph, listed=None) -> dict[str, list]:
    listed = BACK_EDGES if listed is None else listed
    found = wrong_way(graph)
    new = {f"{a} -> {b}": where for (a, b), where in found.items() if (a, b) not in listed}
    gone = sorted(f"{a} -> {b}" for (a, b) in listed if (a, b) not in found)
    return {k: v for k, v in (("new", new), ("gone", gone)) if v}


def test_every_package_has_a_level(crossings):
    seen = {here for here, *_ in crossings} | {target for _, target, *_ in crossings}
    assert seen - set(LEVEL) == set()
    for (a, b), why in BACK_EDGES.items():
        assert a in LEVEL and b in LEVEL and LEVEL[b] >= LEVEL[a] and why


def test_the_wrong_way_edges_are_exactly_the_listed_ones(crossings):
    assert drift(edges(crossings)) == {}


def test_the_leaf_imports_no_warren_module():
    path = ROOT / (LEAF.replace(".", "/") + ".py")
    names = imports_of(path.read_text(encoding="utf-8"), LEAF)
    assert [n for n, _ in names if any(package_of(x) for x in n)] == []
    assert names  # it does import the standard library: the walk read the file


def test_fundamentals_no_longer_imports_analysis(crossings):
    # closed in Step 3: LENGTH_NOTE_DAYS lives in domains/fundamentals/period_lengths.py
    graph = edges(crossings)
    assert ("domains.fundamentals", "domains.analysis") not in graph
    # but revenue_parts still uses the calculator, which is not an edge
    assert any(
        here == "domains.fundamentals" and target == "domains.analysis" and _is_leaf(names)
        for here, target, names, _ in crossings
    )


def test_market_no_longer_imports_analysis(crossings):
    # closed by backlog #749: store.py reads Coded and require_code from shared_kernel
    assert ("domains.market", "domains.analysis") not in edges(crossings)
    # but erp.py and yields.py still use the calculator, which is not an edge
    assert any(
        here == "domains.market" and target == "domains.analysis" and _is_leaf(names)
        for here, target, names, _ in crossings
    )


def test_a_new_wrong_way_edge_fails(crossings):
    for extra in [("domains.news", "domains.market"), ("domains.fundamentals", "domains.llm")]:
        graph = {**edges(crossings), extra: ["x.py:1"]}
        assert drift(graph) == {"new": {f"{extra[0]} -> {extra[1]}": ["x.py:1"]}}


def test_a_listed_edge_that_is_gone_fails(crossings):
    # BACK_EDGES is empty since #751, so the test lists a wrong-way edge of its own, present at
    # first and then removed
    listed = {("domains.news", "domains.llm"): "a made-up entry"}
    graph = {**edges(crossings), ("domains.news", "domains.llm"): ["x.py:1"]}
    assert drift(graph, listed) == {}
    del graph[("domains.news", "domains.llm")]
    assert drift(graph, listed) == {"gone": ["domains.news -> domains.llm"]}


def test_news_no_longer_imports_analysis(crossings):
    # closed by backlog #750: cluster.py reads the code version from shared_kernel
    assert ("domains.news", "domains.analysis") not in edges(crossings)
    assert ("domains.news", "shared_kernel") in edges(crossings)


def test_a_package_with_no_level_fails(crossings):
    graph = {**edges(crossings), ("domains.ifrs", "shared_kernel"): ["x.py:1"]}
    assert "domains.ifrs -> shared_kernel" in drift(graph)["new"]


@pytest.mark.parametrize(
    "source",
    [
        "import domains.analysis.financial_math",
        "from domains.analysis import financial_math as fm",
        "from domains.analysis.financial_math import ratio",
        "def f():\n    from domains.analysis.financial_math import ratio\n",
    ],
)
def test_an_import_of_the_leaf_is_no_edge(source):
    found = [(h, t, n, "x") for h, t, n, _ in _crossings(source, "domains.market.erp", False, "x")]
    assert found and edges(found) == {}


def test_an_import_of_analysis_beside_the_leaf_is_an_edge():
    source = "from domains.analysis import financial_math, runs"
    found = [(h, t, n, "x") for h, t, n, _ in _crossings(source, "domains.market.erp", False, "x")]
    assert edges(found) == {("domains.market", "domains.analysis"): ["x"]}


def test_news_reads_the_case_list_from_below(crossings):
    # closed by backlog #751 Step 1: the case library and the grid live in domains/cases
    graph = edges(crossings)
    assert ("domains.news", "domains.evaluation") not in graph
    assert ("domains.news", "domains.cases") in graph


def test_the_case_package_reads_only_the_kernel_and_fundamentals(crossings):
    targets = {target for here, target, *_ in crossings if here == "domains.cases"}
    assert targets == {"shared_kernel", "domains.fundamentals"}


def test_llm_no_longer_imports_evaluation(crossings):
    # closed by backlog #751 Step 2: propose.py reads actuals from domains/analysis/actuals.py
    graph = edges(crossings)
    assert ("domains.llm", "domains.evaluation") not in graph
    assert ("domains.llm", "domains.cases") in graph


def test_evaluation_no_longer_imports_the_pipeline(crossings):
    # closed by backlog #751 Step 3: run-grid is on orchestration's command line
    graph = edges(crossings)
    assert ("domains.evaluation", "domains.orchestration") not in graph
    assert ("domains.orchestration", "domains.evaluation") in graph


def test_every_package_imports_only_lower_levels(crossings):
    assert BACK_EDGES == {}
    assert wrong_way(edges(crossings)) == {}
