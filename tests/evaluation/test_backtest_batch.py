"""The backtest batch, its reproduce check and its report, on Test Corp (M8 Step 3)."""

import json

import pytest

from domains.evaluation import backtest_report
from domains.evaluation.__main__ import main
from domains.evaluation.backtest_batch import reproduce_batch, run_backtest
from domains.evaluation.harness import EvaluationError
from tests.evaluation.test_harness import TODAY, case
from tests.evaluation.test_llm_variants import answer, proposal, stored_set

N = 400


def two_sets(conn):
    run_id, _ = stored_set(conn, answer(proposal()))
    stored_set(conn, answer(proposal(driver="operating_margin", direction="up")), "masked",
               run_id=run_id)  # fmt: skip
    return run_id


def backtest(conn):
    return run_backtest(conn, [case()], "sha", actuals_as_of=TODAY, today=TODAY, n_samples=N)


def test_a_batch_scores_five_variants_on_the_sets_run_and_records_its_inputs(company):
    run_id = two_sets(company)
    batch = backtest(company)
    variants = {r[0] for r in company.execute(
        "SELECT DISTINCT variant FROM eval_results WHERE batch_id = ?", (batch,))}  # fmt: skip
    assert variants == {"baseline", "naive_srw", "llm_named", "llm_masked"}  # no guidance here
    assert {r[0] for r in company.execute("SELECT DISTINCT run_id FROM eval_results")} == {run_id}
    notes = json.loads(company.execute("SELECT notes FROM eval_batches").fetchone()[0])
    assert notes["kind"] == "backtest" and notes["actuals_as_of"] == TODAY.isoformat()
    assert set(notes["sets"][case().case_id]) == {"named", "masked"}
    assert company.execute("SELECT COUNT(*) FROM eval_failures").fetchone()[0] == 0


def test_a_case_without_both_current_sets_fails_with_its_reason(company):
    stored_set(company, answer(proposal()))  # named only
    batch = backtest(company)
    reason = company.execute("SELECT reason FROM eval_failures WHERE batch_id = ?", (batch,))
    assert "no current masked proposal set" in reason.fetchone()[0]


def test_a_stored_batch_reproduces_to_the_cent(company):
    two_sets(company)
    batch = backtest(company)
    sims = company.execute("SELECT COUNT(*) FROM simulations").fetchone()[0]
    check = reproduce_batch(company, batch, [case()])
    assert check.ok, check.mismatches
    assert check.rows_checked == 4 * 2 * 4  # 4 quarters, 2 items, 4 variants
    assert check.simulations_checked == 2
    assert company.execute("SELECT COUNT(*) FROM simulations").fetchone()[0] == sims  # no writes


def test_the_filing_date_is_stored_and_checked_only_where_stored(company):
    two_sets(company)
    batch = backtest(company)
    filed = company.execute(
        "SELECT COUNT(*) FROM eval_results WHERE batch_id = ? AND status = 'ok' "
        "AND actual_filed_at IS NULL",
        (batch,),
    ).fetchone()[0]
    assert filed == 0  # every scored row carries its actual's filing date (M10, migration 0018)
    company.execute("UPDATE eval_results SET actual_filed_at = '2000-01-01' WHERE status = 'ok'")
    company.commit()
    check = reproduce_batch(company, batch, [case()])
    assert any("actual_filed_at: 2000-01-01, now" in m for m in check.mismatches)
    company.execute("UPDATE eval_results SET actual_filed_at = NULL")  # a batch stored before 0018
    company.commit()
    assert reproduce_batch(company, batch, [case()]).ok


def test_an_edited_shock_fails_the_reproduce_check(company):
    two_sets(company)
    batch = backtest(company)
    company.execute(
        "UPDATE shocks SET low = low - 1, base = base - 0.5 WHERE driver = 'revenue_growth'"
    )
    company.commit()
    check = reproduce_batch(company, batch, [case()])
    assert not check.ok
    assert any("no stored simulation" in m or "hash" in m for m in check.mismatches)


def test_an_edited_percentile_fails_the_reproduce_check(company):
    two_sets(company)
    batch = backtest(company)
    company.execute("UPDATE simulation_outputs SET p50 = p50 + 1 WHERE name = 'revenue'")
    company.commit()
    check = reproduce_batch(company, batch, [case()])
    assert not check.ok
    assert any(" forecast: stored" in m for m in check.mismatches)
    assert any("p50: stored" in m for m in check.mismatches)


