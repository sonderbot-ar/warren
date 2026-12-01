"""Revenue by product, segment and region (backlog #472): loading, axes, the split, Q4, reads."""

from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as st

from domains.fundamentals import revenue_parts as rp
from domains.fundamentals.fsn_client import Filtered
from domains.fundamentals.revenue_parts import (
    Period,
    Row,
    axis_view,
    derive_q4,
    find_split,
    load_file,
    revenue_parts,
    revenue_parts_series,
    shown_axis,
    subtotal_of,
)
from shared_kernel.database import apply_migrations, get_db_connection

M = 1_000_000
REV = "us-gaap:Revenues"
CONTRACT = "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"
CIK = "0000320193"


@pytest.fixture
def conn(tmp_path):
    with get_db_connection(tmp_path / "w.db") as c:
        apply_migrations(c)
        c.execute(
            "INSERT INTO companies (cik, ticker, name) VALUES (?, 'AAPL', 'Apple Inc.')", (CIK,)
        )
        yield c


def row(accession, segments, value, *, end="2019-09-30", quarters=4, filed="2019-10-31",
        tag=CONTRACT, decimals=-6, form="10-K"):  # fmt: skip
    return Row(
        CIK, accession, form, date.fromisoformat(filed), tag, date.fromisoformat(end), quarters,
        segments, value * M, decimals,
    )  # fmt: skip


# -- axes ---------------------------------------------------------------------------------------


def test_shown_axes():
    assert shown_axis("ProductOrService=IPhone;") == ("ProductOrService", "IPhone")
    assert shown_axis("BusinessSegments=Europe;ConsolidationItems=OperatingSegments;") == (
        "BusinessSegments",
        "Europe",
    )
    assert shown_axis("ConsolidationItems=OperatingSegments;BusinessSegments=Europe;") == (
        "BusinessSegments",
        "Europe",
    )
    # left out: other axes, ConsolidationItems alone, any other pair
    assert shown_axis("ConsolidationItems=MaterialReconcilingItems;") is None
    assert shown_axis("ScheduleOfEquityMethodInvestmentEquityMethodInvesteeName=OpenAI;") is None
    assert shown_axis("BusinessSegments=Europe;ProductOrService=IPhone;") is None
    assert shown_axis("BusinessSegments=Europe;ConsolidationItems=IntersegmentElimination;") is None


# -- the split ----------------------------------------------------------------------------------

APPLE_FY2019 = {
    "IPhone": 142381 * M,
    "Mac": 25740 * M,
    "IPad": 21280 * M,
    "WearablesHomeandAccessories": 24482 * M,
    "Service": 46291 * M,
    "Product": 213883 * M,
}


def test_apple_products_finest_split_and_product_as_subtotal():
    split = find_split(APPLE_FY2019, 260174 * M, -6)
    assert split == ["IPad", "IPhone", "Mac", "Service", "WearablesHomeandAccessories"]
    parts = {m: APPLE_FY2019[m] for m in split}
    assert subtotal_of(APPLE_FY2019["Product"], parts, -6) == [
        "IPad",
        "IPhone",
        "Mac",
        "WearablesHomeandAccessories",
    ]


def test_microsoft_lines_win_over_product_and_services():
    lines = {
        f"Line{i}": v * M for i, v in enumerate([33165, 27778, 14631, 8407, 2108, 5337, 3551, 5379])
    }  # noqa: E501
    total = sum(lines.values())
    assert total == 100356 * M
    lines["Product"] = 15000 * M
    lines["ServiceOther"] = total - 15000 * M  # Product + ServiceOther is the total too
    split = find_split(lines, total, -6)
    assert split == sorted(k for k in lines if k.startswith("Line"))


def test_no_split_and_rounding_edge():
    assert find_split({"A": 10 * M, "B": 20 * M}, 35 * M, -6) is None
    # 3 members and the total: up to 4 half-millions of rounding is accepted, not more
    three = {"A": 1 * M, "B": 1 * M, "C": 1 * M}
    assert find_split(three, 3 * M + 2 * M + 1, -6) is None
    assert find_split(three, 3 * M + 2 * M, -6) == ["A", "B", "C"]
    assert find_split({"A": 1.0, "B": 2.0}, 3.0, None) == ["A", "B"]  # exact figures


