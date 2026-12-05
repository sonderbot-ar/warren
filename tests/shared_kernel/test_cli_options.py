"""Every date typed on a command line goes through one of the shared checks (backlog #741).

Each command line builds its whole parser inside `main` and calls `parse_args` once; the test
stops it there, keeps the parser and walks it with its sub-commands.
"""

import argparse
import importlib

import pytest

from shared_kernel.cli import day, month, utc_instant

MODULES = [
    "domains.fundamentals.__main__",
    "domains.analysis.__main__",
    "domains.evaluation.__main__",
    "domains.news.__main__",
    "domains.market.__main__",
    "domains.llm.__main__",
    "domains.orchestration.__main__",  # root main.py only calls this one
    "webapp.__main__",
]
DATE_NAMES = {"--as-of", "--actuals-as-of", "--from", "--to", "--end", "--since"}
DATE_TYPES = (day, month, utc_instant)


class _Stopped(Exception):
    pass


def _parser_of(module_name, monkeypatch) -> argparse.ArgumentParser:
    seen = []

    def stop(self, args=None, namespace=None):
        seen.append(self)
        raise _Stopped

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", stop)
    module = importlib.import_module(module_name)
    with pytest.raises(_Stopped):
        module.main([])
    return seen[0]


def _options(parser, path=()):
    """(command path, option) for every option of the parser and its sub-commands."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                yield from _options(sub, (*path, name))
        elif action.option_strings:
            yield path, action


def _dated(module_name, monkeypatch):
    found = {}
    for path, action in _options(_parser_of(module_name, monkeypatch)):
        if DATE_NAMES & set(action.option_strings) or "YYYY-MM" in (action.help or ""):
            found[(" ".join(path), "/".join(action.option_strings))] = action.type
    return found


@pytest.mark.parametrize("module_name", MODULES)
def test_every_date_option_uses_a_shared_check(module_name, monkeypatch):
    unchecked = [
        f"{module_name}: {command} {option}"
        for (command, option), type_ in _dated(module_name, monkeypatch).items()
        if type_ not in DATE_TYPES
    ]
    assert unchecked == []


def test_the_walk_finds_the_options_it_should(monkeypatch):
    found = {}
    for module_name in MODULES:
        for key, type_ in _dated(module_name, monkeypatch).items():
            found[(module_name.split(".")[-2], *key)] = type_
    assert found[("analysis", "dcf", "--as-of")] is day
    assert found[("evaluation", "backtest", "--actuals-as-of")] is day
    assert found[("evaluation", "ranges origins", "--from")] is day
    assert found[("evaluation", "run-grid", "--since")] is utc_instant
    assert found[("fundamentals", "revenue-parts fetch", "--since")] is month
    assert found[("fundamentals", "report", "--as-of")] is day
    assert found[("orchestration", "run", "--as-of")] is day
    assert len(found) >= 20


PROGS = {
    "domains.fundamentals.__main__": "python -m domains.fundamentals",
    "domains.analysis.__main__": "python -m domains.analysis",
    "domains.evaluation.__main__": "python -m domains.evaluation",
    "domains.news.__main__": "python -m domains.news",
    "domains.market.__main__": "python -m domains.market",
    "domains.llm.__main__": "python -m domains.llm",
    "domains.orchestration.__main__": "python main.py",
    "webapp.__main__": "python -m webapp",
}


@pytest.mark.parametrize("module_name", MODULES)
def test_each_command_line_builds_its_parser_without_parsing(module_name):
    """Backlog #744 Step 1: `build_parser()` is public and parses nothing."""
    parser = importlib.import_module(module_name).build_parser()
    assert isinstance(parser, argparse.ArgumentParser)
    assert parser.prog == PROGS[module_name]
