"""The LLM command line end to end with recorded answers, the dry run and the report (Step 7)."""

from domains.llm import __main__ as cli
from tests.llm.test_extract import story


def test_classify_then_report_end_to_end(conn, wired, tmp_path, capsys):
    story(conn)
    assert cli.main(["classify", "--case", "MSFT_2022-06-02"]) == 0
    assert "MSFT_2022-06-02  named 1  masked 1" in capsys.readouterr().out
    assert len(wired.requests) == 2
    assert cli.main(["report"]) == 0
    text = (tmp_path / "reports" / "llm" / "llm_report.md").read_text()
    assert "| MSFT_2022-06-02 | masked | 1 (1) | 1 / 0 |" in text
    assert "same type: 1" in text and "does not remove it" in text
    assert "| extract_events | claude-haiku-5-5 | v4 | 2 | 2 / 0 / 0 |" in text


def test_dry_run_calls_nothing_counts_calls_and_leaves_the_database(conn, wired,
                                                                    capsys):  # fmt: skip
    story(conn)
    assert cli.main(["classify", "--case", "MSFT_2022-06-02", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "claude-haiku-5-5: 2 calls" in out
    assert wired.requests == []
    assert conn.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM event_classifications").fetchone()[0] == 0


def test_a_missing_key_stops_before_any_call(conn, wired, monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.delenv("WARREN_ANTHROPIC_API_KEY", raising=False)
    assert cli.main(["classify", "--case", "MSFT_2022-06-02"]) == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err and wired.requests == []


def test_a_spent_budget_stops_cleanly(conn, wired, capsys):
    story(conn)
    story(conn, first=10, count=3, hours=100)  # a second event, days later
    code = cli.main(["classify", "--case", "MSFT_2022-06-02", "--max-tokens-total", "100"])
    assert code == 3 and "Run the same command again" in capsys.readouterr().out
    assert len(wired.requests) == 1
