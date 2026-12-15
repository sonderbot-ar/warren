"""The news grouping check: who is drawn, how a draw is kept, and how it is scored (#859)."""

from datetime import UTC, date, datetime, timedelta

import pytest

from domains.llm import cluster_check as cc
from domains.news import cluster, matching, store
from domains.news.cluster import Item
from domains.news.gdelt import ArticleRecord
from tests.news.test_store import MSFT, NOW

T0 = datetime(2022, 6, 2, 14, tzinfo=UTC)
AS_OF = date(2022, 6, 2)
THEMES = frozenset({"ECON_CURRENCY", "ECON_EARNINGSREPORT", "ECON_FOREIGNINVEST", "FX_RATE"})


def add(conn, n, title, seen_at, source, aliases):
    url, file_url = f"https://{source}/{n}", f"f{n}"
    conn.execute(
        "INSERT OR IGNORE INTO news_files (file_url, file_ts, status, aliases_sha256, fetched_at) "
        "VALUES (?, ?, 'ok', ?, ?)",
        (file_url, store.iso(seen_at), aliases.sha256, store.iso(NOW)),
    )
    record = ArticleRecord(url, source, seen_at, title, False, -1.0, ("ECON_CURRENCY",),
                           ("microsoft",), file_url)  # fmt: skip
    store.store_records(conn, [record], aliases)
    conn.commit()


@pytest.fixture
def stored(conn):
    """Four stories for Microsoft: a forecast cut (3 outlets), a data centre (2 outlets, 3 hours
    later), an annual meeting five days earlier (2 outlets) and one outlet's lone story."""
    aliases = matching.load_aliases(conn)
    stories = [
        (1, "Microsoft cuts revenue forecast on dollar", T0, "a.com"),
        (2, "Microsoft cuts revenue forecast on dollar", T0 + timedelta(hours=1), "b.com"),
        (3, "Microsoft cuts revenue forecast on dollar", T0 + timedelta(hours=2), "c.com"),
        (4, "Microsoft opens Poland data centre", T0 + timedelta(hours=3), "a.com"),
        (5, "Microsoft opens Poland data centre", T0 + timedelta(hours=4), "d.com"),
        (6, "Microsoft annual meeting votes", T0 - timedelta(days=5), "a.com"),
        (7, "Microsoft annual meeting votes", T0 - timedelta(days=5, hours=-1), "b.com"),
        (8, "Microsoft hires chef", T0 + timedelta(hours=5), "e.com"),
    ]
    for n, title, seen, source in stories:
        add(conn, n, title, seen, source, aliases)
    cluster.run_events(conn, MSFT, AS_OF, aliases)
    return aliases


def item(n, title, hours=0.0, source=None, themes=THEMES):
    return Item(f"a{n:03d}", "f", source or f"o{n}.com", T0 + timedelta(hours=hours), title, -1.0,
                frozenset(themes))  # fmt: skip


# -- the population ----------------------------------------------------------------------------


def test_merge_rows_are_every_joined_article_of_a_chosen_event(conn, stored):
    rows, counts = cc.population(conn, stored, None)
    assert counts == {"runs used": 1}
    merges = [r for r in rows if r.kind == "merge"]
    # forecast: 2 joined, data centre: 1, annual meeting: 1; the lone story gives none
    assert len(merges) == 4
    assert all(r.stratum == "shown" and r.era == "titles" and r.ticker == "MSFT" for r in merges)
    assert not any("chef" in r.headlines_a + r.headlines_b for r in rows)
    forecast = [r for r in merges if "forecast" in r.headlines_a]
    assert len(forecast) == 2
    # the article beside the event's other first headlines, never itself
    assert all(r.headlines_b.count("forecast") == 2 for r in forecast)
    assert forecast[0].headlines_a.startswith("2022-06-02 | ")


def test_split_rows_are_chosen_events_within_48_hours(conn, stored):
    rows, _ = cc.population(conn, stored, None)
    [split] = [r for r in rows if r.kind == "split"]  # the meeting is five days earlier
    assert {"forecast" in split.headlines_a, "Poland" in split.headlines_a} == {True, False}
    assert len(split.event_keys) == 2 and split.key == "|".join(split.event_keys)


