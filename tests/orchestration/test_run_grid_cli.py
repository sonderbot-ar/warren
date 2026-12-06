"""`python main.py run-grid`: the grid run on the pipeline's command line (backlog #751).

Moved with the command from tests/evaluation/test_cli_dates.py (backlog #738, #741), with the
same inputs and assertions: every day and time is read by the parser before anything runs.
"""

import pytest

from domains.orchestration import __main__ as cli

BAD = ["2019-13-01", "2019-02-30", "20191201", "2019-W48-7", ""]


def _no_db(*args, **kwargs):
    raise AssertionError("the database was opened for a refused value")


@pytest.mark.parametrize("option", ["--from", "--to"])
@pytest.mark.parametrize("bad", BAD)
def test_a_mistyped_day_is_one_usage_error(option, bad, monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_db_connection", _no_db)
    with pytest.raises(SystemExit) as exit_:
        cli.main(["run-grid", "--max-usd", "1", option, bad])
    assert exit_.value.code == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("usage: ")
    assert f"error: argument {option}: expected YYYY-MM-DD, got {bad!r}" in err
    assert "Traceback" not in err


# run-grid --since is a UTC time, checked in the parser (backlog #741)


@pytest.mark.parametrize("bad", ["2026-11-20t09:00:00z", "yesterday", "2026-11-20", ""])
def test_a_mistyped_since_is_one_usage_error(bad, monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_db_connection", _no_db)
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


def test_evaluation_no_longer_has_the_command(capsys):
    from domains.evaluation import __main__ as evaluation

    with pytest.raises(SystemExit) as exit_:
        evaluation.main(["run-grid", "--max-usd", "1"])
    assert exit_.value.code == 2
    assert "invalid choice: 'run-grid'" in capsys.readouterr().err


def test_a_dry_run_lists_the_grid_without_any_ai_call(monkeypatch, capsys, tmp_path):
    from contextlib import nullcontext

    from domains.evaluation import grid_run

    monkeypatch.setattr(cli, "get_db_connection", lambda: nullcontext(None))
    monkeypatch.setattr(cli, "apply_migrations", lambda conn: None)
    monkeypatch.setattr(grid_run, "pending", lambda conn, cases: (cases, []))
    monkeypatch.setattr(grid_run, "estimate_usd", lambda conn, n: 0.25 * n)
    monkeypatch.setattr(cli, "make_deps", _no_db)
    args = ["run-grid", "--max-usd", "1", "--dry-run", "--ticker", "msft", "--from", "2026-01-01"]
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert out.startswith("0 grid cases done, ")
    assert "next MSFT_2026-" in out
