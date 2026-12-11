"""A run's simulations with their variant (backlog #201), on Test Corp with a fake model."""

import json

import pytest

from domains.analysis import montecarlo
from domains.analysis.coded import SIMULATION_NOTE_CODES
from domains.analysis.schemas import SINGLE
from domains.analysis.shocks import Shock
from domains.orchestration import __main__ as cli
from domains.orchestration import graph
from domains.orchestration.simulations import SimulationListError, run_simulations
from shared_kernel.database import get_db_connection
from tests.analysis.conftest import AS_OF


@pytest.fixture
def folders(tmp_path):
    return graph.Folders(reports=tmp_path / "reports", telemetry=tmp_path / "telemetry")


def both(world, folders):
    out = graph.start(world.deps(), folders, "TST", AS_OF, variants=["named", "masked"],
                      seed=7, n_samples=200, review="auto")  # fmt: skip
    assert out.status == "done", out.error
    return out.state


def manual(world, run_id, seed=11) -> str:
    shock = Shock(shock_id="m1", driver="operating_margin", low=-2.0, base=-1.0, high=0.0,
                  start_period=1, horizon=4, decay=1.0, source="user",
                  rationale="by hand")  # fmt: skip
    return montecarlo.save_simulation(world.conn, run_id, [shock], 200, seed)


def test_a_pipeline_with_both_variants_lists_masked_first_with_its_pipeline(world, folders):
    state = both(world, folders)
    sim_manual = manual(world, state.run_id)
    out = run_simulations(world.conn, state.run_id, folders=folders)
    assert [s.variant for s in out.simulations] == ["masked", "named", "none"]
    masked, named, by_hand = out.simulations
    assert masked.sim_id == state.sim["masked"].sim_id and named.sim_id == state.sim["named"].sim_id
    assert by_hand.sim_id == sim_manual and by_hand.pipelines == [] and by_hand.sources == ["user"]
    assert [p.pipeline_id for p in masked.pipelines] == [state.pipeline_id]
    assert masked.pipelines[0].variants == ["masked"] and masked.pipelines[0].status == "done"
    assert {p.variant for p in masked.proposal_sets} == {"masked"}
    assert masked.proposal_sets[0].set_id == state.proposal_set["masked"]
    assert all(s.primary for s in out.simulations) and not any(s.notes for s in out.simulations)
    assert masked.value_per_share["p50"] == state.sim["masked"].p50
    assert masked.reproduces is None and masked.seed == 7 and masked.n_samples == 200
    sets = {x.variant: x for x in out.proposal_sets}
    assert sets["masked"].sim_ids == [masked.sim_id] and sets["masked"].latest


def test_the_primary_is_the_finished_pipelines_then_the_newest(world, folders):
    state = both(world, folders)
    older = manual(world, state.run_id, seed=1)
    newer = manual(world, state.run_id, seed=2)
    nones = [s for s in run_simulations(world.conn, state.run_id, folders=folders).simulations
             if s.variant == "none"]  # fmt: skip
    assert [s.sim_id for s in nones] == [newer, older]
    assert [s.primary for s in nones] == [True, False]
    # a second masked simulation from the same shocks with another seed comes after the pipeline's
    shocks = montecarlo.load_simulation_shocks(world.conn, state.sim["masked"].sim_id)
    extra = montecarlo.save_simulation(world.conn, state.run_id, shocks, 200, 99)
    masked = [s for s in run_simulations(world.conn, state.run_id, folders=folders).simulations
              if s.variant == "masked"]  # fmt: skip
    assert [s.sim_id for s in masked] == [state.sim["masked"].sim_id, extra]
    assert masked[0].primary and not masked[1].primary


def test_sim10_sorts_before_sim2_newest_first(world, folders):
    state = both(world, folders)
    ids = [manual(world, state.run_id, seed=i) for i in range(10)]  # _sim3 to _sim12
    nones = [s.sim_id for s in run_simulations(world.conn, state.run_id, folders=folders)
             .simulations if s.variant == "none"]  # fmt: skip
    assert nones == ids[::-1] and nones[0].endswith("_sim12")


