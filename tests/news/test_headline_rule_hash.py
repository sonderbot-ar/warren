"""Each headline rule version's hash, pinned on a fixed input (backlog #890, from the PR #888
gatekeeper).

Every stored event run carries the hash of the rule it was made with, and `rebuild` finds that
rule again by hash (`matching.headline_rules`). If the code a version hashes changes, the
version's hash changes and every run made with it stops rebuilding. So these literals never
change: a change to the rule is a new version number (`HEADLINE_RULE_VERSIONS`), with its own
literal added here, never a new literal for an old version.

Also: the notice and ticker patterns are compiled once, not on every headline."""

import sqlite3
from datetime import date

import pytest

from domains.news import matching
from domains.news.matching import Alias, AliasSet, is_notice, load_headline_rule

PINNED = {
    1: "979a3d52fd774f77e7a51845a45e0a52e184a9e743dab194a21ebca3d36e531c",
    2: "306c50abaac6f0a99a36bd3a7ca7b4d477ef3421de889331142857d54afd6a11",
}


@pytest.fixture
def fixed(tmp_path):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE companies (ticker TEXT, cik TEXT)")
    conn.executemany("INSERT INTO companies VALUES (?, ?)", [("ACME", "0001"), ("BX", "0002")])
    aliases = AliasSet(
        (
            Alias("0001", "acme widgets", "include"),
            Alias("0001", "roadrunner", "subsidiary", date(2010, 1, 1)),
            Alias("0002", "bigco", "include"),
            Alias("0002", "bigco capital", "exclude"),
        ),
        "fixed-alias-set",
    )
    headlines = tmp_path / "headlines.csv"
    headlines.write_text("ticker,name\nACME,Acme\nBX,Big Co\n")
    excludes = tmp_path / "excludes.txt"
    excludes.write_text("# boilerplate\nstocks to watch\nmarket wrap\n")
    notices = tmp_path / "notices.txt"
    notices.write_text("# trades\nsells <n> shares\nbuys|acquires <n> shares\nposition in\n")
    paths = {"path": headlines, "excludes_path": excludes, "notices_path": notices}
    yield conn, aliases, paths
    conn.close()


@pytest.mark.parametrize("version", matching.HEADLINE_RULE_VERSIONS)
def test_every_versions_hash_is_pinned_on_a_fixed_input(fixed, version):
    conn, aliases, paths = fixed
    assert version in PINNED, "a new rule version needs its literal hash pinned here"
    assert load_headline_rule(conn, aliases, version=version, **paths).sha256 == PINNED[version]


def test_the_notice_and_ticker_patterns_are_compiled_once(fixed):
    conn, aliases, paths = fixed
    rule = load_headline_rule(conn, aliases, version=2, **paths)
    first = matching._notice_patterns(rule.notices)
    assert matching._notice_patterns(rule.notices) is first
    assert matching._ticker_patterns(rule.tickers, "0002") is matching._ticker_patterns(
        rule.tickers, "0002"
    )
    assert is_notice(rule, "0002", "Fund Sells 1,200 Shares of Big Co (NYSE:BX)")
    assert not is_notice(rule, "0001", "Fund Sells 1,200 Shares of Big Co (NYSE:BX)")
    assert not is_notice(rule, "0002", "Big Co sells its stake in a rival")
