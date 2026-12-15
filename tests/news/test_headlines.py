"""The headline rule: which matched articles feed events (M5 Step 6). Headlines are real ones
from draw 20261030 and the design review."""

import hashlib
import json
from datetime import UTC, date, datetime

import pytest

from domains.news import cluster, matching, report
from domains.news.matching import AliasError, about_headline
from tests.news.test_cluster import add
from tests.news.test_store import AAPL, KO, MSFT, WMT

PG, JNJ, CAT = "0000080424", "0000200406", "0000018230"
DAY = date(2022, 6, 2)
T0 = datetime(2022, 6, 2, 15, tzinfo=UTC)


@pytest.fixture
def rule(conn):
    return matching.load_headline_rule(conn, matching.load_aliases(conn))


@pytest.mark.parametrize(
    ("cik", "title"),
    [
        (AAPL, "Apple's iPhone sales slow in China"),  # possessive: `apple s`
        (AAPL, "apples new chip plan"),  # URL words: no apostrophe
        (PG, "procter gambles outlook lifts consumer stocks"),
        (PG, "PG raises prices again"),  # short form, for its own company
        (MSFT, "UK watchdog denies it blocked Microsoft deal on orders"),
        (AAPL, "Google, Apple among tech firms facing US probe of small deals"),
        (JNJ, "Judge rules against Johnson & Johnson in talc case"),
    ],
)
def test_headlines_that_name_the_company_pass(rule, cik, title):
    assert about_headline(rule, cik, title, DAY)


@pytest.mark.parametrize(
    ("cik", "title"),
    [
        (CAT, "Caterpillar Inc. (NYSE:CAT) Stock Holdings Trimmed by Renaissance Investment Group"),
        (MSFT, "Stocks Making the Biggest Moves Midday: Microsoft, Nike and more"),
        (WMT, "Best Walmart Early Black Friday Deals for 2022"),
        (MSFT, "Cloud Gaming Market Size 2025: Key Players Microsoft, Sony, Nvidia"),
        (MSFT, "Indiana Jones Game From Bethesda Reportedly Not An Xbox Exclusive"),  # no brands
        (MSFT, "Nasdaq rises as investors weigh rate path"),  # matched by org tag only
        (MSFT, ""),
        (MSFT, None),
    ],
)
def test_boilerplate_and_headlines_without_the_company_fail(rule, cik, title):
    assert not about_headline(rule, cik, title, DAY)


def test_phrases_match_whole_words_only(rule):
    assert about_headline(rule, MSFT, "Microsoft shifts the composition in its board", DAY)
    assert not about_headline(rule, MSFT, "Microsoft position in cloud slips", DAY)
    assert not about_headline(rule, MSFT, "Microsofty gadgets roundup", DAY)  # not a plural


def test_a_short_form_counts_only_for_its_own_company(rule):
    assert about_headline(rule, JNJ, "JNJ wins appeal", DAY)
    assert not about_headline(rule, PG, "JNJ wins appeal", DAY)
    assert not about_headline(rule, JNJ, "PG raises prices", DAY)


def test_a_subsidiary_counts_only_from_its_date(rule):
    title = "Activision Blizzard to cut jobs"
    assert not about_headline(rule, MSFT, title, date(2023, 10, 12))
    assert about_headline(rule, MSFT, title, date(2023, 10, 13))


def test_headline_rows_never_change_the_matching_hash(conn, tmp_path):
    aliases = matching.load_aliases(conn)
    extra = tmp_path / "headlines.csv"
    extra.write_text("ticker,name,note\nMSFT,msft,short form\n")
    base = matching.load_headline_rule(conn, aliases)
    more = matching.load_headline_rule(conn, aliases, extra)
    assert matching.load_aliases(conn).sha256 == aliases.sha256  # `rematch` reads nothing again
    assert more.sha256 != base.sha256
    assert about_headline(more, MSFT, "MSFT beats estimates", DAY)


