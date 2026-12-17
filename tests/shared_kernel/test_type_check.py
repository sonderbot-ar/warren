"""The static type check's configuration can only grow (backlog #905).

CI runs `mypy` with the `[tool.mypy]` table of `pyproject.toml`. These tests pin what the design
(`docs/designs/backlog-905-type-check.md`) set, so the check is not weakened quietly: the scope
keeps both directories, the pydantic plugin and `check_untyped_defs` stay on, nothing in the scope
is ignored, mypy is pinned, and the workflow runs it after ruff and before pytest.
"""

import re
import tomllib

from shared_kernel.config import PROJECT_ROOT

SCOPE = ("shared_kernel", "domains/llm")


def _mypy_table() -> dict:
    return tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text())["tool"]["mypy"]


def test_the_scope_keeps_both_directories():
    files = _mypy_table()["files"]
    for path in SCOPE:
        assert path in files, f"{path} left the mypy scope"


def test_the_plugin_and_untyped_bodies_stay_on():
    table = _mypy_table()
    assert "pydantic.mypy" in table["plugins"]
    assert table["check_untyped_defs"] is True
    assert table["python_version"] == "3.11"


def test_nothing_is_ignored():
    table = _mypy_table()
    for key in ("ignore_errors", "disable_error_code", "overrides", "exclude"):
        assert key not in table, f"[tool.mypy] sets {key}"
    for path in SCOPE:
        for source in sorted((PROJECT_ROOT / path).rglob("*.py")):
            text = source.read_text()
            assert "type: ignore" not in text, f"{source.relative_to(PROJECT_ROOT)} ignores a type"
            assert "mypy:" not in text, f"{source.relative_to(PROJECT_ROOT)} sets a mypy option"


def test_mypy_is_pinned():
    pins = (PROJECT_ROOT / "requirements.txt").read_text()
    assert re.search(r"^mypy==\d+\.\d+\.\d+$", pins, re.M)


def test_the_workflow_runs_mypy_after_ruff_and_before_pytest():
    steps = [
        line.strip()
        for line in (PROJECT_ROOT / ".github/workflows/tests.yml").read_text().splitlines()
        if line.strip().startswith("- run:")
    ]
    assert "- run: mypy" in steps, "CI no longer runs mypy with the pyproject scope"
    mypy = steps.index("- run: mypy")
    assert steps.index("- run: ruff format --check .") < mypy
    assert mypy < next(i for i, s in enumerate(steps) if "pytest" in s)
