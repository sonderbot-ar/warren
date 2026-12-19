"""Every option typed on a command line is checked or declared free text (backlogs #741, #744).

Each command line exposes `build_parser()`. The test builds it with the public
`ArgumentParser.add_argument`, `add_argument_group` and `add_mutually_exclusive_group` watched,
so it sees every option and the parser (`prog`) it belongs to, without argparse's private names.

Rule A: an option that takes a value with no type of its own (read as plain text) and no
`choices` must be listed in FREE_TEXT, with a reason for its name in WHY. A new one fails until
its author gives it a type or lists it, so the choice is in front of a reviewer.

Rule B: an option named like a date, or whose help says `YYYY-MM`, must use a check from
`shared_kernel.cli`.
"""

import argparse
import importlib

import pytest

from shared_kernel.cli import day, utc_instant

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
DATE_NAMES = {"--as-of", "--actuals-as-of", "--from", "--to", "--end", "--since"}

# Why each option name may stay plain text: the command checks the value itself, against the
# database or a file, or the value is a name with no fixed form.
WHY = {
    "--ticker": "a ticker; the command checks it against the universe",
    "--period": "FY2025, FY2025Q3 or latest-*; read by the reported-figures parser",
    "--run-id": "a run id; looked up in the database",
    "--sim-id": "a simulation id; looked up in the database",
    "--pipeline-id": "a pipeline id; looked up in the database",
    "event_run_id": "an event run id; looked up in the database",
    "--batch": "a batch id; looked up in the database",
    "--build": "a range build id; looked up in the database",
    "--case": "a case id; looked up in the case library",
    "--cases-file": "a file path",
    "--guidance": "a file path",
    "--shocks": "a file path",
    "--set": "NAME=VALUE; parsed and checked by the what-if command",
    "--add": "NAME=VALUE; parsed and checked by the what-if command",
    "--switch": "a terminal formula name; checked by the what-if command",
    "--debt-use": "what a debt change is for; checked by the what-if command",
    "--name": "an assumption name; a filter",
    "--output": "NAME:PERIOD; checked against the answer's outputs",
    "--event-type": "an event type; checked against the closed list",
    "--reviewer": "a reviewer's name, stored as given",
}

# (command line, command, option) for every plain-text option today.
FREE_TEXT = """
    fundamentals | ingest | --ticker
    fundamentals | report | --ticker
    fundamentals | revenue-parts show | --ticker
    fundamentals | revenue-parts show | --period
    analysis | dcf | --ticker
    analysis | reproduce | --run-id
    analysis | simulate | --run-id
    analysis | simulate | --shocks
    analysis | reproduce-sim | --sim-id
    analysis | reported | --ticker
    analysis | reported | --period
    analysis | series | --ticker
    analysis | series | --period
    analysis | whatif | --run-id
    analysis | whatif | --set
    analysis | whatif | --add
    analysis | whatif | --switch
    analysis | whatif | --debt-use
    analysis | sensitivity | --run-id
    analysis | sources | --run-id
    analysis | sources | --name
    analysis | debt-checks | --ticker
    analysis | misdated-scan | --ticker
    analysis | tax-screen | --ticker
    analysis | tax-reconciliation | --ticker
    analysis | fresh-runs | --ticker
    analysis | notes | --run-id
    analysis | inputs | --run-id
    analysis | inputs | --output
    evaluation | run | --case
    evaluation | run | --cases-file
    evaluation | run | --guidance
    evaluation | report | --batch
    evaluation | backtest | --case
    evaluation | backtest | --cases-file
    evaluation | backtest | --guidance
    evaluation | reproduce | --batch
    evaluation | reproduce | --cases-file
    evaluation | reproduce | --guidance
    evaluation | ranges origins | --ticker
    evaluation | ranges test | --batch
    evaluation | ranges test | --guidance
    evaluation | ranges reproduce | --build
    evaluation | ranges scaled-test | --build
    evaluation | ranges coverage-tests | --build
    evaluation | ranges basis-flags-check | --build
    evaluation | ranges basis-flags-check | --ticker
    evaluation | ranges reproduce | --guidance
    evaluation | ranges run | --run-id
    evaluation | ranges run | --sim-id
    evaluation | track-record | --ticker
    evaluation | past-events | --ticker
    evaluation | past-events | --event-type
    evaluation | rescore | --ticker
    news | ingest | --case
    news | events | --case
    news | rebuild-events | event_run_id
    news | sample | --case
    news | report | --case
    llm | classify | --case
    llm | propose | --case
    llm | review | --case
    llm | review | --reviewer
    orchestration | run | --ticker
    orchestration | resume | --pipeline-id
    orchestration | show | --pipeline-id
    orchestration | reproduce | --pipeline-id
    orchestration | report | --pipeline-id
    orchestration | simulations | --run-id
    orchestration | simulations | --pipeline-id
    orchestration | run-grid | --ticker
"""


def _free_text():
    rows = [line.split(" | ") for line in FREE_TEXT.strip().splitlines()]
    return {tuple(part.strip() for part in row) for row in rows}


def _short(module_name):
    return module_name.split(".")[-2]


