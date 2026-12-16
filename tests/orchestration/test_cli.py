"""The command line end to end on Test Corp with a fake model (M7 Step 5)."""

import json

import pytest

from domains.evaluation import grid_run
from domains.news.matching import load_aliases, load_headline_rule
from domains.orchestration import __main__ as cli
from domains.orchestration import graph
from shared_kernel.database import get_db_connection
from tests.analysis.conftest import AS_OF


@pytest.fixture
def wired(world, db_path, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "get_db_connection",
                        lambda path=None: get_db_connection(path or db_path))  # fmt: skip
    monkeypatch.setattr(cli, "FOLDERS", graph.Folders(tmp_path / "reports", tmp_path / "tel"))
    monkeypatch.setattr(cli, "make_deps", lambda conn: _deps(world, conn))
    monkeypatch.setenv("WARREN_ANTHROPIC_API_KEY", "sk-test")
    return world


def _deps(world, conn):
    deps = world.deps()
    deps.conn = conn
    return deps


ARGS = ["run", "--ticker", "TST", "--as-of", "2020-06-30", "--seed", "7", "--n", "200"]


def test_run_end_to_end_writes_a_report_and_telemetry(wired, tmp_path, capsys):
    assert cli.main(ARGS) == 0
    out = capsys.readouterr().out
    assert "TST_2020-06-30_p1  value per share baseline" in out and "named p10" in out
    assert (tmp_path / "reports" / "TST_2020-06-30_p1.md").exists()
    assert (tmp_path / "tel" / "TST_2020-06-30_p1.jsonl").exists()
    assert cli.main(["show", "--pipeline-id", "TST_2020-06-30_p1"]) == 0
    assert "write_report" in capsys.readouterr().out


def test_reproduce_passes_and_fails_after_a_stored_output_changes(wired, capsys):
    assert cli.main(ARGS) == 0
    assert cli.main(["reproduce", "--pipeline-id", "TST_2020-06-30_p1"]) == 0
    out = capsys.readouterr().out
    assert out.count("OK") == 4 and "MISMATCH" not in out
    assert "OK range misses" in out
    wired.conn.execute("UPDATE simulation_outputs SET p50 = p50 + 1 WHERE name = 'revenue'")
    wired.conn.commit()
    assert cli.main(["reproduce", "--pipeline-id", "TST_2020-06-30_p1"]) == 1
    out = capsys.readouterr().out
    assert "MISMATCH" in out and "revenue" in out and "p50: stored" in out  # says why (#93)


def test_reproduce_names_a_rate_check_line_that_changed(wired, capsys):
    # backlog #93: a stored rate-check line that today's code would not write fails the check
    assert cli.main(ARGS) == 0
    wired.conn.execute("UPDATE simulations SET notes = notes || char(10) || 'edited line'")
    wired.conn.commit()
    capsys.readouterr()
    assert cli.main(["reproduce", "--pipeline-id", "TST_2020-06-30_p1"]) == 1
    assert "rate check stored: edited line" in capsys.readouterr().out


def test_reproduce_names_misses_that_changed_after_the_report(wired, capsys):
    from datetime import date

    from tests.evaluation.test_run_ranges import add_origin

    assert cli.main(ARGS) == 0
    capsys.readouterr()
    quarters = [{"h": 1, "period": "X1", "period_end": "2020-03-31", "filed": date(2020, 5, 1),
                 "actual_rev": 101.0, "actual_ebit": 10.0}]  # fmt: skip
    add_origin(wired.conn, "OTH", date(2020, 1, 1), quarters)  # filed before the as-of date
    assert cli.main(["reproduce", "--pipeline-id", "TST_2020-06-30_p1"]) == 1
    out = capsys.readouterr().out
    assert "MISMATCH range misses" in out and "report --pipeline-id TST_2020-06-30_p1" in out
    assert cli.main(["report", "--pipeline-id", "TST_2020-06-30_p1"]) == 0
    capsys.readouterr()
    assert cli.main(["reproduce", "--pipeline-id", "TST_2020-06-30_p1"]) == 0  # the remedy works
    out = capsys.readouterr().out
    assert "OK range misses" in out and "MISMATCH" not in out


