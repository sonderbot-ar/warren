"""revenue-parts fetch --since is a month from 2009, checked in the parser (backlogs #741, #744)."""

from contextlib import nullcontext

import pytest

import domains.fundamentals.__main__ as cli


def _no_db(*args, **kwargs):
    raise AssertionError("the database was opened for a refused month")


@pytest.mark.parametrize("bad", ["2018-3", "2018", "2018-13", "2018-03-01", ""])
def test_a_mistyped_month_is_one_usage_error(bad, monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_db_connection", _no_db)
    monkeypatch.setattr(cli.fsn_client, "http_downloader", _no_db)
    with pytest.raises(SystemExit) as exit_:
        cli.main(["revenue-parts", "fetch", "--since", bad])
    assert exit_.value.code == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("usage: ")
    assert f"error: argument --since: expected YYYY-MM, got {bad!r}" in err
    assert "Traceback" not in err


@pytest.mark.parametrize("early", ["0001-01", "0018-03", "2008-12"])
def test_a_month_before_the_notes_data_sets_is_one_usage_error(early, monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_db_connection", _no_db)
    monkeypatch.setattr(cli.fsn_client, "http_downloader", _no_db)
    with pytest.raises(SystemExit) as exit_:
        cli.main(["revenue-parts", "fetch", "--since", early])
    assert exit_.value.code == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("usage: ")
    assert (
        f"error: argument --since: {early!r} is before 2009-01: "
        "the SEC's notes data sets start in 2009"
    ) in err


class _Filtered:
    def meta(self):
        return {"rows": {"sub": 0, "num": 0}}


@pytest.mark.parametrize(
    ("argv", "expected"),
    [([], ["2018q1_notes", "2018q2_notes", "2019_01_notes"]),
     (["--since", "2018-06"], ["2018q2_notes", "2019_01_notes"]),
     (["--since", "2019-01"], ["2019_01_notes"]),
     (["--since", "2009-01"], ["2017q4_notes", "2018q1_notes", "2018q2_notes", "2019_01_notes"])],
)  # fmt: skip
def test_the_month_keeps_the_files_that_end_on_or_after_it(argv, expected, monkeypatch):
    fetched = []
    monkeypatch.setattr(cli, "get_db_connection", lambda: nullcontext(None))
    monkeypatch.setattr(cli, "apply_migrations", lambda conn: None)
    monkeypatch.setattr(cli, "_fsn_ciks", lambda conn: [320193])
    monkeypatch.setattr(cli.fsn_client, "http_downloader", lambda: None)
    monkeypatch.setattr(
        cli.fsn_client,
        "list_files",
        lambda download: ["2017q4_notes", "2018q1_notes", "2018q2_notes", "2019_01_notes"],
    )
    monkeypatch.setattr(
        cli.fsn_client,
        "fetch_file",
        lambda name, ciks, tags, download, refresh: fetched.append(name) or _Filtered(),
    )
    monkeypatch.setattr(cli, "load_file", lambda conn, filtered: 0)
    cli.main(["revenue-parts", "fetch", *argv])
    assert fetched == expected
