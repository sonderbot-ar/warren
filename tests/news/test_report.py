"""Precision with intervals, labeller agreement, coverage and the CLI end to end (M5 Step 4)."""

import hashlib
import json
from datetime import UTC, date, datetime, timedelta

import pytest

from domains.news import __main__ as cli
from domains.news import gdelt, report
from shared_kernel.database import apply_migrations, get_db_connection
from tests.news.conftest import COMPANIES
from tests.news.test_store import gkg_file, gkg_line


def test_wilson_interval_matches_published_values():
    # Brown, Cai & DasGupta (2001): 20 of 25 gives about 0.609–0.911
    low, high = report.wilson(20, 25)
    assert low == pytest.approx(0.6087, abs=1e-3) and high == pytest.approx(0.9114, abs=1e-3)
    assert report.wilson(0, 0) == (0.0, 1.0)


def test_cohen_kappa():
    assert report.cohen_kappa(["about"] * 4, ["about"] * 4) == 1.0
    # observed 0.5, chance 0.5: no agreement beyond chance
    assert (
        report.cohen_kappa(["about", "not", "about", "not"], ["about", "about", "not", "not"]) == 0
    )  # noqa: E501
    with pytest.raises(ValueError):
        report.cohen_kappa([], [])


def pool(n: int, ticker="MSFT", method="org_exact") -> list[dict]:
    return [{"ticker": ticker, "method": method, "article_id": f"a{i:03d}", "seen_at": "t",
             "url": f"https://x.com/{i}", "title": f"title {i}"} for i in range(n)]  # fmt: skip


def test_a_draw_is_seeded_capped_and_marks_a_second_labeller_share():
    rows = report.draw(pool(80) + pool(10, method="title_alias"), seed=7)
    assert rows == report.draw(pool(80) + pool(10, method="title_alias"), seed=7)
    exact = [r for r in rows if r["method"] == "org_exact"]
    assert len(exact) == 50 and len([r for r in rows if r["method"] == "title_alias"]) == 10
    assert sum(r["second_label"] == "" for r in exact) == 20  # 40% for the second labeller


def test_draws_are_appended_never_replaced(tmp_path):
    path = tmp_path / "sample.csv"
    report.append_draw(report.draw(pool(5), 1), path)
    report.append_draw(report.draw(pool(5), 2), path)
    assert {r["draw"] for r in report.read_sample(path)} == {"1", "2"}
    with pytest.raises(ValueError, match="already"):
        report.append_draw(report.draw(pool(5), 1), path)


def test_precision_per_draw_with_interval_and_kappa():
    rows = [
        {"draw": "7", "ticker": "MSFT", "method": "org_exact", "article_id": str(i),
         "label": "about" if i < 8 else "not", "second_label": "about" if i < 2 else "-"}
        for i in range(10)
    ]  # fmt: skip
    [p] = report.precision(rows)
    assert (p["n"], p["about"], p["precision"], p["passes"]) == (10, 8, 0.8, True)
    assert p["kappa"] == 1.0  # both labellers said `about` on the two shared rows
    rows[0]["label"] = ""
    with pytest.raises(ValueError, match="unlabelled"):
        report.precision(rows)


