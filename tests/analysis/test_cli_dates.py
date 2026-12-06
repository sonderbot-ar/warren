"""Every day typed on the analysis command line is read by the parser (backlog #738)."""

from contextlib import nullcontext
from datetime import date

import pytest

from domains.analysis import __main__ as cli

BAD = ["2019-13-01", "2019-02-30", "20191201", "2019-W48-7", ""]

COMMANDS = [
    ["dcf", "--ticker", "TST"],
    ["dcf", "--ticker", "TST", "--as-of", "2019-06-30"],  # the second of a repeated --as-of
    ["fallbacks"],
    ["debt-checks"],
    ["misdated-scan"],
    ["reported", "--ticker", "TST", "--period", "FY2019"],
    ["series", "--ticker", "TST", "--period", "FY2019"],
]


def _no_db(*args, **kwargs):
    raise AssertionError("the database was opened for a refused date")


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize("bad", BAD)
def test_a_mistyped_day_is_one_usage_error(command, bad, monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_db_connection", _no_db)
    with pytest.raises(SystemExit) as exit_:
        cli.main([*command, "--as-of", bad])
    assert exit_.value.code == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("usage: ")
    assert f"error: argument --as-of: expected YYYY-MM-DD, got {bad!r}" in err
    assert "Traceback" not in err


def test_dcf_hands_each_repeated_day_on_as_a_date(monkeypatch, capsys):
    seen = []

    def fake_run(conn, ticker, as_of):
        seen.append(as_of)
        raise ValueError("stub: no data")

    monkeypatch.setattr(cli, "get_db_connection", lambda: nullcontext(None))
    monkeypatch.setattr(cli, "apply_migrations", lambda conn: None)
    monkeypatch.setattr(cli, "run_baseline", fake_run)
    args = ["dcf", "--ticker", "MSFT", "--as-of", "2019-06-30", "--as-of", "2020-02-29"]
    assert cli.main(args) == 1  # both runs "failed" in the stub
    assert seen == [date(2019, 6, 30), date(2020, 2, 29)]


def test_fallbacks_hands_its_day_on_as_a_date(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "get_db_connection", lambda: nullcontext(None))
    monkeypatch.setattr(cli, "fallback_backtest", lambda conn, as_of: seen.append(as_of) or [])
    assert cli.main(["fallbacks", "--as-of", "2019-06-30"]) == 0
    assert seen == [date(2019, 6, 30)]