def test_a_headline_row_for_an_unknown_company_is_refused(conn, tmp_path):
    bad = tmp_path / "headlines.csv"
    bad.write_text("ticker,name,note\nGOOG,goog,\n")
    with pytest.raises(AliasError, match="GOOG"):
        matching.load_headline_rule(conn, matching.load_aliases(conn), bad)


def test_events_read_only_passing_articles_and_matches_stay_stored(conn, rule):
    aliases = matching.load_aliases(conn)
    add(conn, "https://a.com/1", "Microsoft cuts forecast", T0, "f1", aliases)
    add(conn, "https://b.com/2", "Nasdaq slips as yields rise", T0, "f2", aliases)
    before = conn.execute("SELECT COUNT(*) FROM article_companies").fetchone()[0]
    assert len(cluster.items_as_of(conn, MSFT, DAY)) == 2
    [kept] = cluster.items_as_of(conn, MSFT, DAY, rule=rule)
    assert kept.title == "Microsoft cuts forecast"
    run = cluster.run_events(conn, MSFT, DAY, aliases, rule=rule)
    [event] = cluster.stored_events(conn, run)
    assert event["article_count"] == 1
    assert conn.execute("SELECT COUNT(*) FROM article_companies").fetchone()[0] == before
    params = json.loads(
        conn.execute("SELECT params_json FROM event_runs WHERE event_run_id = ?", (run,))
        .fetchone()[0]
    )  # fmt: skip
    assert params["headlines_sha256"] == rule.sha256


def test_rebuild_names_a_changed_or_missing_headline_rule(conn, rule):
    aliases = matching.load_aliases(conn)
    add(conn, "https://a.com/1", "Microsoft cuts forecast", T0, "f1", aliases)
    run = cluster.run_events(conn, MSFT, DAY, aliases, rule=rule)
    assert cluster.rebuild(conn, run, aliases, rule) == []
    other = matching.HeadlineRule(rule.names, rule.excludes, "another rule")
    assert cluster.rebuild(conn, run, aliases, other)[0].startswith("headline rule changed")
    assert cluster.rebuild(conn, run, aliases)[0].startswith("headline rule changed")
    plain = cluster.run_events(conn, MSFT, DAY, aliases)  # without a rule: another run
    assert plain != run and cluster.rebuild(conn, plain, aliases) == []


def test_draw_candidates_keep_passing_articles_mark_dropped_ones_and_skip_earlier_draws(
    conn,
    rule,
):
    aliases = matching.load_aliases(conn)
    add(conn, "https://a.com/1", "Microsoft cuts forecast", T0, "f1", aliases)
    add(conn, "https://b.com/2", "Nasdaq slips as yields rise", T0, "f2", aliases)
    add(conn, "https://c.com/3", "Microsoft unveils new laptop", T0, "f3", aliases)
    windows = [("MSFT", DAY)]
    rows = report.candidates(conn, windows, rule)
    assert sorted((r["title"], r["method"]) for r in rows) == [
        ("Microsoft cuts forecast", "org_exact"),
        ("Microsoft unveils new laptop", "org_exact"),
        ("Nasdaq slips as yields rise", report.DROPPED),
    ]
    first = next(r["article_id"] for r in rows if r["title"] == "Microsoft cuts forecast")
    again = report.candidates(conn, windows, rule, skip=frozenset({first}))
    assert first not in {r["article_id"] for r in again} and len(again) == 2
    assert report.headline_pass(conn, "MSFT", DAY, rule) == {
        "matched": 3,
        "passed": 2,
        "url_words": 0,
    }


def test_agreement_reads_about_against_the_rest_with_raw_agreement():
    def row(label, second):
        return {"draw": "1", "ticker": "MSFT", "method": "org_exact", "label": label,
                "second_label": second}  # fmt: skip

    # not/related disagreements don't count against agreement on `about`
    rows = [row("about", "about")] * 6 + [row("not", "related")] * 4 + [row("related", "-")] * 2
    [p] = report.precision(rows)
    assert (p["shared"], p["agree"], p["kappa_about"]) == (10, 1.0, 1.0)
    assert p["kappa"] < 0.6  # the three-label kappa still sinks, and is still reported
    [small] = report.precision(rows[:9])
    assert small["kappa_about"] is None and small["agree"] == 1.0  # under 10 shared rows