def test_a_row_seen_in_two_runs_is_kept_once_by_the_earlier_run(conn, stored):
    first, _ = cc.population(conn, stored, None)
    cluster.run_events(conn, MSFT, AS_OF + timedelta(days=1), stored)
    rows, counts = cc.population(conn, stored, None)
    assert counts == {"runs used": 2}
    assert sorted(r.key for r in rows) == sorted(r.key for r in first)
    assert {r.as_of for r in rows} == {AS_OF.isoformat()}


def test_a_run_on_other_parameters_or_a_changed_input_is_skipped_and_counted(conn, stored):
    cluster.run_events(conn, MSFT, AS_OF, stored, params=cluster.PARAMS | {"window_hours": 24})
    _, counts = cc.population(conn, stored, None)
    assert counts == {"runs used": 1, "skipped: other parameters": 1}
    add(conn, 9, "Microsoft cuts forecast", T0 - timedelta(hours=1), "f.com", stored)
    _, counts = cc.population(conn, stored, None)
    assert counts["skipped: input changed"] == 1 and "runs used" not in counts


def test_a_run_whose_events_differ_from_the_stored_ones_is_skipped(conn, stored):
    conn.execute("UPDATE events SET article_count = article_count + 1")
    _, counts = cc.population(conn, stored, None)
    assert counts == {"skipped: events changed": 1}


def test_era_follows_the_first_sighting():
    early = datetime(2019, 9, 30, 23, tzinfo=UTC)
    assert cc._era(early) == "url_words"
    assert cc._era(cc.URL_WORDS_BEFORE) == "titles"


def test_strata_are_themed_then_shown_then_rest():
    title = "Microsoft cuts revenue forecast dollar currency hit"
    items = [item(n, title, hours=n / 100) for n in range(1, 31)]
    items.append(item(31, "Dollar strength hits forecast for software earnings", hours=1))
    [event] = cluster.cluster(items, frozenset({"microsoft"}))
    assert event.joined_by_themes == 1
    run = {"event_run_id": "r1"}
    cuts = cc.cut_events([event], datetime.max.replace(tzinfo=UTC))
    rows = cc.run_rows(MSFT, "MSFT", run, cuts, AS_OF)
    strata = {r.key.split("|")[1]: r.stratum for r in rows}
    assert len(strata) == 30 and strata["a031"] == "themed"
    assert sum(s == "shown" for s in strata.values()) == 24  # 25 shown, less the first
    assert sum(s == "rest" for s in strata.values()) == 5


def test_an_event_cut_at_a_date_keeps_only_what_was_known():
    items = [item(n, "Microsoft cuts revenue forecast", hours=n) for n in range(1, 6)]
    [event] = cluster.cluster(items, frozenset({"microsoft"}))
    assert [c.n for c in cc.cut_events([event], T0 + timedelta(hours=3))] == [2]
    assert cc.cut_events([event], T0) == []


# -- the draw ----------------------------------------------------------------------------------


def row(kind, n, ticker="MSFT", stratum=None, era="titles", event=None):
    stratum = stratum or ("events" if kind == "split" else "shown")
    return cc.Row(kind, stratum, era, ticker, "2022-06-02", "r", f"k{n:04d}",
                  (event or f"e{n}",), "a", "b")  # fmt: skip


def test_a_draw_takes_each_cell_by_seed_and_marks_two_fifths_for_the_second_labeller():
    pool = [row("merge", n, event=f"e{n % 7}") for n in range(40)]
    pool += [row("split", n) for n in range(5)]
    pool += [row("merge", 100 + n, stratum="rest", era="url_words", ticker="AAPL")
             for n in range(30)]  # fmt: skip
    rows, cells = cc.draw(pool, seed=1)
    assert len(rows) == 15 + 5 + 10
    assert cc.draw(pool, seed=1) == (rows, cells)
    assert cc.draw(pool, seed=2)[0] != rows
    by = {(c["kind"], c["stratum"], c["era"], c["ticker"]): c for c in cells}
    assert by[("merge", "shown", "titles", "MSFT")]["pool"] == 40
    assert by[("merge", "shown", "titles", "MSFT")]["distinct_events"] == 7
    assert by[("merge", "any", "url_words", "ALL")]["pool"] == 30
    second = [r for r in rows if r["kind"] == "merge" and r["era"] == "titles"]
    assert sum(r["second_label"] == "" for r in second) == round(0.4 * 15)


