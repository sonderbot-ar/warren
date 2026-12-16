"""A pipeline reads one headline rule from start to end (backlog #892 item 2).

Since v0.10.148 the default rule is version 2; stored pipelines clustered on version 1. A pipeline
resumed after the default changed must keep the rule it began with."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from domains.news import cluster
from domains.news.matching import (
    HEADLINE_RULE_2_FROM,
    HEADLINE_RULE_VERSION,
    load_aliases,
    load_headline_rule,
)
from domains.orchestration import __main__ as cli
from domains.orchestration import graph, nodes
from domains.orchestration.state import PipelineState
from tests.analysis.conftest import AS_OF
from tests.orchestration.conftest import new_state, register
from tests.orchestration.test_cli import ARGS
from tests.orchestration.test_nodes import run_through


@pytest.fixture
def folders(tmp_path):
    return graph.Folders(reports=tmp_path / "reports", telemetry=tmp_path / "telemetry")


def go(world, folders, **kwargs):
    kwargs = {"seed": 7, "n_samples": 200, "review": "auto"} | kwargs
    return graph.start(world.deps(), folders, "TST", AS_OF, **kwargs)


def rule_hash(conn, event_run_id: str) -> str | None:
    row = conn.execute("SELECT params_json FROM event_runs WHERE event_run_id = ?",
                       (event_run_id,)).fetchone()  # fmt: skip
    return json.loads(row["params_json"]).get("headlines_sha256")


def sha(conn, version: int) -> str:
    return load_headline_rule(conn, load_aliases(conn), version=version).sha256


def test_the_version_2_date_is_utc_and_the_merge_of_v0_10_148():
    assert HEADLINE_RULE_2_FROM == datetime(2026, 12, 15, 5, 12, 7, tzinfo=UTC) + timedelta(hours=6)
    assert HEADLINE_RULE_2_FROM.utcoffset() == timedelta(0)


def test_a_new_pipeline_records_todays_rule_and_its_event_run_stores_it(world, folders):
    out = go(world, folders)
    assert out.status == "done", out.error
    assert out.state.headline_rule == HEADLINE_RULE_VERSION == 2
    assert rule_hash(world.conn, out.state.event_run_id) == sha(world.conn, 2)


def test_a_pipeline_started_on_version_1_clusters_on_it(world, folders):
    out = go(world, folders, headline_rule=1)
    assert out.status == "done", out.error
    assert out.state.headline_rule == 1
    assert rule_hash(world.conn, out.state.event_run_id) == sha(world.conn, 1)


def test_an_unknown_version_is_refused_before_a_pipeline_starts(world, folders):
    with pytest.raises(nodes.PipelineError, match="unknown headline rule version 3"):
        go(world, folders, headline_rule=3)
    assert world.conn.execute("SELECT COUNT(*) FROM pipeline_runs").fetchone()[0] == 0


def test_a_pipeline_failed_after_clustering_resumes_on_its_own_rule(world, folders, monkeypatch):
    """The issue's case: clustered on version 1, failed at extract_events, resumed while the
    default is version 2. Before #892 the resume clustered again on version 2 and stopped at
    "the news changed between steps", every time."""
    real = nodes.extract_events
    calls = {"n": 0}

    def flaky(state, deps):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("connection reset")
        return real(state, deps)

    monkeypatch.setattr(nodes, "extract_events", flaky)
    out = go(world, folders, headline_rule=1)
    assert out.status == "failed" and "connection reset" in str(out.error)
    first_run = out.state.event_run_id
    again = graph.resume(world.deps(), folders, out.pipeline_id)
    assert again.status == "done", again.error
    assert again.state.event_run_id == first_run
    assert rule_hash(world.conn, first_run) == sha(world.conn, 1)
    runs = {r[0] for r in world.conn.execute("SELECT event_run_id FROM case_llm_status")}
    assert runs == {first_run}
    assert world.conn.execute("SELECT COUNT(*) FROM event_runs").fetchone()[0] == 1


def test_the_event_run_wins_over_the_states_version(world):
    s = new_state(headline_rule=1)
    register(world.conn, s)
    s = run_through(world, s, upto="cluster_events")
    assert rule_hash(world.conn, s.event_run_id) == sha(world.conn, 1)
    other = s.model_copy(update={"headline_rule": 2})  # a field that disagrees
    rule = nodes.pipeline_rule(world.conn, other, load_aliases(world.conn))
    assert rule.version == 1 and rule.sha256 == sha(world.conn, 1)


@pytest.mark.parametrize(
    ("started", "version"),
    [(HEADLINE_RULE_2_FROM - timedelta(seconds=1), 1), (HEADLINE_RULE_2_FROM, 2)],
)
def test_an_older_pipeline_with_no_version_reads_the_default_of_its_start(world, started, version):
    s = new_state(started_at=started)
    assert s.headline_rule is None
    register(world.conn, s)
    s = run_through(world, s, upto="cluster_events")
    assert rule_hash(world.conn, s.event_run_id) == sha(world.conn, version)
    assert s.headline_rule == version  # recorded from then on


def test_an_event_run_with_no_rule_gives_none_as_rebuild_reads_it(world):
    s = new_state(headline_rule=1)
    register(world.conn, s)
    s = run_through(world, s, upto="fetch_news")
    run = cluster.run_events(world.conn, s.cik, s.as_of, load_aliases(world.conn), rule=None)
    assert rule_hash(world.conn, run) is None
    with_run = s.model_copy(update={"event_run_id": run})
    assert nodes.pipeline_rule(world.conn, with_run, load_aliases(world.conn)) is None


def test_an_event_run_on_a_rule_no_version_gives_is_refused(world):
    s = new_state(headline_rule=1)
    register(world.conn, s)
    s = run_through(world, s, upto="cluster_events")
    params = json.loads(world.conn.execute(
        "SELECT params_json FROM event_runs WHERE event_run_id = ?", (s.event_run_id,)
    ).fetchone()[0])  # fmt: skip
    params["headlines_sha256"] = "0" * 64
    world.conn.execute("UPDATE event_runs SET params_json = ? WHERE event_run_id = ?",
                       (json.dumps(params, sort_keys=True), s.event_run_id))  # fmt: skip
    with pytest.raises(nodes.PipelineError, match="no version gives today"):
        nodes.extract_events(s, world.deps())


def test_a_checkpoint_written_before_the_field_still_loads():
    values = new_state().model_dump()
    values.pop("headline_rule")
    assert PipelineState(**values).headline_rule is None


# -- the command line ------------------------------------------------------------------------------


@pytest.mark.parametrize("command", [ARGS, ["run-grid", "--max-usd", "1"]])
def test_an_unknown_version_is_a_usage_error(command, capsys):
    with pytest.raises(SystemExit) as exit_:
        cli.build_parser().parse_args([*command, "--headline-rule", "3"])
    assert exit_.value.code == 2
    err = capsys.readouterr().err  # Python 3.11 writes 3, 3.12 on '3'
    assert "argument --headline-rule: invalid choice: " in err and "3" in err.split("choice: ")[1]