# -- holdings notices: headline rule version 2 (backlog #867) -------------------------------------

XOM = "0000034088"


@pytest.mark.parametrize(
    ("cik", "title"),
    [  # every one from the #859 draw or the population scan in the design doc
        (JNJ, "Sculati Wealth Management LLC Sells 372 Shares of Johnson & Johnson $JNJ"),
        (KO, "Deutsche Bank AG Sells 1,050,455 Shares of The Coca-Cola Company (NYSE:KO)"),
        (PG, "Trellis Advisors LLC Has $504,000 Stake in The Procter & Gamble Company (NYSE:PG)"),
        (CAT, "Intech Investment Management LLC Has $41.66 Million Stake in Caterpillar Inc. $CAT"),
        (CAT, "Caterpillar Inc. (NYSE:CAT) Position Decreased by Swiss National Bank"),
        (CAT, "Caterpillar Inc. (NYSE:CAT) Stake Reduced by CCM Investment Advisers LLC"),
        (CAT, "18,638 Shares in Caterpillar Inc. $CAT Purchased by Caprock Group LLC"),
        (PG, "Everett Harris & Co. CA Cuts Stake in Procter & Gamble Co (NYSE:PG)"),
        (XOM, "Redhawk Wealth Advisors Inc. Buys 5,705 Shares of Exxon Mobil Co. (NYSE:XOM)"),
        (MSFT, "Microsoft Co. (NASDAQ:MSFT) Holdings Lifted by Sandy Spring Bank"),
        # URL words: no punctuation, so the ticker as a word is the listing
        (JNJ, "johnson johnson jnj stake decreased by sumitomo mitsui asset management co ltd"),
        (AAPL, "apple inc nasdaqaapl stake decreased by logan capital management inc"),
        (XOM, "steigerwald gordon koch inc has million stake in exxon mobil co xom"),
        # from the design review (analyst): 13F rank, "lessened", insider (Form 4) notices
        (XOM, "Exxon Mobil Co. (NYSE:XOM) is Beaton Management Co. Inc.'s 5th Largest Position"),
        (AAPL, "apple inc nasdaqaapl is sevenbridge financial group llcs largest position"),
        (KO, "The Coca-Cola Company (NYSE:KO) Stake Lessened by SWS Partners"),
        (CAT, "Caterpillar Inc. (NYSE:CAT) Insider Sells $7,797,194.30 in Stock"),
        (JNJ, "Insider Selling: Johnson & Johnson (NYSE:JNJ) EVP Sells 59,397 Shares of Stock"),
    ],
)
def test_holdings_notices_fail(rule, cik, title):
    assert matching.is_notice(rule, cik, title)
    assert not about_headline(rule, cik, title, DAY)


@pytest.mark.parametrize(
    ("cik", "title"),
    [
        # a trade, but no listing: market news about a holder, kept as before
        (AAPL, "Berkshire Hathaway trims stake in Apple, buys Google - filing"),
        (MSFT, "Saudi PIF buys shares in Alphabet, Zoom and Microsoft in U.S. shopping spree"),
        (AAPL, "Apple CEO Tim Cook Sells Shares Valued at About $88 Million"),
        # the company is the actor
        (XOM, "Exxon raises stake in Guyana oil block"),
        # a listing, but no trade
        (XOM, "Exxon Mobil Co. (NYSE:XOM) to Issue Quarterly Dividend of $0.95"),
        (CAT, "Caterpillar Inc. (NYSE:CAT) Expected to Announce Quarterly Sales of $13.69 Billion"),
        # another company's ticker is not this one's listing: here the company acts
        (KO, "Coca-Cola sells 500 shares of bottler to PG"),
        (JNJ, "& Johnson Johnson Sells 52,332 Shares of CVRx (NASDAQ:CVRX) Stock"),
        # the company buys back its own shares (design review, professor)
        (CAT, "Caterpillar (NYSE:CAT) to repurchase 20 million shares of stock"),
        (AAPL, "Apple Inc. (NASDAQ:AAPL) buys back 90 billion of shares"),
    ],
)
def test_headlines_without_both_a_trade_and_a_listing_still_pass(rule, cik, title):
    assert not matching.is_notice(rule, cik, title)
    assert about_headline(rule, cik, title, DAY)