def test_later_exits_4_and_resume_asks_then_finishes(wired, monkeypatch, capsys):
    assert cli.main([*ARGS, "--review", "later"]) == 4
    assert "resume --pipeline-id TST_2020-06-30_p1" in capsys.readouterr().out
    answers = iter(["r", "too small to matter"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    assert cli.main(["resume", "--pipeline-id", "TST_2020-06-30_p1"]) == 0
    assert "named no shock" in capsys.readouterr().out


def test_a_missing_key_exits_2_before_anything_runs(wired, monkeypatch, capsys):
    monkeypatch.delenv("WARREN_ANTHROPIC_API_KEY")
    assert cli.main(ARGS) == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err
    assert wired.conn.execute("SELECT COUNT(*) FROM pipeline_runs").fetchone()[0] == 0
    assert wired.client.requests == []


def test_a_bad_date_exits_2(wired, capsys):
    with pytest.raises(SystemExit) as exit_:
        cli.main(["run", "--ticker", "TST", "--as-of", "jun.30.2020"])
    assert exit_.value.code == 2
    err = capsys.readouterr().err
    assert "error: argument --as-of: expected YYYY-MM-DD, got 'jun.30.2020'" in err
    assert wired.conn.execute("SELECT COUNT(*) FROM pipeline_runs").fetchone()[0] == 0


@pytest.mark.parametrize("bad", ["2020-13-01", "20200630", "2020-W26-2", ""])
def test_other_forms_and_impossible_days_are_refused_too(wired, bad, capsys):
    with pytest.raises(SystemExit) as exit_:
        cli.main(["run", "--ticker", "TST", "--as-of", bad])
    assert exit_.value.code == 2
    assert f"expected YYYY-MM-DD, got {bad!r}" in capsys.readouterr().err


def test_run_without_a_date_takes_the_last_day_ended_in_new_york(wired, capsys):
    # the world's clock is 2026-11-01 20:00 UTC; offline, the old download stops the run early
    assert cli.main(["run", "--ticker", "TST", "--offline", "--seed", "7"]) == 1
    out = capsys.readouterr().out
    assert "as of 2026-10-31 (the latest day that has ended in New York)" in out
    row = wired.conn.execute("SELECT pipeline_id, as_of FROM pipeline_runs").fetchone()
    assert tuple(row) == ("TST_2026-10-31_p1", "2026-10-31")
    assert "no EDGAR download from after 2026-10-31" in out


# the headline rule version (backlog #892; the rest in tests/orchestration/test_pinned_rule.py)


def test_run_takes_the_rule_version(wired, capsys):
    assert cli.main([*ARGS, "--headline-rule", "1"]) == 0
    conn = wired.conn
    (params,) = [json.loads(r[0]) for r in conn.execute("SELECT params_json FROM event_runs")]
    v1 = load_headline_rule(conn, load_aliases(conn), version=1).sha256
    assert params["headlines_sha256"] == v1


def test_run_grid_passes_the_version_to_cases_that_start_fresh(wired, monkeypatch, capsys):
    seen = {}

    def fake_start(deps, folders, ticker, as_of, **kwargs):
        seen["start"] = kwargs["headline_rule"]
        raise SystemExit(0)

    def fake_run_grid(conn, cases, max_usd, start, resume, since=None):
        start("TST", AS_OF, 7, 1000)

    monkeypatch.setattr(cli.graph, "start", fake_start)
    monkeypatch.setattr(grid_run, "run_grid", fake_run_grid)
    with pytest.raises(SystemExit):
        cli.main(["run-grid", "--max-usd", "1", "--headline-rule", "1"])
    assert seen == {"start": 1}


def test_reproduce_names_a_proposal_set_no_longer_stored(wired):
    # backlog #907: a state naming a set that is gone fails naming it, not with a TypeError
    from shared_kernel.database import MissingRow

    assert cli.main(ARGS) == 0
    conn = wired.conn
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")  # only a hand edit can remove a referenced set
    conn.execute("DELETE FROM proposal_sets")
    conn.commit()
    conn.execute("PRAGMA foreign_keys = ON")
    with pytest.raises(MissingRow, match=r"^no proposal set \d+$"):
        cli.main(["reproduce", "--pipeline-id", "TST_2020-06-30_p1"])