@given(
    st.dictionaries(
        st.text("abcdef", min_size=1, max_size=3),
        st.integers(min_value=-(10**6), max_value=10**6),
        min_size=1,
        max_size=8,
    ),
    st.integers(min_value=-(10**7), max_value=10**7),
)
def test_any_chosen_split_adds_up_within_the_stated_tolerance(members, total):
    values = {k: v * M for k, v in members.items()}
    split = find_split(values, total * M, -6)
    if split is not None:
        assert abs(sum(values[m] for m in split) - total * M) <= 0.5 * M * (len(split) + 1)
        assert len(split) == len(set(split))


# -- one filing per axis, its own tag and total -------------------------------------------------


def test_newest_filing_wins_and_its_tag_has_the_most_members():
    rows = [
        row("old", "", 100),
        row("old", "BusinessSegments=A;", 60),
        row("old", "BusinessSegments=B;", 40),
        # a recast filed later: three members on the contract tag, Revenues total beside it
        row("new", "", 103, tag=REV, filed="2020-10-30"),
        row("new", "", 100, filed="2020-10-30"),
        row("new", "BusinessSegments=A;", 50, filed="2020-10-30"),
        row("new", "BusinessSegments=B;", 30, filed="2020-10-30"),
        row("new", "BusinessSegments=C;", 20, filed="2020-10-30"),
        row("new", "BusinessSegments=A;", 53, tag=REV, filed="2020-10-30"),
    ]
    view = axis_view(rows, "BusinessSegments")
    assert view.filing.accession_no == "new"
    assert view.tag == CONTRACT and view.total == 100 * M
    assert view.members == {"A": 50 * M, "B": 30 * M, "C": 20 * M}
    assert axis_view(rows, "Geographical") is None


def test_two_axis_operating_segments_rows_count_and_one_axis_wins():
    rows = [
        row("f", "", 100),
        row("f", "BusinessSegments=A;ConsolidationItems=OperatingSegments;", 70),
        row("f", "BusinessSegments=B;ConsolidationItems=OperatingSegments;", 30),
        row("f", "BusinessSegments=A;", 70),
        row("f", "ConsolidationItems=OperatingSegments;", 100),  # not shown
    ]
    view = axis_view(rows, "BusinessSegments")
    assert view.members == {"A": 70 * M, "B": 30 * M}
    assert view.notes == []
    disagree = rows + [row("f", "BusinessSegments=B;", 31)]
    assert axis_view(disagree, "BusinessSegments").notes[0]["code"] == "member_forms_disagree"


# -- Q4 -----------------------------------------------------------------------------------------


def _quarter(acc, end, a, b, filed, tag=CONTRACT):
    return [
        row(acc, "", a + b, end=end, quarters=1, filed=filed, form="10-Q", tag=tag),
        row(acc, "BusinessSegments=A;", a, end=end, quarters=1, filed=filed, form="10-Q", tag=tag),
        row(acc, "BusinessSegments=B;", b, end=end, quarters=1, filed=filed, form="10-Q", tag=tag),
    ]


def _year(acc="k", a=100, b=60, filed="2019-10-31"):
    return [
        row(acc, "", a + b, filed=filed),
        row(acc, "BusinessSegments=A;", a, filed=filed),
        row(acc, "BusinessSegments=B;", b, filed=filed),
    ]


QUARTERS = [
    _quarter("q1", "2018-12-31", 30, 10, "2019-01-30"),
    _quarter("q2", "2019-03-31", 20, 15, "2019-05-01"),
    _quarter("q3", "2019-06-30", 25, 15, "2019-07-31"),
]


def test_q4_is_the_year_less_three_quarters():
    view, code = derive_q4(_year(), QUARTERS, "BusinessSegments")
    assert code is None and view.derived
    assert view.members == {"A": 25 * M, "B": 20 * M}
    assert view.total == 45 * M
    assert view.filing.accession_no == "k"