def test_version_1_keeps_its_rule_and_its_hash(conn):
    aliases = matching.load_aliases(conn)
    v1 = matching.load_headline_rule(conn, aliases, version=1)
    v2 = matching.load_headline_rule(conn, aliases)
    assert (v1.version, v2.version) == (1, matching.HEADLINE_RULE_VERSION) == (1, 2)
    title = "Sculati Wealth Management LLC Sells 372 Shares of Johnson & Johnson $JNJ"
    assert about_headline(v1, JNJ, title, DAY) and not about_headline(v2, JNJ, title, DAY)
    # the hash version 1 stored with every event run made before #867, computed as it was
    names = sorted([cik, n, str(d)] for cik, v in v1.names.items() for n, d in v)
    old = json.dumps([1, aliases.sha256, list(v1.excludes), names]).encode()
    assert v1.sha256 == hashlib.sha256(old).hexdigest() != v2.sha256
    assert v1.notices == () and v2.notices
    with pytest.raises(ValueError, match="version 3"):
        matching.load_headline_rule(conn, aliases, version=3)
    assert set(matching.headline_rules(conn, aliases)) == {v1.sha256, v2.sha256}


def test_a_notice_phrase_change_is_a_new_hash(conn, tmp_path):
    aliases = matching.load_aliases(conn)
    path = tmp_path / "notices.txt"
    path.write_text("# a comment\nsells <n> shares\n")
    one = matching.load_headline_rule(conn, aliases, notices_path=path)
    path.write_text("sells|sold <n> shares\n")
    two = matching.load_headline_rule(conn, aliases, notices_path=path)
    assert one.sha256 != two.sha256
    assert not matching.is_notice(one, CAT, "Fund Sold 5 Shares of Caterpillar (NYSE:CAT)")
    assert matching.is_notice(two, CAT, "Fund Sold 5 Shares of Caterpillar (NYSE:CAT)")


@pytest.mark.parametrize("line", ["<n>", "<n> <n>", "sells || shares", "sells a|b|"])
def test_a_notice_line_without_a_word_or_with_an_empty_option_is_refused(tmp_path, line):
    path = tmp_path / "notices.txt"
    path.write_text(line + "\n")
    with pytest.raises(AliasError, match="line 1"):
        matching.load_notices(path)


def test_rebuild_reads_each_run_under_its_own_rule_version(conn):
    aliases = matching.load_aliases(conn)
    v1 = matching.load_headline_rule(conn, aliases, version=1)
    v2 = matching.load_headline_rule(conn, aliases)
    add(conn, "https://a.com/1", "Caterpillar cuts outlook", T0, "f1", aliases)
    add(conn, "https://b.com/2", "Fund Sells 99 Shares of Caterpillar Inc. (NYSE:CAT)", T0, "f2",
        aliases)  # fmt: skip
    old = cluster.run_events(conn, CAT, DAY, aliases, rule=v1)
    new = cluster.run_events(conn, CAT, DAY, aliases, rule=v2)
    assert old != new
    assert [e["article_count"] for e in cluster.stored_events(conn, old)] == [1, 1]
    assert [e["article_count"] for e in cluster.stored_events(conn, new)] == [1]
    rules = matching.headline_rules(conn, aliases)
    assert cluster.rebuild(conn, old, aliases, rules) == []
    assert cluster.rebuild(conn, new, aliases, rules) == []
    assert cluster.rebuild(conn, old, aliases, v2)[0].startswith("headline rule changed")
    plain = cluster.run_events(conn, CAT, DAY, aliases)  # no rule at all
    assert cluster.rebuild(conn, plain, aliases, rules) == []
    gone = {k: v for k, v in rules.items() if k != v1.sha256}
    assert cluster.rebuild(conn, old, aliases, gone) == [
        "headline rule changed: the run used a rule no version gives today"
    ]
