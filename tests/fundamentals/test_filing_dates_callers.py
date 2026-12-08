"""Every caller hands the same-day order on (backlog #776, from the PR #774 gatekeeper).

`side_of_recast`, `meaning_state`, `state_for_change`, `dating_changes` and
`period_accessions` take a `filed_at` mapping. A `facts.FilingDates` carries `later`, the
accessions filed after another filing of their own day; a plain dict has none, so a caller that
built its own dict would silently compare a 10-K and its same-day 10-K/A by date alone
(`docs/designs/backlog-765-same-day-tiers.md`, *Alternatives*). Since #765 every caller gets the
mapping from `facts.filing_dates`; this scan keeps it so.

One `ast` walk over every first-party file (not the tests) follows each call's `filed_at`
argument back to where it was made, inside the calling function:

- **made right**: a call to `filing_dates` or `_dates_of` (the facts layer's own builder from
  query rows). Nothing else is: not `FilingDates(...)`, which takes any dict, not `None`, a dict
  literal, a comprehension, `dict(...)` or a subscript;
- **an attribute** `x.filed_at`: right when at least one assignment to an attribute `.filed_at`
  exists in first-party code and every one is made right (today one, `reported._Filings`); a
  bad one is a problem of its own, read or not;
- **a local name**: right when every assignment to it in the function (or, for a name the
  function does not bind, in the enclosing function) is made right;
- **a parameter of the calling function**: that function now carries the mapping too, so its
  own callers are checked the same way, until no new carrier turns up.

A call that leaves `filed_at` out (it defaults to `None`, "no dates at all") is flagged too.
Carriers are matched by name across modules: a same-named function elsewhere is checked as well,
which can only flag more, never less.
"""

import ast
import inspect
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from domains.analysis import math_engine
from domains.fundamentals import facts
from tests.shared_kernel.test_calendar import ROOT, _source_files

GUARDED = {
    "side_of_recast": facts.side_of_recast,
    "meaning_state": facts.meaning_state,
    "state_for_change": facts.state_for_change,
    "dating_changes": facts.dating_changes,
    "period_accessions": math_engine.period_accessions,
}
MAKERS = {"filing_dates", "_dates_of"}  # not `FilingDates(...)`: it takes any dict
PARAM = "filed_at"


@dataclass(frozen=True)
class Carrier:
    """A function that takes the mapping as one of its parameters."""

    module: str  # the file that defines it
    name: str
    param: str
    index: int | None  # positional index as called by name; None: keyword-only
    is_method: bool  # called as `obj.name(...)`, `self`/`cls` not passed


@dataclass
class Scan:
    carriers: dict[str, list[Carrier]] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


def _carrier_of(module: str, fn: ast.FunctionDef | ast.AsyncFunctionDef, param: str) -> Carrier:
    positional = [a.arg for a in (*fn.args.posonlyargs, *fn.args.args)]
    is_method = bool(positional) and positional[0] in {"self", "cls"}
    index = positional.index(param) if param in positional else None
    return Carrier(module, fn.name, param, index, is_method)


def _guarded_carriers() -> dict[str, list[Carrier]]:
    out = {}
    for name, fn in GUARDED.items():
        params = list(inspect.signature(fn).parameters)
        assert PARAM in params, f"{name} no longer takes `{PARAM}`: update this scan"
        module = str(Path(inspect.getfile(fn)).relative_to(ROOT))
        out[name] = [Carrier(module, name, PARAM, params.index(PARAM), False)]
    return out