def _built(module_name):
    """[(prog, action)] for every argument the module's `build_parser()` adds."""
    found = []

    def watched(container, prog):
        add = container.add_argument

        def add_argument(*args, **kwargs):
            action = add(*args, **kwargs)
            found.append((prog, action))
            return action

        container.add_argument = add_argument
        nested = container.add_mutually_exclusive_group  # a group inside an argument group
        container.add_mutually_exclusive_group = lambda *a, **k: watched(nested(*a, **k), prog)
        return container

    parser_add = argparse.ArgumentParser.add_argument
    group = argparse.ArgumentParser.add_argument_group
    exclusive = argparse.ArgumentParser.add_mutually_exclusive_group

    def add_argument(self, *args, **kwargs):
        action = parser_add(self, *args, **kwargs)
        found.append((self.prog, action))
        return action

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(argparse.ArgumentParser, "add_argument", add_argument)
        mp.setattr(
            argparse.ArgumentParser,
            "add_argument_group",
            lambda self, *a, **k: watched(group(self, *a, **k), self.prog),
        )
        mp.setattr(
            argparse.ArgumentParser,
            "add_mutually_exclusive_group",
            lambda self, *a, **k: watched(exclusive(self, *a, **k), self.prog),
        )
        root = importlib.import_module(module_name).build_parser()
    return root.prog, found


def _options(module_name):
    """{(command line, command, option): action}, the command as typed after the root."""
    root, built = _built(module_name)
    out = {}
    for prog, action in built:
        command = prog.removeprefix(root).strip()
        name = action.option_strings[0] if action.option_strings else action.dest
        out[(_short(module_name), command, name)] = action
    return out


def _all_options():
    out = {}
    for module_name in MODULES:
        out.update(_options(module_name))
    return out


def _is_shared_check(type_):
    return getattr(type_, "__module__", None) == "shared_kernel.cli"


@pytest.mark.parametrize("module_name", MODULES)
def test_each_command_line_builds_its_parser_without_parsing(module_name):
    """Backlog #744 Step 1: `build_parser()` is public and parses nothing."""
    parser = importlib.import_module(module_name).build_parser()
    assert isinstance(parser, argparse.ArgumentParser)
    assert parser.prog == PROGS[module_name]


def _plain(options):
    """The value options read as plain text: no type (or `str`, the same) and no choices."""
    return {
        key
        for key, action in options.items()
        if action.nargs != 0 and action.type in (None, str) and action.choices is None
    }


def test_every_plain_text_option_is_declared():
    """Rule A: a value option with no type (or `str`) and no choices is listed; none is stale."""
    plain = _plain(_all_options())
    listed = _free_text()
    assert sorted(plain - listed) == [], "give these a type, or list them in FREE_TEXT"
    assert sorted(listed - plain) == [], "these are typed or gone: take them out of FREE_TEXT"
    assert {name for _, _, name in listed} <= WHY.keys()


def test_every_date_option_uses_a_shared_check():
    """Rule B: date names and `YYYY-MM` help texts take a check from `shared_kernel.cli`."""
    unchecked = [
        " ".join(key)
        for key, action in _all_options().items()
        if (DATE_NAMES & set(action.option_strings) or "YYYY-MM" in (action.help or ""))
        and not _is_shared_check(action.type)
    ]
    assert unchecked == []


def test_the_walk_finds_the_options_it_should():
    found = _all_options()
    dated = {k: a.type for k, a in found.items() if DATE_NAMES & set(a.option_strings)}
    assert dated[("analysis", "dcf", "--as-of")] is day
    assert dated[("evaluation", "backtest", "--actuals-as-of")] is day
    assert dated[("evaluation", "ranges origins", "--from")] is day
    assert dated[("orchestration", "run-grid", "--since")] is utc_instant
    assert _is_shared_check(dated[("fundamentals", "revenue-parts fetch", "--since")])
    assert dated[("fundamentals", "report", "--as-of")] is day  # added after its group
    assert dated[("orchestration", "run", "--as-of")] is day
    assert len(dated) == 23  # tax-reconciliation --as-of (#939)
    # options inside a mutually exclusive group are seen, with their command
    assert ("fundamentals", "ingest", "--all") in found
    assert ("webapp", "", "--port") in found


def test_a_group_inside_a_group_is_seen(monkeypatch):
    module = importlib.import_module("domains.market.__main__")
    real = module.build_parser

    def with_nested():
        parser = real()
        parser.add_argument_group("g").add_mutually_exclusive_group().add_argument("--start")
        return parser

    monkeypatch.setattr(module, "build_parser", with_nested)
    assert ("market", "", "--start") in _options("domains.market.__main__")


@pytest.mark.parametrize("type_", [None, str])
def test_rule_a_catches_a_new_plain_text_option(type_, monkeypatch):
    """A new `--start` read as plain text is caught by Rule A, whatever its name or help says."""
    module = importlib.import_module("domains.market.__main__")
    real = module.build_parser

    def with_start():
        parser = real()
        parser.add_argument("--start", type=type_, help="first day")
        return parser

    monkeypatch.setattr(module, "build_parser", with_start)
    assert _plain(_options("domains.market.__main__")) - _free_text() == {("market", "", "--start")}


def test_the_tax_tables_options_are_seen_and_need_no_free_text_entry():
    """Backlog #943: `--source` has choices and `tax-tables fetch --refresh` takes no value, so
    neither belongs in FREE_TEXT."""
    found = {**_options("domains.fundamentals.__main__"), **_options("domains.analysis.__main__")}
    source = found[("analysis", "tax-reconciliation", "--source")]
    assert tuple(source.choices) == ("companyfacts", "fsn") and source.default == "companyfacts"
    assert found[("fundamentals", "tax-tables fetch", "--refresh")].nargs == 0
    assert ("analysis", "tax-reconciliation", "--source") not in _free_text()
    assert ("fundamentals", "tax-tables fetch", "--refresh") not in _free_text()