def test_a_changed_guidance_file_fails_the_reproduce_check(company):
    two_sets(company)
    batch = backtest(company)
    check = reproduce_batch(company, batch, [case()], guidance_sha256="other")
    assert not check.ok and "guidance file hash" in check.mismatches[0]


def test_the_report_holds_the_headline_the_band_caveat_and_every_case(company):
    two_sets(company)
    batch = backtest(company)
    text = backtest_report.render(company, batch)
    assert "## Headline: all cases" in text
    assert "| AI, masked | Revenue |" in text and "| AI, named | EBIT |" in text
    assert "covers only the uncertainty in the size of the shocks" in text
    assert f"| {case().case_id} | guidance | margin up | revenue down |" in text
    assert "Cases dated after the models' training cutoff (2026-06-01): 0 of 1" in text
    assert "without deals" in text and "Items moved in opposite directions" in text


def test_the_cli_runs_the_backtest_and_reproduces_it(company, monkeypatch, tmp_path, capsys):
    two_sets(company)
    import domains.evaluation.__main__ as cli

    class Same:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return company

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(cli, "get_db_connection", Same)
    monkeypatch.setattr(
        cli,
        "run_backtest",
        lambda conn, cases, sha, guides, gsha, actuals_as_of, headline_rule_version: backtest(conn),
    )
    monkeypatch.setattr(cli, "write_report", lambda conn, b: tmp_path / f"{b}.md")
    write = backtest_report.write_report
    monkeypatch.setattr(backtest_report, "write_report", lambda conn, b: write(conn, b, tmp_path))
    cases_file = tmp_path / "cases.csv"
    cases_file.write_text("x")  # hashed only; the cases come from load_cases below
    monkeypatch.setattr(cli, "load_cases", lambda path: [case()])
    assert main(["backtest", "--cases-file", str(cases_file)]) == 0
    out = capsys.readouterr().out
    batch = out.split()[0]
    assert (tmp_path / f"{batch}_backtest.md").exists()
    assert main(["reproduce", "--batch", batch, "--cases-file", str(cases_file)]) == 0
    assert "OK" in capsys.readouterr().out


def test_a_grid_batch_gets_the_grid_sections_and_an_event_batch_does_not(company):
    import dataclasses

    two_sets(company)
    gridded = dataclasses.replace(case(), event_type="grid", selected_because="grid rule: test",
                                  source_url="")  # fmt: skip
    batch = run_backtest(company, [gridded], "sha", actuals_as_of=TODAY, today=TODAY, n_samples=N)
    text = backtest_report.render(company, batch)
    headings = (
        "## Grid cases: the test read for the answer",
        "### Before and after",
        "### The memory test (h1 only)",
        "### First quarter",
        "### Quiet weeks",
    )
    assert all(h in text for h in headings)
    assert "1 grid cases in the batch" in text and "1 scored" in text
    assert "1 grid cases on rule-chosen dates" in text
    assert "events were chosen in hindsight" not in text
    plain = backtest_report.render(company, backtest(company))  # the event row replaces it
    assert "## Grid cases" not in plain
    assert "events were chosen in hindsight as notable; 26 cases is few" in plain


def test_the_grid_limitations_line_counts_failed_cases_too(company):
    # #591: the line said 175 of 176 because it counted only the cases with result rows
    import dataclasses
    from datetime import date

    two_sets(company)
    gridded = dataclasses.replace(case(), event_type="grid", selected_because="grid rule: test",
                                  source_url="")  # fmt: skip
    failing = dataclasses.replace(gridded, case_id="TST_2019-09-30", event_date=date(2019, 9, 30))
    batch = run_backtest(company, [gridded, failing], "sha", actuals_as_of=TODAY, today=TODAY,
                         n_samples=N)  # fmt: skip
    assert company.execute("SELECT case_id FROM eval_failures").fetchone()[0] == failing.case_id
    text = backtest_report.render(company, batch)
    assert "2 grid cases in the batch" in text and "1 failed" in text
    assert "2 grid cases on rule-chosen dates" in text