def test_cli_end_to_end_on_fixtures(tmp_path, monkeypatch, db_path, capsys):
    monkeypatch.setattr("shared_kernel.database.DB_PATH", db_path)
    monkeypatch.setattr(report, "SAMPLE_PATH", tmp_path / "sample.csv")
    monkeypatch.setattr(cli, "REPORTS_DIR", tmp_path / "reports")

    with get_db_connection(db_path) as conn:
        apply_migrations(conn)
        for cik, ticker, names in COMPANIES:
            conn.execute(
                "INSERT INTO companies (cik, ticker, name, aliases_json) VALUES (?, ?, ?, ?)",
                (cik, ticker, names[0], json.dumps(names)),
            )
        conn.commit()
    slot = datetime(2022, 6, 2, 15, tzinfo=UTC)
    url = f"http://data.gdeltproject.org/gdeltv2/{slot:%Y%m%d%H%M%S}.gkg.csv.zip"
    entry, content = gkg_file(url, [
        gkg_line(f"https://news{i}.com/msft", ["microsoft"], "Microsoft cuts revenue forecast")
        for i in range(3)
    ])  # fmt: skip
    master = f"{entry.size} {entry.md5} {url}\n".encode()
    monkeypatch.setattr(
        gdelt, "http_download", lambda u: master if u == gdelt.MASTER_LIST_URL else content
    )  # noqa: E501

    assert cli.main(["ingest", "--case", "MSFT_2022-06-02"]) == 0
    assert cli.main(["events", "--case", "MSFT_2022-06-02"]) == 0
    with get_db_connection(db_path) as conn:
        [run] = [r[0] for r in conn.execute("SELECT event_run_id FROM event_runs")]
        counts = conn.execute("SELECT article_count, source_count FROM events").fetchone()
        assert tuple(counts) == (3, 1)  # three URLs, one source domain in the fixture
        cov = report.coverage(conn, date(2022, 6, 2))
    assert (cov["expected"], cov["ok"], cov["missing"]) == (672, 1, 671)
    assert (cov["sightings"], cov["url_titles"]) == (3, 0)  # the fixture rows carry page titles
    assert cli.main(["rebuild-events", run]) == 0
    assert cli.main(["rebuild-events", "--all"]) == 0  # every stored run (backlog #866)
    assert cli.main(["rebuild-events"]) == 2 and cli.main(["rebuild-events", run, "--all"]) == 2
    assert cli.main(["sample", "--seed", "7"]) == 0
    assert len(report.read_sample()) == 3
    assert cli.main(["sample", "--seed", "8"]) == 0  # a new draw never repeats an article
    assert len(report.read_sample()) == 3
    assert cli.main(["report", "--case", "MSFT_2022-06-02"]) == 0
    text = (tmp_path / "reports" / "news" / "news_report.md").read_text()
    assert "| MSFT_2022-06-02 | 1 | 1 | 3 | 3 |" in text
    assert "| 3 | 0 |" in text  # sightings and how many headlines came from URL words
    assert "Draw 7 is not fully labelled yet (0 of 3 rows)." in text
    assert "| MSFT_2022-06-02 | 3 | 3 | 100% | 0 |" in text  # the headline rule per window
    with get_db_connection(db_path) as conn:  # a file downloaded again after the run
        conn.execute("UPDATE news_files SET fetched_at = '2099-01-01T00:00:00Z'")
        conn.commit()
    assert cli.main(["rebuild-events", "--all"]) == 1
    assert "0 of 1 event runs rebuilt: same events; 1 differ" in capsys.readouterr().out


def test_coverage_counts_a_fetch_error_apart_from_a_missing_slot(db_path, tmp_path):
    import requests

    from domains.news import matching, store
    from domains.news.gdelt import MasterEntry

    with get_db_connection(db_path) as conn:
        apply_migrations(conn)
        conn.execute(
            "INSERT INTO companies (cik, ticker, name, aliases_json) "
            "VALUES ('0000789019', 'MSFT', 'MICROSOFT CORP', '[\"MICROSOFT CORP\"]')"
        )
        conn.commit()
        empty = tmp_path / "aliases.csv"
        empty.write_text("ticker,alias,kind,from,note\n")
        aliases = matching.load_aliases(conn, empty)
        slot = datetime(2022, 6, 2, 15, tzinfo=UTC)
        url = f"http://data.gdeltproject.org/gdeltv2/{slot:%Y%m%d%H%M%S}.gkg.csv.zip"

        def offline(_):
            raise requests.ConnectionError("offline")

        now = lambda: datetime(2026, 10, 30, tzinfo=UTC)  # noqa: E731
        store.ingest_file(conn, MasterEntry(url, 1, "0" * 32), aliases, offline, now)
        store.record_missing_slot(conn, slot + timedelta(minutes=15), aliases, now())
        # backlog #879: a file that passes its MD5 but won't unpack has its own column
        later = slot + timedelta(minutes=30)
        broken = f"http://data.gdeltproject.org/gdeltv2/{later:%Y%m%d%H%M%S}.gkg.csv.zip"
        md5 = hashlib.md5(b"not a zip").hexdigest()  # noqa: S324
        store.ingest_file(conn, MasterEntry(broken, 9, md5), aliases, lambda _: b"not a zip", now)
        cov = report.coverage(conn, date(2022, 6, 2))
        counts = (cov["ok"], cov["missing"], cov["fetch_error"], cov["bad_zip"], cov["share"])
        assert counts == (0, 1, 1, 1, 0.0)
        path = report.write_report(conn, [("MSFT", date(2022, 6, 2))], tmp_path / "r.md")
    text = path.read_text()
    assert "| Missing | Fetch errors | Bad MD5 | Bad zip | Share |" in text
    assert "| MSFT_2022-06-02 | 672 | 0 | 1 | 1 | 0 | 1 | 0.0% ⚠ |" in text
    assert "Bad zip: it matches, but GDELT's file can't be unpacked." in text


