"""Backlog #442 item 1: the grid section's equalities on a restored snapshot (#189 Step 3).

Runs only where `data/warren.db` holds a clean grid batch (a cloud run after
`python -m shared_kernel.snapshot restore`, or a local copy); skipped otherwise, as CI has no
data. The database is opened read-only.
"""

import json
import sqlite3
from datetime import date

import pytest

from domains.evaluation import track_record as T
from domains.evaluation.harness import score
from shared_kernel.config import DB_PATH

TOL = 1e-9


EARLIER = date(2024, 6, 30)  # a day before many actuals were filed, so the cut-off bites


@pytest.fixture(scope="module", params=["actuals_as_of", "earlier"])
def stored(request):
    if not DB_PATH.exists():
        pytest.skip("no restored snapshot in data/")
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    batch_id = T.grid_batch(conn)
    if batch_id is None:
        conn.close()
        pytest.skip("the restored snapshot holds no clean grid batch")
    notes = conn.execute(
        "SELECT notes FROM eval_batches WHERE batch_id = ?", (batch_id,)
    ).fetchone()["notes"]
    on = date.fromisoformat(json.loads(notes)["actuals_as_of"])
    if request.param == "earlier":
        on = EARLIER
    tickers = [
        r["ticker"]
        for r in conn.execute(
            "SELECT DISTINCT c.ticker FROM eval_results r JOIN eval_cases c USING (case_id) "
            "WHERE r.batch_id = ? ORDER BY c.ticker",
            (batch_id,),
        )
    ]
    sections = {t: T.grid_section(conn, t, on, []) for t in tickers}
    yield conn, batch_id, on, sections
    conn.close()


def _ok_baseline(conn, batch_id, on):
    """The batch's (case, horizon) pairs whose baseline revenue and EBIT are both ok and filed
    by `on`, for cases dated before `on`: what the section must show, no more, no less."""
    rows = conn.execute(
        "SELECT r.case_id, r.horizon, r.item, r.status, r.actual_filed_at FROM eval_results r "
        "JOIN eval_cases c USING (case_id) WHERE r.batch_id = ? AND r.variant = ? "
        "AND c.event_date < ?",
        (batch_id, T.BASIS, on.isoformat()),
    ).fetchall()
    ok: dict[tuple[str, int], set[str]] = {}
    for r in rows:
        if r["status"] == "ok" and r["actual_filed_at"] and r["actual_filed_at"] <= on.isoformat():
            ok.setdefault((r["case_id"], r["horizon"]), set()).add(r["item"])
    return {k for k, items in ok.items() if items >= set(T.ITEMS)}


def test_the_rows_are_exactly_the_batchs_scored_baseline_quarters(stored):
    conn, batch_id, on, sections = stored
    shown = {(r.case_id, r.horizon) for s in sections.values() for r in s.rows}
    assert shown == _ok_baseline(conn, batch_id, on)
    assert sum(len(s.rows) for s in sections.values()) == len(shown)


def test_every_miss_equals_the_stored_error(stored):
    conn, batch_id, _, sections = stored
    stored_rows = {
        (r["case_id"], r["variant"], r["item"], r["horizon"]): r
        for r in conn.execute("SELECT * FROM eval_results WHERE batch_id = ?", (batch_id,))
    }
    checked = 0
    for s in sections.values():
        for row in s.rows:
            for item, x in row.items.items():
                base = stored_rows[(row.case_id, T.BASIS, item, row.horizon)]
                assert abs(x.miss - base["error"]) <= TOL
                news = stored_rows.get((row.case_id, T.NEWS_VARIANT, item, row.horizon))
                if news is not None and news["status"] == "ok":
                    assert abs(x.news_miss - news["error"]) <= TOL
                else:
                    assert x.news_from_baseline and x.news_miss == x.miss
                scale = base["actual"] if item == "revenue" else base["actual_revenue"]
                assert x.miss == abs(score(item, base["forecast"], base["actual"], scale)[1])
                checked += 1
    assert checked > 0


def test_every_grid_case_lands_in_exactly_one_group(stored):
    """Each of a company's grid cases dated before the day is shown, not yet scorable, not
    re-scored or failed: one group each, none left over (analyst, #442)."""
    conn, batch_id, on, sections = stored
    for ticker, s in sections.items():
        mine = {
            r["case_id"]
            for r in conn.execute(
                "SELECT case_id FROM eval_cases WHERE event_type = ? AND ticker = ? "
                "AND event_date < ?",
                (T.GRID_EVENT_TYPE, ticker, on.isoformat()),
            )
        }
        groups = [{r.case_id for r in s.rows}] + [
            set(n.params["case_ids"])
            for n in s.notes
            if n.code in ("not_yet_scorable", "grid_cases_not_rescored", "grid_cases_failed")
        ]
        assert sum(len(g) for g in groups) == len(set().union(*groups))
        assert set().union(*groups) == mine


def test_the_newest_batch_rescored_every_earlier_case(stored):
    """A check on the stored data, not an equality: today no case was dropped by a later batch."""
    _, _, _, sections = stored
    for s in sections.values():
        assert "grid_cases_not_rescored" not in [n.code for n in s.notes]