def test_a_grid_batch_whose_every_case_failed_is_still_read_as_a_grid_batch(company):
    # #594: the grid check read only the cases with result rows, so with none it saw no grid
    import dataclasses
    from datetime import date

    two_sets(company)
    failing = dataclasses.replace(case(), case_id="TST_2019-09-30", event_date=date(2019, 9, 30),
                                  event_type="grid", selected_because="grid rule: test",
                                  source_url="")  # fmt: skip
    batch = run_backtest(company, [failing], "sha", actuals_as_of=TODAY, today=TODAY, n_samples=N)
    n_rows = "SELECT COUNT(*) FROM eval_results WHERE batch_id = ?"
    assert company.execute(n_rows, (batch,)).fetchone()[0] == 0
    text = backtest_report.render(company, batch)
    assert "## Grid cases: the test read for the answer" in text
    assert "1 grid cases in the batch" in text and "0 scored" in text and "1 failed" in text
    assert "1 grid cases on rule-chosen dates" in text
    assert "events were chosen in hindsight" not in text


def test_an_all_failed_event_batch_gets_no_grid_sections(company):
    batch = run_backtest(company, [case()], "sha", actuals_as_of=TODAY, today=TODAY, n_samples=N)
    n_rows = "SELECT COUNT(*) FROM eval_results WHERE batch_id = ?"
    # no proposal sets stored, so the hand-picked case fails
    assert company.execute(n_rows, (batch,)).fetchone()[0] == 0
    text = backtest_report.render(company, batch)
    assert "## Grid cases" not in text and "1 failed" in text


def _quiet(conn, variant, run="run_quiet"):
    """The case classified in `variant` with no event left to propose from (an empty week)."""
    from tests.evaluation.test_llm_variants import CASE_DATE, company_of

    conn.execute(
        "INSERT OR IGNORE INTO event_runs (event_run_id, cik, as_of, tz, params_json, "
        "input_sha256, code_version) VALUES (?, ?, ?, 'America/New_York', '{}', 'x', 'test')",
        (run, company_of(conn, "TST").cik, CASE_DATE.isoformat()),
    )
    conn.execute(
        "INSERT INTO case_llm_status VALUES (?, ?, ?, 0, 0)", (case().case_id, run, variant)
    )
    conn.commit()


def test_a_variant_with_nothing_to_propose_scores_as_no_shock(company):
    from domains.evaluation.backtest_batch import current_sets

    run_id, _ = stored_set(company, answer(proposal()))  # named has a set
    _quiet(company, "masked")
    run, sets = current_sets(company, case())
    assert run == run_id and set(sets) == {"named"}
    batch = backtest(company)
    variants = {r[0] for r in company.execute(
        "SELECT DISTINCT variant FROM eval_results WHERE batch_id = ?", (batch,))}  # fmt: skip
    assert variants == {"baseline", "naive_srw", "llm_named"}  # masked: no rows, the baseline
    assert reproduce_batch(company, batch, [case()]).ok


def test_a_quiet_case_uses_its_pipeline_run_and_an_unclassified_one_still_fails(company):
    from domains.analysis.runs import run_baseline
    from domains.evaluation.backtest_batch import current_sets
    from domains.evaluation.harness import EvaluationError
    from tests.evaluation.test_harness import CHOICES
    from tests.evaluation.test_llm_variants import CASE_DATE

    _quiet(company, "named")
    with pytest.raises(EvaluationError, match="no current masked proposal set"):
        current_sets(company, case())  # masked was never classified: a gap, not an answer
    _quiet(company, "masked")
    with pytest.raises(EvaluationError, match="no finished pipeline run"):
        current_sets(company, case())
    run_id = run_baseline(company, "TST", CASE_DATE, choices=CHOICES, today=TODAY)
    company.execute(
        "INSERT INTO pipeline_runs (pipeline_id, ticker, as_of, variants, review, seed, "
        "n_samples, status, run_id, telemetry_path, code_version) VALUES ('p', 'TST', ?, "
        "'named,masked', 'auto', 1, 100, 'done', ?, 't', 'c')",
        (CASE_DATE.isoformat(), run_id),
    )
    company.commit()
    assert current_sets(company, case()) == (run_id, {})