def _parents(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    return {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}


def _called_name(call: ast.Call) -> tuple[str | None, bool]:
    """The called function's name and whether it is called as an attribute (`x.f(...)`)."""
    if isinstance(call.func, ast.Name):
        return call.func.id, False
    if isinstance(call.func, ast.Attribute):
        return call.func.attr, True
    return None, False


def _argument(call: ast.Call, carrier: Carrier, as_attribute: bool) -> ast.expr | str | None:
    """The expression passed for the carrier's parameter, None when it is left out, or a text
    when the scan cannot tell (a starred argument or `**kwargs`)."""
    for kw in call.keywords:
        if kw.arg == carrier.param:
            return kw.value
    if carrier.index is not None:
        index = carrier.index - (1 if carrier.is_method and as_attribute else 0)
        for i, arg in enumerate(call.args):
            if isinstance(arg, ast.Starred):
                return "a starred argument"
            if i == index:
                return arg
    if any(kw.arg is None for kw in call.keywords):
        return "**kwargs"
    return None


def _functions_up(node: ast.AST, parents) -> list[ast.AST]:
    """The enclosing functions (and lambdas), innermost first."""
    out = []
    while node in parents:
        node = parents[node]
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            out.append(node)
    return out


def _params(fn: ast.AST) -> list[str]:
    a = fn.args
    return [x.arg for x in (*a.posonlyargs, *a.args, *a.kwonlyargs)] + [
        x.arg for x in (a.vararg, a.kwarg) if x
    ]


def _bindings(fn: ast.AST, name: str, parents) -> list[ast.AST]:
    """Every statement in `fn` itself (not in a nested function) that binds `name`."""
    out = []
    for node in ast.walk(fn):
        if node is fn or (_functions_up(node, parents) or [None])[0] is not fn:
            continue
        if isinstance(node, ast.Assign) and any(
            isinstance(n, ast.Name) and n.id == name for t in node.targets for n in _bound(t)
        ):
            out.append(node)
        elif isinstance(node, ast.AnnAssign | ast.AugAssign | ast.NamedExpr) and (
            isinstance(node.target, ast.Name) and node.target.id == name
        ):
            out.append(node)
        elif isinstance(node, ast.For | ast.comprehension | ast.With | ast.ExceptHandler):
            targets = (
                [node.target]
                if isinstance(node, ast.For | ast.comprehension)
                else [i.optional_vars for i in node.items if i.optional_vars]
                if isinstance(node, ast.With)
                else []
            )
            if any(isinstance(n, ast.Name) and n.id == name for t in targets for n in _bound(t)):
                out.append(node)
    return out


def _bound(target: ast.expr) -> list[ast.expr]:
    """What an assignment target binds: itself, or each element of a tuple or list (not the
    names inside a subscript's index, `d[x.filed_at] = ...`)."""
    if isinstance(target, ast.Tuple | ast.List):
        return [t for e in target.elts for t in _bound(e)]
    return _bound(target.value) if isinstance(target, ast.Starred) else [target]


def _attribute_problems(trees: dict[str, ast.Module]) -> list[str] | None:
    """Every assignment to an attribute `.filed_at` in first-party code (today one,
    `reported._Filings`) must be made right; each one that is not is a problem, used or not.
    None when there is no such assignment at all (then no `x.filed_at` can be trusted)."""
    seen, problems = 0, []
    for module, tree in trees.items():
        for node in ast.walk(tree):
            targets = (
                node.targets
                if isinstance(node, ast.Assign)
                else [node.target]
                if isinstance(node, ast.AnnAssign | ast.AugAssign)
                else []
            )
            for target in targets:
                for t in _bound(target):
                    if not (isinstance(t, ast.Attribute) and t.attr == PARAM):
                        continue
                    seen += 1
                    plain = isinstance(node, ast.AugAssign) or target is not t
                    if plain or node.value is None or not _is_maker(node.value):
                        problems.append(
                            f"{module}:{node.lineno}: `.{PARAM}` is set from something other "
                            "than `filing_dates`"
                        )
    return problems if seen else None


def _is_maker(expr: ast.expr) -> bool:
    return isinstance(expr, ast.Call) and _called_name(expr)[0] in MAKERS


def _check(expr, call, module: str, parents, attr_ok: bool, where: str, scan: Scan) -> None:
    """Follow one `filed_at` argument back to where it was made."""
    if isinstance(expr, str):
        scan.problems.append(f"{where}: cannot follow {expr}")
        return
    if expr is None:
        scan.problems.append(f"{where}: `{PARAM}` left out (None, no dates)")
        return
    if _is_maker(expr):
        return
    if isinstance(expr, ast.Attribute) and expr.attr == PARAM:
        if not attr_ok:
            scan.problems.append(f"{where}: no `.{PARAM}` is set from `filing_dates`")
        return
    if not isinstance(expr, ast.Name):
        scan.problems.append(f"{where}: `{ast.unparse(expr)}` is not a `filing_dates` mapping")
        return
    for fn in _functions_up(call, parents):
        bound = _bindings(fn, expr.id, parents)
        if expr.id in _params(fn):
            if isinstance(fn, ast.Lambda) or bound:
                scan.problems.append(f"{where}: `{expr.id}` is a lambda parameter or rebound")
                return
            carrier = _carrier_of(module, fn, expr.id)
            known = scan.carriers.setdefault(fn.name, [])
            if carrier not in known:
                known.append(carrier)
            return
        if bound:
            for node in bound:
                value = getattr(node, "value", None)
                if isinstance(node, ast.AugAssign) or not isinstance(
                    node, ast.Assign | ast.AnnAssign
                ):
                    scan.problems.append(
                        f"{where}: `{expr.id}` bound at line {node.lineno} by {type(node).__name__}"
                    )
                elif value is None or isinstance(
                    node.targets[0] if isinstance(node, ast.Assign) else node.target, ast.Tuple
                ):
                    scan.problems.append(f"{where}: `{expr.id}` unpacked at line {node.lineno}")
                else:
                    _check(
                        value,
                        node,
                        module,
                        parents,
                        attr_ok,
                        f"{where} <- line {node.lineno}",
                        scan,
                    )
            return
    scan.problems.append(f"{where}: `{expr.id}` is not bound in any enclosing function")


def scan_sources(sources: dict[str, str]) -> Scan:
    """Check every call to a guarded function or a carrier, to a fixpoint. `sources` maps a
    file's name to its text."""
    trees = {name: ast.parse(text) for name, text in sources.items()}
    attribute = _attribute_problems(trees)
    attr_ok = attribute is not None  # a bad assignment is already a problem of its own
    defined = {
        module: {
            n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
        }
        for module, tree in trees.items()
    }
    scan = Scan(carriers=_guarded_carriers(), problems=list(attribute or []))
    checked: set[tuple[int, Carrier]] = set()
    while True:
        before = sum(len(c) for c in scan.carriers.values())
        for module, tree in trees.items():
            parents = _parents(tree)
            for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
                name, as_attribute = _called_name(call)
                for carrier in list(scan.carriers.get(name, [])):
                    # a bare name the file defines itself is that file's own function
                    if not as_attribute and name in defined[module] and carrier.module != module:
                        continue
                    if (id(call), carrier) in checked:
                        continue
                    checked.add((id(call), carrier))
                    where = f"{module}:{call.lineno} {name}()"
                    argument = _argument(call, carrier, as_attribute)
                    _check(argument, call, module, parents, attr_ok, where, scan)
        if sum(len(c) for c in scan.carriers.values()) == before:
            return scan


def _first_party() -> dict[str, str]:
    return {str(p.relative_to(ROOT)): p.read_text() for p in _source_files()}


# -- the repository ------------------------------------------------------------------------------


def test_every_caller_passes_a_filing_dates_mapping():
    scan = scan_sources(_first_party())
    assert scan.problems == []
    # the scan really followed the callers it was written for (#765's paths)
    assert {"_meaning_note", "_growth", "_ratios", "_meaning_notes", "meaning_of"} <= set(
        scan.carriers
    )


# -- the scan itself, on small sources -----------------------------------------------------------

GOOD = """
from domains.fundamentals.facts import filing_dates, meaning_state

def note(fact, changes, filed_at):
    return meaning_state(fact, changes, filed_at)

def run(conn, cik, fact, changes):
    filed_at = filing_dates(conn, cik)
    return note(fact, changes, filed_at=filed_at)
"""


def test_a_mapping_from_filing_dates_through_a_carrier_passes():
    scan = scan_sources({"good.py": GOOD})
    assert scan.problems == []
    assert [c.name for c in scan.carriers["note"]] == ["note"]


@pytest.mark.parametrize(
    "source, problem",
    [
        (
            "def f(fact, changes):\n    return meaning_state(fact, changes, {'a': 1})\n",
            "is not a `filing_dates` mapping",
        ),
        ("def f(fact, changes):\n    return meaning_state(fact, changes)\n", "left out"),
        (
            "def f(fact, changes):\n    d = dict(x)\n"
            "    return dating_changes([fact], changes, d)\n",
            "is not a `filing_dates` mapping",
        ),
        (
            "def f(fact, changes):\n    return meaning_state(fact, changes, *rest)\n",
            "cannot follow a starred argument",
        ),
        (
            "def f(r, rc, v):\n    return side_of_recast(r, rc, v, filed_at=None)\n",
            "is not a `filing_dates` mapping",
        ),
        (
            "def f(h):\n    return period_accessions(h, 'c', {}, unknown)\n",
            "is not bound in any enclosing function",
        ),
        (
            "class A:\n    def __init__(self):\n        self.filed_at = {}\n"
            "def f(a, fact, changes):\n    return meaning_state(fact, changes, a.filed_at)\n",
            "is set from something other than `filing_dates`",
        ),
        (
            "class A:\n    def __init__(self, d):\n        self.filed_at, self.x = d, 1\n",
            "is set from something other than `filing_dates`",
        ),
        (
            "def f(a, fact, changes):\n    return meaning_state(fact, changes, a.filed_at)\n",
            "no `.filed_at` is set from `filing_dates`",
        ),
        (
            "def f(fact, changes):\n    return meaning_state(fact, changes, FilingDates({}))\n",
            "is not a `filing_dates` mapping",
        ),
    ],
)
def test_a_plain_or_missing_mapping_is_flagged(source, problem):
    scan = scan_sources({"bad.py": source})
    assert len(scan.problems) == 1 and problem in scan.problems[0], scan.problems


def test_a_carriers_own_caller_is_checked():
    source = GOOD + "\ndef other(fact, changes):\n    return note(fact, changes, {})\n"
    scan = scan_sources({"carrier.py": source})
    assert len(scan.problems) == 1 and "carrier.py:12 note()" in scan.problems[0]


def test_a_method_carrier_skips_self_and_a_closure_reads_the_outer_name():
    source = """
class Notes:
    def add(self, fact, changes, filed_at):
        return state_for_change(fact, None, changes, filed_at)

def run(conn, cik, fact, changes):
    filed_at = filing_dates(conn, cik)
    inner = lambda: Notes().add(fact, changes, filed_at)
    return inner(), Notes().add(fact, changes, {})
"""
    scan = scan_sources({"m.py": source})
    assert len(scan.problems) == 1 and "m.py:9 add()" in scan.problems[0], scan.problems