def test_a_new_draw_leaves_out_rows_already_drawn():
    pool = [row("split", n) for n in range(30)]
    first, _ = cc.draw(pool, seed=1)
    taken = frozenset(("split", r["key"]) for r in first)
    again, _ = cc.draw(pool, seed=2, skip=taken)
    assert len(again) == 10 and not {r["key"] for r in again} & {r["key"] for r in first}


def test_a_draw_is_added_and_its_seed_is_never_reused(tmp_path):
    sample, pool = tmp_path / "s.csv", tmp_path / "p.csv"
    rows, cells = cc.draw([row("split", n) for n in range(3)], seed=5)
    cc.append_draw(rows, cells, sample, pool)
    with pytest.raises(ValueError, match="already"):
        cc.append_draw(rows, cells, sample, pool)
    assert len(cc.read_csv(sample)) == 3 and len(cc.read_csv(pool)) == 1
    assert cc.drawn(sample) == {("split", r["key"]) for r in rows}


# -- scoring -----------------------------------------------------------------------------------


def labelled(kind, labels, second=None, stratum=None, ticker="MSFT", era="titles"):
    second = second or ["-"] * len(labels)
    stratum = stratum or ("events" if kind == "split" else "shown")
    return [{"draw": "5", "kind": kind, "stratum": stratum, "era": era, "ticker": ticker,
             "key": f"k{n}", "label": a, "second_label": b}
            for n, (a, b) in enumerate(zip(labels, second, strict=True))]  # fmt: skip


def test_the_error_is_a_different_story_in_a_merge_and_the_same_story_in_a_split():
    merge = cc.rate(labelled("merge", ["same"] * 8 + ["different"] * 2 + ["unclear"]))
    assert (merge["n"], merge["errors"], merge["unclear"]) == (10, 2, 1)
    assert merge["rate"] == pytest.approx(0.2)
    assert merge["low"] == pytest.approx(0.0567, abs=1e-4)  # Wilson, 2 of 10
    split = cc.rate(labelled("split", ["same"] + ["different"] * 3))
    assert split["errors"] == 1 and split["rate"] == pytest.approx(0.25)


def test_a_rate_refuses_unlabelled_rows_and_mixed_kinds():
    with pytest.raises(ValueError, match="unlabelled"):
        cc.rate(labelled("merge", ["same", ""]))
    with pytest.raises(ValueError, match="one kind"):
        cc.rate(labelled("merge", ["same"]) + labelled("split", ["same"]))


def test_the_pooled_rate_is_weighted_by_each_cells_pool():
    assert cc.weighted([(0.1, 900), (0.5, 100)]) == pytest.approx(0.14)
    assert cc.weighted([(None, 100), (0.2, 50)]) == pytest.approx(0.2)
    assert cc.weighted([]) is None


def test_agreement_gives_kappa_only_on_ten_shared_rows_and_pabak_always():
    rows = labelled("merge", ["same"] * 9, ["same"] * 8 + ["different"])
    a = cc.agreement(rows)
    assert a["shared"] == 9 and a["kappa"] is None
    assert a["pabak"] == pytest.approx(2 * 8 / 9 - 1)
    rows = labelled("merge", ["same"] * 9 + ["different"], ["same"] * 8 + ["different"] * 2)
    a = cc.agreement(rows)
    assert a["kappa"] is not None and a["agree"] == pytest.approx(0.9)
    assert a["prevalence"] == pytest.approx(17 / 20)


def test_the_report_scores_a_labelled_draw_and_holds_an_unfinished_one(tmp_path):
    sample, pool = tmp_path / "s.csv", tmp_path / "p.csv"
    rows, cells = cc.draw([row("split", n) for n in range(4)], seed=5)
    for r, lab in zip(rows, ["same", "different", "different", "unclear"], strict=True):
        r["label"] = lab
    cc.append_draw(rows, cells, sample, pool)
    rows2, cells2 = cc.draw([row("merge", n) for n in range(4)], seed=6)
    cc.append_draw(rows2, cells2, sample, pool)
    text = cc.write_report(tmp_path / "r.md", sample, pool).read_text()
    assert "| split | events | titles | MSFT | 4 | 4 | 3 | 1 | 33% |" in text
    assert "Not fully labelled yet (0 of 4 rows)" in text