def test_the_report_shows_changes_of_basis_apart(company):
    """Backlog #162: the section is there, and says none when no quarter is recast."""
    two_sets(company)
    text = backtest_report.render(company, backtest(company))
    assert "## Without changes of basis" in text
    assert "basis than the run (none; cases none)" in text
    assert "without changes of basis Revenue" in text


def test_a_fixed_actuals_date_is_refused_until_it_has_ended():
    """M10: the batch's pre-registered actuals date counts only once that New York day is over."""
    from datetime import UTC, date, datetime

    from domains.evaluation.__main__ import _actuals_as_of

    assert _actuals_as_of(None) is None
    night_of_16th_ny = datetime(2026, 11, 17, 4, 59, tzinfo=UTC)  # 23:59 on the 16th in New York
    with pytest.raises(SystemExit, match="has not ended yet"):
        _actuals_as_of(date(2026, 11, 16), night_of_16th_ny)
    monday_over = datetime(2026, 11, 17, 5, 0, tzinfo=UTC)
    assert _actuals_as_of(date(2026, 11, 16), monday_over) == date(2026, 11, 16)
    assert _actuals_as_of(date(2026, 11, 15), monday_over) == date(2026, 11, 15)


# -- one news reading per batch (backlog #890) -------------------------------------------------

V1, V2 = "1" * 64, "2" * 64


def reading(conn, variant, **params):
    conn.execute(
        "UPDATE event_runs SET params_json = ? WHERE event_run_id = ?",
        (json.dumps(params, sort_keys=True), f"run_{variant}"),
    )
    conn.commit()


@pytest.fixture
def versions(monkeypatch):
    from domains.evaluation import backtest_batch

    monkeypatch.setattr(backtest_batch, "rule_versions", lambda conn: {V1: 1, V2: 2})
    monkeypatch.setattr(backtest_report, "rule_versions", lambda conn: {V1: 1, V2: 2})


def stored_batches(conn):
    return conn.execute("SELECT COUNT(*) FROM eval_batches").fetchone()[0]


def test_a_batch_records_each_cases_headline_rule_and_its_news_reading(company, versions):
    two_sets(company)
    reading(company, "named", headlines_sha256=V1, aliases_sha256="a", jaccard=0.3)
    reading(company, "masked", headlines_sha256=V1, aliases_sha256="a", jaccard=0.3)
    batch = backtest(company)
    notes = json.loads(company.execute("SELECT notes FROM eval_batches").fetchone()[0])
    assert notes["headline_rules"] == {case().case_id: {"named": V1, "masked": V1}}
    assert notes["news_params"] == {"headlines_sha256": V1, "aliases_sha256": "a", "jaccard": 0.3}
    assert "News read under headline rule version 1." in backtest_report.render(company, batch)


def test_a_mix_of_headline_rules_is_refused_and_nothing_is_stored(company, versions):
    two_sets(company)
    reading(company, "named", headlines_sha256=V1)
    reading(company, "masked", headlines_sha256=V2)
    with pytest.raises(EvaluationError) as e:
        backtest(company)
    text = str(e.value)
    assert "read news in 2 ways, differing in the headline rule" in text
    assert f"headline rule version 1: 1 case ({case().case_id})" in text
    assert f"headline rule version 2: 1 case ({case().case_id})" in text
    assert stored_batches(company) == 0
    assert company.execute("SELECT COUNT(*) FROM eval_failures").fetchone()[0] == 0
    assert company.execute("SELECT COUNT(*) FROM eval_results").fetchone()[0] == 0


def test_an_unknown_rule_is_named_by_its_short_hash_and_none_counts_as_a_reading(company):
    two_sets(company)
    reading(company, "named", headlines_sha256="abcdef0123456789" * 4)
    reading(company, "masked")  # a run made without a headline rule
    with pytest.raises(EvaluationError) as e:
        backtest(company)
    assert "headline rule abcdef012345: 1 case" in str(e.value)
    assert "no headline rule: 1 case" in str(e.value)