def test_q4_unchanged_comparative_is_fine_but_a_recast_is_refused():
    same = [*QUARTERS[0], *_quarter("q1next", "2018-12-31", 30, 10, "2020-01-29")]
    view, code = derive_q4(_year(), [same, *QUARTERS[1:]], "BusinessSegments")
    assert code is None
    # the value subtracted and its filing are the newest filing's: the repeat, filed later;
    # the filing that first reported it stays named
    assert [(fp, v.filing.accession_no, v.first_filing.accession_no)
            for fp, v in view.sources] == [
        ("FY", "k", "k"), ("Q1", "q1next", "q1"), ("Q2", "q2", "q2"), ("Q3", "q3", "q3"),
    ]  # fmt: skip
    recast = [*QUARTERS[0], *_quarter("q1next", "2018-12-31", 28, 12, "2020-01-29")]
    assert derive_q4(_year(), [recast, *QUARTERS[1:]], "BusinessSegments") == (None, "q4_recast")


def test_q4_keeps_each_source_view_and_its_notes():
    two_axes = row("q1", "BusinessSegments=A;ConsolidationItems=OperatingSegments;", 31,
                   end="2018-12-31", quarters=1, filed="2019-01-30", form="10-Q")  # fmt: skip
    view, code = derive_q4(_year(), [[two_axes, *QUARTERS[0]], *QUARTERS[1:]], "BusinessSegments")
    assert code is None and view.members == {"A": 25 * M, "B": 20 * M}  # the one-axis 30 wins
    assert [fp for fp, _ in view.sources] == ["FY", "Q1", "Q2", "Q3"]
    q1 = view.sources[1][1]
    assert [n["code"] for n in q1.notes] == ["member_forms_disagree"]
    assert view.notes == []  # the note stays with Q1, where the figure was read


def test_q4_members_and_tags_must_match():
    q3 = [r for r in QUARTERS[2] if "B;" not in r.segments]
    assert derive_q4(_year(), [*QUARTERS[:2], q3], "BusinessSegments") == (
        None,
        "q4_members_differ",
    )
    old_tag = _quarter("q1", "2018-12-31", 30, 10, "2019-01-30", tag="us-gaap:SalesRevenueNet")
    args = (_year(), [old_tag, *QUARTERS[1:]], "BusinessSegments")
    assert derive_q4(*args) == (None, "q4_tags_differ")
    # each split's total is Warren's revenue for its period: the tags measure the same thing
    view, code = derive_q4(*args, [160 * M, 40 * M, 35 * M, 40 * M])
    assert code is None and view.members == {"A": 25 * M, "B": 20 * M}
    assert derive_q4(*args, [160 * M, 41 * M, 35 * M, 40 * M]) == (None, "q4_tags_differ")
    assert derive_q4(_year(), [[], *QUARTERS[1:]], "BusinessSegments") == (
        None,
        "q4_missing_quarter",
    )


# -- loading ------------------------------------------------------------------------------------


def _filtered(name, adsh="0000320193-19-000119", value="260174000000", extra=()):
    nums = [
        {"adsh": adsh, "tag": "Revenues", "version": "us-gaap/2019", "ddate": "20190930",
         "qtrs": "4", "uom": "USD", "dimh": "0x00000000", "iprx": "0", "value": value,
         "dimn": "0", "dcml": "-6"},
        {"adsh": adsh, "tag": "Revenues", "version": "us-gaap/2019", "ddate": "20190930",
         "qtrs": "4", "uom": "USD", "dimh": "0xaa", "iprx": "1", "value": "1",
         "dimn": "1", "dcml": "-6"},
        {"adsh": adsh, "tag": "Revenues", "version": "us-gaap/2019", "ddate": "20190930",
         "qtrs": "4", "uom": "USD", "dimh": "0xaa", "iprx": "0", "value": "142381000000",
         "dimn": "1", "dcml": "INF"},
        *extra,
    ]  # fmt: skip
    return Filtered(
        name=name, url=f"https://example/{name}.zip", sha256="ab" * 32, size=10,
        fetched_at="2026-12-01T00:00:00Z", ciks=[320193], tags=["Revenues"],
        subs=[{"adsh": adsh, "cik": "320193", "form": "10-K", "period": "20190930", "fy": "2019",
               "fp": "FY", "filed": "20191031"}],
        nums=nums, dims=[{"dimhash": "0xaa", "segments": "ProductOrService=IPhone;", "segt": "0"}],
    )  # fmt: skip