def test_a_pipeline_filing_under_the_wrong_variant_is_a_note(world, folders):
    state = both(world, folders)
    swapped = {"named": state.sim["masked"], "masked": state.sim["named"]}
    with graph.checkpointer(world.conn) as saver:
        app = graph.build(graph.nodes.Deps(conn=world.conn), folders, saver, state.pipeline_id)
        app.update_state(graph._config(state.pipeline_id), {"sim": swapped}, as_node="write_report")
    out = run_simulations(world.conn, state.run_id, folders=folders)
    codes = [n.code for s in out.simulations for n in s.notes]
    assert codes == ["pipeline_variant_differs", "pipeline_variant_differs"]
    note = out.simulations[0].notes[0]
    assert note.params == {"pipeline_id": state.pipeline_id, "filed": "named", "traced": "masked"}
    assert set(codes) <= SIMULATION_NOTE_CODES


def test_an_ai_id_on_a_hand_made_shock_does_not_trace(world, folders):
    state = both(world, folders)
    own = world.conn.execute("SELECT shock_id FROM proposal_shocks").fetchone()[0]
    fake = Shock(shock_id=own, driver="capex_intensity", low=0.0, base=0.5, high=1.0,
                 start_period=1, horizon=2, decay=1.0, source="user",
                 rationale="typed")  # fmt: skip
    sim_id = montecarlo.save_simulation(world.conn, state.run_id, [fake], 200, 5)
    sim = next(s for s in run_simulations(world.conn, state.run_id, folders=folders).simulations
               if s.sim_id == sim_id)  # fmt: skip
    assert sim.variant == "none" and sim.proposal_sets == []
    assert [(n.code, n.params) for n in sim.notes] == [("shock_not_traced", {"shock_id": own})]


def test_check_reproduces_each_and_a_changed_output_fails(world, folders):
    state = both(world, folders)
    out = run_simulations(world.conn, state.run_id, check=True, folders=folders)
    assert out.checked and [s.reproduces for s in out.simulations] == [True, True]
    world.conn.execute("UPDATE simulation_outputs SET p50 = p50 + 1 WHERE sim_id = ? AND "
                       "name = 'value_per_share'", (state.sim["named"].sim_id,))  # fmt: skip
    world.conn.commit()
    out = run_simulations(world.conn, state.run_id, check=True, folders=folders)
    named = next(s for s in out.simulations if s.variant == "named")
    assert named.reproduces is False and any("value_per_share" in m for m in named.mismatches)


def test_unknown_run_raises_and_a_run_without_simulations_is_empty(world, folders):
    with pytest.raises(SimulationListError):
        run_simulations(world.conn, "NOPE_1", folders=folders)
    state = both(world, folders)
    world.conn.execute("DELETE FROM simulation_outputs")
    world.conn.execute("DELETE FROM simulation_shocks")
    world.conn.execute("DELETE FROM simulations")
    world.conn.commit()
    out = run_simulations(world.conn, state.run_id, folders=folders)
    assert out.simulations == [] and {x.variant for x in out.proposal_sets} == {"named", "masked"}


def test_pipeline_filter_keeps_its_own_and_refuses_another_run(world, folders):
    state = both(world, folders)
    manual(world, state.run_id)
    out = run_simulations(world.conn, state.run_id, pipeline_id=state.pipeline_id, folders=folders)
    assert [s.variant for s in out.simulations] == ["masked", "named"]
    assert {x.set_id for x in out.proposal_sets} == set(state.proposal_set.values())
    with pytest.raises(SimulationListError, match="No pipeline OTHER_p1 on run"):
        run_simulations(world.conn, state.run_id, pipeline_id="OTHER_p1", folders=folders)


def test_an_unknown_run_with_a_pipeline_says_no_run(world, folders):
    """Backlog #207 item 1: the run is checked first, so the message names the real reason."""
    state = both(world, folders)
    with pytest.raises(SimulationListError, match=r"^No run NOPE_1$"):
        run_simulations(world.conn, "NOPE_1", pipeline_id=state.pipeline_id, folders=folders)


def test_backtest_rows_with_the_same_seed_and_variant_are_named(world, folders):
    state = both(world, folders)
    world.conn.execute("PRAGMA foreign_keys = OFF")
    world.conn.execute(
        "INSERT INTO eval_results (batch_id, case_id, run_id, variant, item, period, horizon, "
        "forecast, status, seed) VALUES ('eval_x', 'c', ?, 'llm_masked', 'revenue', 'FY2020Q3', "
        "1, 1.0, 'missing', 7)",
        (state.run_id,),
    )
    world.conn.commit()
    sims = run_simulations(world.conn, state.run_id, folders=folders).simulations
    assert [s.backtests for s in sims] == [["eval_x"], []]