@pytest.mark.parametrize(
    ("masked", "differs"),
    [
        ({"headlines_sha256": V1, "aliases_sha256": "b", "jaccard": 0.3}, "the alias set"),
        ({"headlines_sha256": V1, "aliases_sha256": "a", "jaccard": 0.4},
         "the clustering parameters jaccard"),
    ],
)  # fmt: skip
def test_a_mix_names_what_differs(company, versions, masked, differs):
    two_sets(company)
    reading(company, "named", headlines_sha256=V1, aliases_sha256="a", jaccard=0.3)
    reading(company, "masked", **masked)
    with pytest.raises(EvaluationError, match=f"differing in {differs}"):
        backtest(company)


def chosen(conn, version):
    return run_backtest(conn, [case()], "sha", actuals_as_of=TODAY, today=TODAY, n_samples=N,
                        headline_rule_version=version)  # fmt: skip


def test_a_chosen_version_scores_its_cases_and_fails_the_others_with_a_reason(company, versions):
    two_sets(company)
    reading(company, "named", headlines_sha256=V1)
    reading(company, "masked", headlines_sha256=V2)
    batch = chosen(company, 2)
    reason = company.execute("SELECT reason FROM eval_failures WHERE batch_id = ?", (batch,))
    assert reason.fetchone()[0] == (
        "read news under headline rule version 1, the batch scores headline rule version 2"
    )
    assert company.execute("SELECT COUNT(*) FROM eval_results").fetchone()[0] == 0
    notes = json.loads(company.execute("SELECT notes FROM eval_batches").fetchone()[0])
    assert notes["sets"] == {} and notes["headline_rules"] == {} and notes["news_params"] is None
    assert "No case read news." in backtest_report.render(company, batch)
    reading(company, "named", headlines_sha256=V2)
    batch = chosen(company, 2)
    assert company.execute(
        "SELECT COUNT(*) FROM eval_failures WHERE batch_id = ?", (batch,)
    ).fetchone()[0] == 0  # fmt: skip
    with pytest.raises(EvaluationError, match="version 3 is not known"):
        chosen(company, 3)


def test_a_quiet_variant_reads_its_latest_event_run(company):
    from domains.evaluation.backtest_batch import news_read

    two_sets(company)
    reading(company, "masked", headlines_sha256=V2)
    named = company.execute("SELECT set_id FROM proposal_sets WHERE variant = 'named'")
    read = news_read(company, case().case_id, {"named": named.fetchone()[0]})
    assert read == {"named": {}, "masked": {"headlines_sha256": V2}}


def test_a_changed_rule_fails_the_reproduce_check_and_old_batches_skip_it(company, versions):
    two_sets(company)
    reading(company, "named", headlines_sha256=V1)
    reading(company, "masked", headlines_sha256=V1)
    batch = backtest(company)
    assert reproduce_batch(company, batch, [case()]).ok
    reading(company, "masked", headlines_sha256=V2)
    check = reproduce_batch(company, batch, [case()])
    assert any("headline rules now" in m for m in check.mismatches)
    reading(company, "masked", headlines_sha256=V1, extra=1)
    check = reproduce_batch(company, batch, [case()])
    assert any("news reading differs" in m for m in check.mismatches)
    reading(company, "masked", headlines_sha256=V1)
    notes = json.loads(company.execute("SELECT notes FROM eval_batches").fetchone()[0])
    del notes["headline_rules"], notes["news_params"]  # a batch stored before #890
    company.execute("UPDATE eval_batches SET notes = ?", (json.dumps(notes),))
    company.commit()
    reading(company, "masked", headlines_sha256=V2)
    assert reproduce_batch(company, batch, [case()]).ok
    assert "Headline rule not recorded (batch made before v0.10.149)." in backtest_report.render(
        company, batch
    )


def test_the_cli_says_a_mix_was_refused(company, monkeypatch, tmp_path):
    import domains.evaluation.__main__ as cli

    two_sets(company)
    reading(company, "named", headlines_sha256=V1)
    reading(company, "masked", headlines_sha256=V2)

    class Same:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return company

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(cli, "get_db_connection", Same)
    monkeypatch.setattr(cli, "_cases", lambda args: [case()])
    cases_file = tmp_path / "cases.csv"
    cases_file.write_text("x")
    with pytest.raises(SystemExit, match="backtest refused: the cases read news in 2 ways"):
        main(["backtest", "--cases-file", str(cases_file), "--actuals-as-of", "2020-06-30"])
    assert stored_batches(company) == 0
