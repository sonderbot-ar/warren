"""Every day typed on the evaluation command line is read by the parser (backlog #738)."""

from contextlib import nullcontext
from datetime import date

import pytest

from domains.evaluation import __main__ as cli
from domains.evaluation import rescore, track_record
from domains.evaluation.harness import EvaluationError

BAD = ["2019-13-01", "2019-02-30", "20191201", "2019-W48-7", ""]

# (command, the day option it takes)
COMMANDS = [
    (["backtest"], "--actuals-as-of"),
    (["rescore"], "--actuals-as-of"),
    (["track-record", "--ticker", "TST"], "--as-of"),
    (["past-events", "--ticker", "TST", "--event-type", "policy"], "--as-of"),
    (["ranges", "origins"], "--from"),
    (["ranges", "origins"], "--to"),
    (["grid"], "--end"),
    (["run-grid", "--max-usd", "1"], "--from"),
    (["run-grid", "--max-usd", "1"], "--to"),
]


def _no_db(*args, **kwargs):
    raise AssertionError("the database was opened for a refused date")


@pytest.mark.parametrize(("command", "option"), COMMANDS)
@pytest.mark.parametrize("bad", BAD)
def test_a_mistyped_day_is_one_usage_error(command, option, bad, monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_db_connection", _no_db)
    monkeypatch.setattr(cli, "load_cases", _no_db)
    with pytest.raises(SystemExit) as exit_:
        cli.main([*command, option, bad])
    assert exit_.value.code == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("usage: ")
    assert f"error: argument {option}: expected YYYY-MM-DD, got {bad!r}" in err
    assert "Traceback" not in err


def test_track_record_hands_its_day_on_as_a_date(monkeypatch):
    seen = []

    def fake(conn, ticker, as_of):
        seen.append(as_of)
        raise EvaluationError("stub")

    monkeypatch.setattr(cli, "get_db_connection", lambda: nullcontext(None))
    monkeypatch.setattr(cli, "apply_migrations", lambda conn: None)
    monkeypatch.setattr(track_record, "track_record", fake)
    assert cli.main(["track-record", "--ticker", "TST", "--as-of", "2021-07-01"]) == 1
    assert cli.main(["track-record", "--ticker", "TST"]) == 1
    assert seen == [date(2021, 7, 1), None]


def test_rescore_hands_its_actuals_day_on_as_a_date(monkeypatch):
    seen = []

    def fake(conn, tickers, actuals):
        seen.append(actuals)
        raise RuntimeError("stub: stop after the call")

    monkeypatch.setattr(cli, "get_db_connection", lambda: nullcontext(None))
    monkeypatch.setattr(rescore, "hindsight_rescore", fake)
    with pytest.raises(RuntimeError, match="stub"):
        cli.main(["rescore", "--actuals-as-of", "2026-11-16"])
    assert seen == [date(2026, 11, 16)]


# run-grid --since is a UTC time, checked in the parser (backlog #741)


@pytest.mark.parametrize("bad", ["2026-11-20t09:00:00z", "yesterday", "2026-11-20", ""])
def test_a_mistyped_since_is_one_usage_error(bad, monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_db_connection", _no_db)
    monkeypatch.setattr(cli, "load_cases", _no_db)
    with pytest.raises(SystemExit) as exit_:
        cli.main(["run-grid", "--max-usd", "1", "--since", bad])
    assert exit_.value.code == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("usage: ")
    assert f"error: argument --since: expected YYYY-MM-DDTHH:MM:SSZ (UTC), got {bad!r}" in err
    assert "Traceback" not in err


def test_a_future_since_is_refused_before_anything_runs(monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_db_connection", _no_db)
    with pytest.raises(SystemExit) as exit_:
        cli.main(["run-grid", "--max-usd", "1", "--since", "9999-01-01T00:00:00Z"])
    assert exit_.value.code == 2
    assert "is in the future: AI spend since then is always $0" in capsys.readouterr().err


def test_a_good_since_reaches_the_grid_run_unchanged(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "cmd_run_grid", lambda args: seen.append(args.since) or 0)
    assert cli.main(["run-grid", "--max-usd", "1", "--since", "2026-11-20T09:00:00Z"]) == 0
    assert cli.main(["run-grid", "--max-usd", "1"]) == 0
    assert seen == ["2026-11-20T09:00:00Z", None]
