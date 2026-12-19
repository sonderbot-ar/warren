"""The static type check's configuration can only grow (backlog #905, widened by #917).

CI runs `mypy` with the `[tool.mypy]` table of `pyproject.toml`. These tests pin what the designs
(`docs/designs/backlog-905-type-check.md`, `docs/designs/backlog-917-type-check-widen.md`) set, so
the check is not weakened quietly: the scope keeps all its directories, the pydantic plugin and
`check_untyped_defs` stay on, nothing in the scope is ignored, the only override lets untyped
third-party libraries (pandas, yfinance) be `Any`, mypy is pinned, and the workflow runs it after
ruff and before pytest.
"""

import re
import tomllib

from shared_kernel.config import PROJECT_ROOT

SCOPE = (
    "shared_kernel",
    "domains/llm",
    "domains/cases",  # backlog #917
    "domains/news",
    "domains/market",
    "domains/orchestration",  # backlog #917 part 2
    "domains/fundamentals",  # backlog #917 part 3
    "domains/evaluation",  # backlog #917 part 4
    "domains/analysis",  # backlog #917 part 5
    "webapp",  # backlog #917, the front-end team's code (PR #510)
)


def _mypy_table() -> dict:
    return tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text())["tool"]["mypy"]


def test_the_scope_keeps_every_directory():
    files = _mypy_table()["files"]
    for path in SCOPE:
        assert path in files, f"{path} left the mypy scope"


def test_the_plugin_and_untyped_bodies_stay_on():
    table = _mypy_table()
    assert "pydantic.mypy" in table["plugins"]
    assert table["check_untyped_defs"] is True
    assert table["python_version"] == "3.11"
    # "skip" would turn every type imported from outside the scope into Any (PR #916 gatekeeper)
    assert table["follow_imports"] == "silent"


def test_no_other_config_file_overrides_pyproject():
    # mypy reads mypy.ini, .mypy.ini and setup.cfg before pyproject.toml, and uses the first it
    # finds, so any of them would silently replace the [tool.mypy] table (PR #916 gatekeeper)
    for name in ("mypy.ini", ".mypy.ini"):
        assert not (PROJECT_ROOT / name).exists(), f"{name} would override [tool.mypy]"
    setup_cfg = PROJECT_ROOT / "setup.cfg"
    if setup_cfg.exists():
        assert not re.search(r"^\s*\[mypy", setup_cfg.read_text(), re.M), "setup.cfg sets mypy"


# The only keys [tool.mypy] may hold. A deny-list missed `strict_optional = false` (PR #916
# gatekeeper): any new key, even one that makes the check stricter, is added here on purpose.
ALLOWED_KEYS = {
    "files",
    "python_version",
    "plugins",
    "check_untyped_defs",
    "follow_imports",
    "overrides",
}

# Third-party libraries with no types of their own, read as Any (backlog #917). Never a module of
# this repository, and never any option but ignore_missing_imports.
UNTYPED_THIRD_PARTY = {"pandas", "pandas.*", "yfinance", "yfinance.*"}


def test_the_table_holds_only_the_allowed_keys():
    extra = set(_mypy_table()) - ALLOWED_KEYS
    assert not extra, f"[tool.mypy] sets {sorted(extra)}; add a stricter flag to ALLOWED_KEYS"


def test_overrides_only_let_untyped_third_party_libraries_be_any():
    for override in _mypy_table().get("overrides", []):
        assert set(override) == {"module", "ignore_missing_imports"}, f"override sets {override}"
        assert override["ignore_missing_imports"] is True
        modules = override["module"]
        modules = [modules] if isinstance(modules, str) else modules
        extra = set(modules) - UNTYPED_THIRD_PARTY
        assert not extra, f"override covers {sorted(extra)}; only untyped third-party libraries"
        for module in modules:
            top = module.split(".")[0]
            assert not (PROJECT_ROOT / top).exists(), f"{module} is this repository's code"


def test_nothing_is_ignored():
    for path in SCOPE:
        # a .pyi stub beside a module replaces it for mypy, hiding its errors (PR #916 gatekeeper)
        stubs = sorted((PROJECT_ROOT / path).rglob("*.pyi"))
        assert not stubs, f"{stubs[0].relative_to(PROJECT_ROOT)} hides its module from mypy"
        for source in sorted((PROJECT_ROOT / path).rglob("*.py")):
            text = source.read_text()
            name = source.relative_to(PROJECT_ROOT)
            assert not re.search(r"#\s*type\s*:\s*ignore", text), f"{name} ignores a type"
            assert not re.search(r"#\s*mypy\s*:", text), f"{name} sets a mypy option"
            assert "no_type_check" not in text, f"{name} turns the check off for a function"


def test_mypy_is_pinned():
    pins = (PROJECT_ROOT / "requirements.txt").read_text()
    assert re.search(r"^mypy==\d+\.\d+\.\d+$", pins, re.M)


def _workflow() -> list[str]:
    return (PROJECT_ROOT / ".github/workflows/tests.yml").read_text().splitlines()


def test_the_workflow_runs_mypy_after_ruff_and_before_pytest():
    steps = [line.strip() for line in _workflow() if line.strip().startswith("- run:")]
    assert "- run: mypy" in steps, "CI no longer runs mypy with the pyproject scope"
    mypy = steps.index("- run: mypy")
    assert steps.index("- run: ruff format --check .") < mypy
    assert mypy < next(i for i, s in enumerate(steps) if "pytest" in s)


def test_no_step_of_the_workflow_may_fail_or_be_skipped():
    # a failing step must fail the job: no continue-on-error anywhere, and the mypy step runs
    # with no key besides `run` (no `if:`, `shell:` or `env:`) (PR #916 gatekeeper)
    lines = _workflow()
    assert not any("continue-on-error" in line for line in lines)
    start = next(i for i, line in enumerate(lines) if line.strip() == "- run: mypy")
    indent = len(lines[start]) - len(lines[start].lstrip())
    for line in lines[start + 1 :]:
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
        assert line.strip().startswith("#"), f"the mypy step sets {line.strip()!r}"
