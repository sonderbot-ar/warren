"""A headline rule option on classify, stability and events (backlog #899).

Since v0.10.148 the default headline rule is version 2, and every stored case reads version 1.
A hand-run `classify` must keep a stored case on its own rule unless asked otherwise."""

import json

import pytest

from domains.llm import extract
from domains.news import cluster
from domains.news.matching import (
    RuleNotFound,
    load_aliases,
    load_headline_rule,
    run_rule,
)
from tests.llm.test_extract import DAY, story
from tests.news.test_store import MSFT

CASE = "MSFT_2022-06-02"


def rule(conn, version):
    return load_headline_rule(conn, load_aliases(conn), version=version)


def classify(conn, client, version, variants=("named",)):
    aliases = load_aliases(conn)
    return extract.classify_case(conn, client, CASE, "MSFT", DAY, aliases,
                                 rule(conn, version) if version else None, variants,
                                 "test")  # fmt: skip


def latest(conn, variant="named"):
    row = conn.execute(
        "SELECT event_run_id FROM case_llm_status WHERE case_id = ? AND variant = ? "
        "ORDER BY rowid DESC LIMIT 1",
        (CASE, variant),
    ).fetchone()
    return row[0]


def hash_of(conn, event_run_id):
    row = conn.execute(
        "SELECT params_json FROM event_runs WHERE event_run_id = ?", (event_run_id,)
    ).fetchone()
    return json.loads(row[0]).get("headlines_sha256")


# -- Step 1: the rule an event run read --------------------------------------------------------


@pytest.mark.parametrize("version", [1, 2])
def test_run_rule_gives_the_version_a_run_stored(conn, version):
    story(conn)
    aliases = load_aliases(conn)
    run = cluster.run_events(conn, MSFT, DAY, aliases, rule=rule(conn, version))
    assert run_rule(conn, run, aliases).version == version


def test_run_rule_gives_none_for_a_run_with_no_rule(conn):
    story(conn)
    aliases = load_aliases(conn)
    run = cluster.run_events(conn, MSFT, DAY, aliases)
    assert run_rule(conn, run, aliases) is None


def test_run_rule_refuses_an_unknown_run_and_an_unknown_hash(conn):
    story(conn)
    aliases = load_aliases(conn)
    with pytest.raises(RuleNotFound, match="no event run nothere"):
        run_rule(conn, "nothere", aliases)
    run = cluster.run_events(conn, MSFT, DAY, aliases, rule=rule(conn, 1))
    conn.execute(
        "UPDATE event_runs SET params_json = json_set(params_json, '$.headlines_sha256', 'x') "
        "WHERE event_run_id = ?",
        (run,),
    )
    with pytest.raises(RuleNotFound, match="no version gives today"):
        run_rule(conn, run, aliases)