def test_load_keeps_the_lowest_iprx_and_is_idempotent(conn):
    assert load_file(conn, _filtered("2019q4_notes")) == 2
    assert load_file(conn, _filtered("2019q4_notes")) == 0
    got = conn.execute(
        "SELECT segments, value, decimals, filed_at, period_end, xbrl_concept, cik "
        "FROM revenue_part_facts ORDER BY segments"
    ).fetchall()
    assert [tuple(r) for r in got] == [
        ("", 260174e6, -6, "2019-10-31", "2019-09-30", REV, CIK),
        ("ProductOrService=IPhone;", 142381e6, None, "2019-10-31", "2019-09-30", REV, CIK),
    ]
    files = conn.execute("SELECT name, rows FROM revenue_part_files").fetchall()
    assert [tuple(f) for f in files] == [("2019q4_notes", 2)]


def test_an_accession_in_two_files_loads_once(conn):
    load_file(conn, _filtered("2019_10_notes"))
    assert load_file(conn, _filtered("2019q4_notes", value="999")) == 0
    sources = conn.execute("SELECT DISTINCT source_file FROM revenue_part_facts").fetchall()
    assert [s[0] for s in sources] == ["2019_10_notes"]


# -- reads, with Warren's own periods -----------------------------------------------------------


def _store(conn, rows):
    conn.execute("INSERT OR IGNORE INTO revenue_part_files VALUES ('t', 'u', 's', 1, 'now', 0)")
    conn.executemany(
        "INSERT INTO revenue_part_facts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 't')",
        [
            (r.cik, r.accession_no, r.form, r.filed_at.isoformat(), r.xbrl_concept,
             r.period_end.isoformat(), r.quarters, r.segments,
             len(rp.parse_segments(r.segments)), r.value, r.decimals)
            for r in rows
        ],
    )  # fmt: skip


@pytest.fixture
def periods(monkeypatch):
    # Apple's FY2019 ended 2019-09-28; the FSN shows 2019-09-30
    got = [
        Period(2019, "Q1", date(2018, 12, 29), 40 * M),
        Period(2019, "Q2", date(2019, 3, 30), 35 * M),
        Period(2019, "Q3", date(2019, 6, 29), 40 * M),
        Period(2019, "Q4", date(2019, 9, 28), 45 * M),
        Period(2019, "FY", date(2019, 9, 28), 160 * M),
    ]
    monkeypatch.setattr(rp, "warren_periods", lambda conn, cik, as_of: got)
    return got


def test_read_a_year_labelled_from_warren_and_point_in_time(conn, periods):
    _store(conn, [*_year(), *_year("recast", 90, 70, filed="2020-10-30")])
    r = revenue_parts(conn, "AAPL", 2019, "FY", "2019-10-31")
    assert r["period"] == "FY2019" and r["period_end"] == "2019-09-28"
    (axis,) = r["axes"]
    assert axis["kind"] == "segment" and axis["qualified_axis"].endswith("SegmentsAxis")
    assert axis["adds_up"] and axis["gap"] == 0
    assert [(m["member"], m["value"], m["in_split"]) for m in axis["members"]] == [
        ("A", 100 * M, True),
        ("B", 60 * M, True),
    ]
    assert axis["filing"]["accession_no"] == "k" and axis["filing"]["filer"] is None
    assert axis["notes"] == []
    later = revenue_parts(conn, "AAPL", 2019, "FY", "2020-10-30")
    assert later["axes"][0]["members"][0]["value"] == 90 * M  # the recast, once filed
    with pytest.raises(rp.RevenuePartsError) as err:
        revenue_parts(conn, "AAPL", 2020, "FY", "2020-10-30")
    assert err.value.code == "no_revenue_period"


def test_read_notes_a_split_total_that_is_not_warren_revenue(conn, periods):
    _store(conn, [r if r.segments else row("k", "", 165) for r in _year()])
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert not axis["adds_up"] and axis["gap"] == 5 * M
    assert axis["notes"] == [
        {
            "code": "total_not_warren_revenue",
            "params": {"tag": CONTRACT, "total": 165 * M, "revenue": 160 * M},
        }
    ]


