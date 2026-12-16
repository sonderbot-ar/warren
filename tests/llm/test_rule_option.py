"""A headline rule option on classify, stability and events (backlog #899).

Since v0.10.148 the default headline rule is version 2, and every stored case reads version 1.
A hand-run `classify` must keep a stored case on its own rule unless asked otherwise."""

import json

import pytest

from domains.llm import __main__ as cli
from domains.llm import extract
from domains.news import __main__ as news_cli
from domains.news import cluster
from domains.news.matching import (
    HEADLINE_RULE_VERSION,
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


# -- Step 2: classify ----------------------------------------------------------------------------


def test_a_case_on_version_1_is_classified_again_on_version_1(conn, wired, capsys):
    story(conn)
    classify(conn, wired, 1, extract.VARIANTS)
    v1_run = latest(conn)
    assert HEADLINE_RULE_VERSION == 2
    assert cli.main(["classify", "--case", CASE]) == 0
    assert capsys.readouterr().out.strip().endswith("rule v1")
    assert latest(conn) == latest(conn, "masked") == v1_run
    assert conn.execute("SELECT COUNT(*) FROM event_runs").fetchone()[0] == 1  # no v2 run


def test_one_variant_follows_the_other_variants_rule(conn, wired, capsys):
    """The analyst's blocker: `--variant masked` on a case whose named answers read version 1."""
    story(conn)
    classify(conn, wired, 1, ("named",))
    assert cli.main(["classify", "--case", CASE, "--variant", "masked"]) == 0
    assert latest(conn, "masked") == latest(conn, "named")
    assert hash_of(conn, latest(conn, "masked")) == rule(conn, 1).sha256


def test_the_option_moves_a_case_to_the_version_asked(conn, wired, capsys):
    story(conn)
    classify(conn, wired, 1, extract.VARIANTS)
    assert cli.main(["classify", "--case", CASE, "--headline-rule", "2"]) == 0
    assert capsys.readouterr().out.strip().endswith("rule v2")
    assert hash_of(conn, latest(conn)) == hash_of(conn, latest(conn, "masked"))
    assert hash_of(conn, latest(conn)) == rule(conn, 2).sha256


def test_a_new_case_takes_todays_rule(conn, wired, capsys):
    story(conn)
    assert cli.main(["classify", "--case", CASE]) == 0
    assert capsys.readouterr().out.strip().endswith(f"rule v{HEADLINE_RULE_VERSION}")
    assert hash_of(conn, latest(conn)) == rule(conn, HEADLINE_RULE_VERSION).sha256


def test_a_case_on_a_run_with_no_rule_runs_with_no_rule(conn, wired, capsys):
    story(conn)
    classify(conn, wired, None, extract.VARIANTS)
    run = latest(conn)
    assert cli.main(["classify", "--case", CASE]) == 0
    assert capsys.readouterr().out.strip().endswith("rule none")
    assert latest(conn) == run and hash_of(conn, run) is None


@pytest.mark.parametrize("dry", [False, True])
def test_variants_on_different_rules_are_refused_before_any_call(conn, wired, capsys,
                                                                 monkeypatch, dry):  # fmt: skip
    story(conn)
    classify(conn, wired, 1, ("named",))
    classify(conn, wired, 2, ("masked",))
    asked = len(wired.requests)
    calls = conn.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0]
    code = cli.main(["classify", "--case", CASE] + (["--dry-run"] if dry else []))
    err = capsys.readouterr().err
    assert code == 2
    assert f"{CASE}: its variants read different headline rules (named v1, masked v2)" in err
    assert "pass --headline-rule" in err
    assert len(wired.requests) == asked
    assert conn.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0] == calls


def test_the_refusal_comes_before_the_key_is_read(conn, wired, monkeypatch, capsys):
    story(conn)
    classify(conn, wired, 1, ("named",))
    classify(conn, wired, 2, ("masked",))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.delenv("WARREN_ANTHROPIC_API_KEY", raising=False)
    assert cli.main(["classify", "--case", CASE]) == 2
    err = capsys.readouterr().err
    assert "different headline rules" in err and "ANTHROPIC_API_KEY" not in err


def test_the_option_settles_variants_on_different_rules(conn, wired, capsys):
    story(conn)
    classify(conn, wired, 1, ("named",))
    classify(conn, wired, 2, ("masked",))
    assert cli.main(["classify", "--case", CASE, "--headline-rule", "1"]) == 0
    assert latest(conn) == latest(conn, "masked")


def test_an_unknown_version_is_refused_by_the_command_line(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["classify", "--case", CASE, "--headline-rule", "3"])
    assert e.value.code == 2
    with pytest.raises(SystemExit):
        news_cli.main(["events", "--case", CASE, "--headline-rule", "3"])


# -- Step 2: stability and events ----------------------------------------------------------------


@pytest.mark.parametrize(
    "given, version", [([], HEADLINE_RULE_VERSION), (["--headline-rule", "1"], 1)]
)
def test_stability_reads_the_version_asked(conn, wired, monkeypatch, capsys, given,
                                           version):  # fmt: skip
    seen = {}

    def fake(conn, client, cases, aliases, rule, batch_id, budget):
        seen["version"] = rule.version
        return []

    monkeypatch.setattr(extract, "stability", fake)
    assert cli.main(["stability", *given]) == 0
    assert seen["version"] == version
    assert capsys.readouterr().out.startswith(f"headline rule v{version}\n")


@pytest.mark.parametrize(
    "given, version", [([], HEADLINE_RULE_VERSION), (["--headline-rule", "1"], 1)]
)
def test_events_stores_a_run_on_the_version_asked(conn, db_path, monkeypatch, capsys, given,
                                                  version):  # fmt: skip
    story(conn)
    monkeypatch.setattr("shared_kernel.database.DB_PATH", db_path)
    assert news_cli.main(["events", "--case", CASE, *given]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0].endswith(f"rule v{version}")
    [run] = [r[0] for r in conn.execute("SELECT event_run_id FROM event_runs")]
    assert hash_of(conn, run) == rule(conn, version).sha256