def test_the_report_gives_the_theme_branch_share_per_company(tmp_path):
    sample, pool = tmp_path / "s.csv", tmp_path / "p.csv"
    rows, cells = cc.draw(
        [row("merge", n) for n in range(3)] + [row("merge", 9, stratum="themed")], seed=7
    )
    for r in rows:
        r["label"] = "same"
    cc.append_draw(rows, cells, sample, pool)
    text = cc.write_report(tmp_path / "r.md", sample, pool).read_text()
    assert "Theme-branch joins, titles era: 1 of 4" in text
    assert "- MSFT: 1 of 4 (25%)" in text


def test_the_committed_draw_is_labelled_and_reads_as_the_design_doc_says():
    rows = [r for r in cc.read_csv(cc.SAMPLE_PATH) if r["draw"] == "20261214"]
    assert len(rows) == 460 and all(r["label"] in cc.LABELS for r in rows)
    assert sum(r["second_label"] in cc.LABELS for r in rows) == 184
    titles = [r for r in rows if r["era"] == "titles"]
    merge = cc.rate([r for r in titles if r["kind"] == "merge"])
    split = cc.rate([r for r in titles if r["kind"] == "split"])
    assert (merge["n"], merge["errors"]) == (280, 19)
    assert (split["n"], split["errors"]) == (160, 26)
    assert split["low"] > 0.10  # the retune trigger fixed before the draw fires for splits


# -- what a headline rule change does (backlog #867) --------------------------------------------


def test_rule_effect_counts_notice_events_that_leave_and_stories_that_take_their_slot(conn):
    """Under version 1 two holdings notices from two outlets make a chosen event; version 2 drops
    both, so the event leaves and nothing replaces it (no other story has two sources)."""
    aliases = matching.load_aliases(conn)
    v1 = matching.load_headline_rule(conn, aliases, version=1)
    v2 = matching.load_headline_rule(conn, aliases)
    for n, title, hours, source in [
        (1, "Microsoft cuts revenue forecast on dollar", 0, "a.com"),
        (2, "Microsoft cuts revenue forecast on dollar", 1, "b.com"),
        (3, "Fund Sells 99 Shares of Microsoft Co. (NASDAQ:MSFT)", 2, "c.com"),
        (4, "Bank Sells 42 Shares of Microsoft Co. (NASDAQ:MSFT)", 3, "d.com"),
        (5, "Microsoft hires chef", 4, "e.com"),
    ]:
        add(conn, n, title, T0 + timedelta(hours=hours), source, aliases)
    cluster.run_events(conn, MSFT, AS_OF, aliases, rule=v1)
    cluster.run_events(conn, MSFT, AS_OF, aliases, rule=v2)  # not a version 1 run: not read
    [(ticker, c)] = cc.rule_effect(conn, aliases, v1, v2).items()
    assert ticker == "MSFT"
    assert c == {"runs": 1, "chosen_old": 2, "chosen_new": 1, "articles_old": 4,
                 "articles_dropped": 2, "events_mostly_dropped": 1, "runs_changed": 1,
                 "events_new": 0}  # fmt: skip
    same = cc.rule_effect(conn, aliases, v1, v1)["MSFT"]
    assert +same == {"runs": 1, "chosen_old": 2, "chosen_new": 2, "articles_old": 4}


def test_the_commands_default_to_the_current_rule_version():
    from domains.llm.__main__ import build_parser

    p = build_parser()
    effect = p.parse_args(["rule-effect", "--old-version", "1"])
    assert (effect.old, effect.new) == (1, matching.HEADLINE_RULE_VERSION)
    assert p.parse_args(["cluster-sample", "--seed", "1"]).rule_version == 2
    assert p.parse_args(["cluster-sample", "--seed", "1", "--rule-version", "1"]).rule_version == 1
    with pytest.raises(SystemExit):
        p.parse_args(["rule-effect", "--old-version", "3"])