KEYS = {"run_id", "ticker", "as_of", "checked", "pipeline_id", "simulations", "proposal_sets"}
SIM_KEYS = {"sim_id", "created_at", "seed", "n_samples", "code_version", "currency", "variant",
            "shocks", "sources", "proposal_sets", "pipelines", "backtests", "value_per_share",
            "primary", "reproduces", "mismatches", "notes"}  # fmt: skip
SET_KEYS = {"set_id", "variant", "case_id", "status", "no_impact", "proposals", "sim_ids",
            "latest"}  # fmt: skip


def test_the_command_prints_and_its_json_keys_are_fixed(world, db_path, tmp_path, monkeypatch,
                                                        capsys):  # fmt: skip
    folders = graph.Folders(tmp_path / "reports", tmp_path / "tel")
    state = both(world, folders)
    monkeypatch.setattr(cli, "get_db_connection",
                        lambda path=None: get_db_connection(path or db_path))  # fmt: skip
    monkeypatch.setattr(cli, "FOLDERS", folders)
    assert cli.main(["simulations", "--run-id", state.run_id, "--check"]) == 0
    text = capsys.readouterr().out
    assert text.index("masked") < text.index("named") and "OK" in text
    assert cli.main(["simulations", "--run-id", state.run_id, "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert set(data) == KEYS and set(data["simulations"][0]) == SIM_KEYS
    assert set(data["proposal_sets"][0]) == SET_KEYS
    assert cli.main(["simulations", "--run-id", "NOPE_1"]) == 2


def edge_cases(world, folders):
    """A run that reaches every branch of the list (backlog #207): two pipeline simulations, a
    simulation with no value-per-share row, one whose second shock is stored without its
    `<sim_id>:` prefix, one with two untraced AI ids, a set sized on another run and a set with
    no proposals."""
    state = both(world, folders)
    conn = world.conn
    no_vps = manual(world, state.run_id, seed=1)
    conn.execute("DELETE FROM simulation_outputs WHERE sim_id = ? AND name = 'value_per_share'",
                 (no_vps,))  # fmt: skip
    whole = manual(world, state.run_id, seed=2)
    own = conn.execute(
        "SELECT x.shock_id FROM proposal_shocks x JOIN shock_proposals p USING (proposal_id) "
        "WHERE p.set_id = ? ORDER BY x.shock_id",
        (state.proposal_set["masked"],),
    ).fetchone()[0]
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("INSERT INTO simulation_shocks (sim_id, shock_id, position) VALUES (?, ?, 1)",
                 (whole, own))  # fmt: skip
    typed = [Shock(shock_id=f"llm:typed{i}", driver="capex_intensity", low=0.0, base=0.5,
                   high=1.0, start_period=1, horizon=2, decay=1.0, source="user",
                   rationale="typed") for i in (2, 1)]  # fmt: skip
    two_notes = montecarlo.save_simulation(conn, state.run_id, typed, 200, 3)
    conn.execute("UPDATE proposal_sets SET run_id = 'ELSEWHERE_1' WHERE set_id = ?",
                 (state.proposal_set["named"],))  # fmt: skip
    cols = [c[1] for c in conn.execute("PRAGMA table_info(proposal_sets)")]
    copied = [c for c in cols if c not in {"set_id", "prompt_sha256", "status", "no_impact"}]
    conn.execute(
        f"INSERT INTO proposal_sets ({', '.join(copied)}, prompt_sha256, status, no_impact) "
        f"SELECT {', '.join(copied)}, 'other', 'failed', NULL FROM proposal_sets WHERE set_id = ?",
        (state.proposal_set["masked"],),
    )
    conn.commit()
    return state, {"no_vps": no_vps, "whole": whole, "two_notes": two_notes, "own": own}


def test_every_branch_of_the_list_reads_as_before(world, folders):
    state, ids = edge_cases(world, folders)
    out = run_simulations(world.conn, state.run_id, folders=folders)
    by_id = {s.sim_id: s for s in out.simulations}
    assert by_id[ids["no_vps"]].value_per_share is None
    whole = by_id[ids["whole"]]
    assert whole.variant == "masked" and whole.shocks == 2 and whole.notes == []
    assert [p.set_id for p in whole.proposal_sets] == [state.proposal_set["masked"]]
    assert [(n.code, n.params) for n in by_id[ids["two_notes"]].notes] == [
        ("shock_not_traced", {"shock_id": "llm:typed2"}),
        ("shock_not_traced", {"shock_id": "llm:typed1"}),
    ]
    named = by_id[state.sim["named"].sim_id]
    assert [(n.code, n.params) for n in named.notes] == [
        ("sized_elsewhere", {"set_id": state.proposal_set["named"], "run_id": "ELSEWHERE_1"})
    ]
    empty = [x for x in out.proposal_sets if x.status == "failed"]
    assert len(empty) == 1 and empty[0].proposals == {} and empty[0].sim_ids == []
    assert empty[0].latest and not any(
        x.latest for x in out.proposal_sets if x.set_id == state.proposal_set["masked"]
    )


def statements(world, folders, run_id) -> int:
    seen = []
    world.conn.set_trace_callback(seen.append)
    try:
        run_simulations(world.conn, run_id, folders=folders)
    finally:
        world.conn.set_trace_callback(None)
    return len(seen)


def test_the_number_of_queries_does_not_grow_with_the_run(world, folders):
    """Backlog #207 item 2: the same statements for one more simulation or a hundred shocks.

    `statements` calls with `check=False` on purpose: `check=True` reruns every simulation
    (`reproduce_simulation`), which is per simulation by design and not part of this promise
    (backlog #826 item 3). Do not turn it on here."""
    state, _ = edge_cases(world, folders)
    before = statements(world, folders, state.run_id)
    shocks = [Shock(shock_id=f"llm:many{i}", driver="operating_margin", low=-1.0, base=0.0,
                    high=1.0, start_period=1, horizon=2, decay=1.0, source="user",
                    rationale="many") for i in range(3)]  # fmt: skip
    for seed in range(20, 26):
        montecarlo.save_simulation(world.conn, state.run_id, shocks, 200, seed)
    assert statements(world, folders, state.run_id) == before


def test_one_checkpointer_for_every_pipeline_on_the_run(world, folders, monkeypatch):
    state = both(world, folders)
    again = graph.start(world.deps(), folders, "TST", AS_OF, variants=["masked"], seed=8,
                        n_samples=200, review="auto")  # fmt: skip
    assert again.status == "done" and again.state.run_id == state.run_id
    opened = []
    real = graph.checkpointer

    def counted(conn):
        opened.append(1)
        return real(conn)

    monkeypatch.setattr(graph, "checkpointer", counted)
    out = run_simulations(world.conn, state.run_id, pipeline_id=state.pipeline_id, folders=folders)
    assert len(opened) == 1
    assert {p.pipeline_id for s in out.simulations for p in s.pipelines} == {state.pipeline_id}
    run_simulations(world.conn, state.run_id, folders=folders)
    assert len(opened) == 2


def test_only_the_run_wide_value_per_share_row_is_shown(world, folders):
    """Backlog #826 item 2: the list shows the period `SINGLE` row, as the simulation report
    does; with migration 0008's key relaxed, a row for another period is never shown, whether
    it sorts or is stored before or after it."""
    state = both(world, folders)
    sim_id = manual(world, state.run_id)
    conn = world.conn
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(simulation_outputs)")]
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.executescript(
        "ALTER TABLE simulation_outputs RENAME TO keyed;"
        "CREATE TABLE simulation_outputs AS SELECT * FROM keyed;"
        "DROP TABLE keyed;"
    )
    conn.execute("PRAGMA foreign_keys = ON")
    where = "WHERE sim_id = ? AND name = 'value_per_share'"
    single = dict(conn.execute(f"SELECT * FROM simulation_outputs {where}", (sim_id,)).fetchone())
    assert single["period"] == SINGLE
    insert = (
        f"INSERT INTO simulation_outputs ({', '.join(cols)}) "
        f"VALUES ({', '.join('?' for _ in cols)})"
    )
    for period, shift in (("!", 1000.0), ("2026Q1", 2000.0)):  # sorts before, then after "-"
        row = single | {"period": period} | {k: single[k] + shift for k in ("p10", "p50", "p90")}
        conn.execute(insert, [row[c] for c in cols])
    conn.commit()
    want = {k: single[k] for k in ("p10", "p50", "p90")}

    def shown():
        out = run_simulations(conn, state.run_id, folders=folders)
        return {s.sim_id: s.value_per_share for s in out.simulations}

    assert shown()[sim_id] == want  # stored first
    conn.execute(f"DELETE FROM simulation_outputs {where} AND period = ?", (sim_id, SINGLE))
    conn.execute(insert, [single[c] for c in cols])
    conn.commit()
    values = shown()  # stored last
    assert values[sim_id] == want
    assert values[state.sim["masked"].sim_id]["p50"] == state.sim["masked"].p50