def test_rematch_prints_a_file_it_could_not_read_again(tmp_path, monkeypatch, db_path, capsys):
    # backlog #879 review: rematch said "N files matched again" even when a file kept its old rows
    from domains.news import matching

    monkeypatch.setattr("shared_kernel.database.DB_PATH", db_path)
    with get_db_connection(db_path) as conn:
        apply_migrations(conn)
        for cik, ticker, names in COMPANIES:
            conn.execute(
                "INSERT INTO companies (cik, ticker, name, aliases_json) VALUES (?, ?, ?, ?)",
                (cik, ticker, names[0], json.dumps(names)),
            )
        conn.commit()
    slot = datetime(2022, 6, 2, 15, tzinfo=UTC)
    url = f"http://data.gdeltproject.org/gdeltv2/{slot:%Y%m%d%H%M%S}.gkg.csv.zip"
    entry, content = gkg_file(url, [gkg_line("https://a.com/msft", ["microsoft"], "t")])
    files = {"master": f"{entry.size} {entry.md5} {url}\n".encode(), url: content}
    monkeypatch.setattr(
        gdelt, "http_download", lambda u: files["master" if u == gdelt.MASTER_LIST_URL else u]
    )
    assert cli.main(["ingest", "--case", "MSFT_2022-06-02"]) == 0
    assert "'ok': 1" in capsys.readouterr().out

    wider = tmp_path / "aliases.csv"
    wider.write_text(matching.ALIASES_PATH.read_text() + "MSFT,contoso,subsidiary,,made up\n")
    monkeypatch.setattr(cli, "load_aliases", lambda conn: matching.load_aliases(conn, wider))
    broken = b"not a zip"  # GDELT now serves a broken file whose MD5 matches its list
    files["master"] = f"{len(broken)} {hashlib.md5(broken).hexdigest()} {url}\n".encode()  # noqa: S324
    files[url] = broken
    assert cli.main(["rematch"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("1 stale files read again: ") and "'bad_zip': 1" in out
    assert "'ok': 0" in out


def test_rematch_reads_a_stale_file_the_master_list_no_longer_names(
    tmp_path, monkeypatch, db_path, capsys
):
    # backlog #877: `master[url]` raised KeyError and stopped every other stale file
    from domains.news import matching

    monkeypatch.setattr("shared_kernel.database.DB_PATH", db_path)
    with get_db_connection(db_path) as conn:
        apply_migrations(conn)
        for cik, ticker, names in COMPANIES:
            conn.execute(
                "INSERT INTO companies (cik, ticker, name, aliases_json) VALUES (?, ?, ?, ?)",
                (cik, ticker, names[0], json.dumps(names)),
            )
        conn.commit()
    slot = datetime(2022, 6, 2, 15, tzinfo=UTC)
    urls = [
        f"http://data.gdeltproject.org/gdeltv2/{slot + timedelta(minutes=m):%Y%m%d%H%M%S}"
        ".gkg.csv.zip"
        for m in (0, 15)
    ]
    files, master = {}, ""
    for n, url in enumerate(urls):
        lines = [
            gkg_line(f"https://a.com/{n}", ["microsoft"], "t"),
            gkg_line(f"https://b.com/{n}", ["contoso"], "u"),
        ]
        entry, content = gkg_file(url, lines)
        files[url] = content
        master += f"{entry.size} {entry.md5} {url}\n"
    files["master"] = master.encode()
    monkeypatch.setattr(
        gdelt, "http_download", lambda u: files["master" if u == gdelt.MASTER_LIST_URL else u]
    )
    assert cli.main(["ingest", "--case", "MSFT_2022-06-02"]) == 0
    assert "'ok': 2" in capsys.readouterr().out

    wider = tmp_path / "aliases.csv"
    wider.write_text(matching.ALIASES_PATH.read_text() + "MSFT,contoso,subsidiary,,made up\n")
    monkeypatch.setattr(cli, "load_aliases", lambda conn: matching.load_aliases(conn, wider))
    files["master"] = master.splitlines(keepends=True)[1].encode()  # GDELT drops the first slot
    assert cli.main(["rematch"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("2 stale files read again: ") and "'ok': 2" in out
    with get_db_connection(db_path) as conn:
        kept = conn.execute("SELECT COUNT(*) FROM article_companies").fetchone()[0]
    assert kept == 4


def test_rematch_names_a_stale_file_it_has_no_checksum_for(monkeypatch, capsys):
    # PR #895 gatekeeper: no such row exists today (every ok row has an MD5), but none is
    # skipped in silence
    from contextlib import nullcontext

    url = "http://data.gdeltproject.org/gdeltv2/20220602150000.gkg.csv.zip"
    monkeypatch.setattr(cli, "_master", lambda: {})
    monkeypatch.setattr(cli, "get_db_connection", lambda: nullcontext(object()))
    monkeypatch.setattr(cli, "apply_migrations", lambda conn: None)
    monkeypatch.setattr(cli, "load_aliases", lambda conn: None)
    monkeypatch.setattr(cli.store, "stale_files", lambda conn, aliases: [url])
    monkeypatch.setattr(cli.store, "stored_entry", lambda conn, u: None)
    assert cli.main(["rematch"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("1 stale files read again: ") and "'ok': 0" in out
    assert f"1 not read, no stored checksum: {url}" in out