def test_read_derives_q4_and_the_series_marks_a_member_change(conn, periods):
    _store(conn, [*_year(), *(r for q in QUARTERS for r in q)])
    q4 = revenue_parts(conn, "AAPL", 2019, "Q4", "2019-12-31")
    (axis,) = q4["axes"]
    assert axis["derived"] and axis["adds_up"]
    assert [(m["member"], m["value"], m["derived"]) for m in axis["members"]] == [
        ("A", 25 * M, True),
        ("B", 20 * M, True),
    ]
    # each derived member names the four values and filings it came from (#682)
    assert axis["formula_id"] == "q4_year_less_three_quarters"
    assert [(d["period"], d["sign"], d["total"], d["filing"]["accession_no"])
            for d in axis["derived_from"]] == [
        ("FY2019", 1, 160 * M, "k"), ("FY2019Q1", -1, 40 * M, "q1"),
        ("FY2019Q2", -1, 35 * M, "q2"), ("FY2019Q3", -1, 40 * M, "q3"),
    ]  # fmt: skip
    a = axis["members"][0]["derived_from"]
    assert [(d["period"], d["value"], d["filing"]["form"], d["filing"]["filed_at"]) for d in a] == [
        ("FY2019", 100 * M, "10-K", "2019-10-31"), ("FY2019Q1", 30 * M, "10-Q", "2019-01-30"),
        ("FY2019Q2", 20 * M, "10-Q", "2019-05-01"), ("FY2019Q3", 25 * M, "10-Q", "2019-07-31"),
    ]  # fmt: skip
    for m in axis["members"]:
        assert m["value"] == sum(d["sign"] * d["value"] for d in m["derived_from"])
        # each part names the same tag and filings as the axis's entry for its period
        for part, source in zip(m["derived_from"], axis["derived_from"], strict=True):
            assert part["fiscal_period"] == source["fiscal_period"]
            assert part["tag"] == source["tag"] == CONTRACT
            assert part["filing"] == source["filing"]
            assert part["first_filing"] == source["first_filing"] == source["filing"]
    assert all(d["notes"] == [] for d in axis["derived_from"])
    assert a[1]["filing"]["url"].endswith("/320193/q1/") and a[1]["filing"]["filer"] is None
    fy = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert fy["formula_id"] is None and fy["derived_from"] is None
    assert all(m["derived_from"] is None for m in fy["members"])
    _store(conn, [row("q3b", "BusinessSegments=C;", 1, end="2019-06-30", quarters=1,
                      filed="2019-08-01", form="10-Q")])  # fmt: skip
    series = revenue_parts_series(conn, "AAPL", "2019-12-31", years=1)
    assert [p["period"] for p in series["periods"]] == [
        "FY2019Q1", "FY2019Q2", "FY2019Q3", "FY2019Q4", "FY2019",
    ]  # fmt: skip
    assert series["member_order"] == {"BusinessSegments": ["A", "B", "C"]}
    assert {
        "code": "members_change",
        "params": {
            "axis": "BusinessSegments",
            "period": "FY2019Q3",
            "previous_period": "FY2019Q2",
            "added": ["C"],
            "removed": ["A", "B"],
        },
    } in series["notes"]
    # a later filing changed Q3's split, so Q4 is no longer derived from it
    assert series["periods"][3]["notes"] == [
        {"code": "q4_recast", "params": {"axis": "BusinessSegments"}}
    ]


def test_without_a_split_a_subtotal_is_not_counted_twice_and_too_many_members(conn, periods):
    year = [
        row("k", "", 170),
        row("k", "ProductOrService=A;", 100),
        row("k", "ProductOrService=B;", 60),
        row("k", "ProductOrService=Goods;", 160),  # A + B
    ]
    _store(conn, year)
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert not axis["adds_up"] and axis["gap"] == 10 * M  # 170 − (100 + 60), Goods left out
    goods = next(m for m in axis["members"] if m["member"] == "Goods")
    assert goods["subtotal_of"] == ["A", "B"] and not goods["in_split"]


def test_more_than_twenty_members_are_not_searched(conn, periods):
    many = [row("k", "", 210)] + [row("k", f"BusinessSegments=M{i:02d};", 10) for i in range(21)]
    _store(conn, many)
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert not axis["adds_up"] and len(axis["members"]) == 21
    assert {"code": "too_many_members", "params": {"members": 21}} in axis["notes"]
    assert all(m["subtotal_of"] == [] for m in axis["members"])


def test_the_default_date_is_the_last_day_ended_in_new_york(conn, periods):
    _store(conn, _year())
    r = revenue_parts(conn, "AAPL", 2019, "FY")  # the real clock, with its time zone
    assert date.fromisoformat(r["as_of"]) > date(2026, 1, 1)
    assert revenue_parts_series(conn, "AAPL", years=1)["as_of"] == r["as_of"]
