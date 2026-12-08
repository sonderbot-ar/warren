"""Revenue by product, segment and region (backlog #472): loading, axes, the split, Q4, reads."""

import calendar
import json
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest
from hypothesis import given
from hypothesis import strategies as st

import domains.fundamentals.__main__ as cli
from domains.analysis.reported import LENGTH_NOTE_DAYS
from domains.fundamentals import period_lengths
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
    assert view.cutoff == date(2020, 1, 29) and view.changed_later == []


def test_q4_recast_before_the_year_is_filed_is_refused():
    # a mid-year reorganisation restates Q1 in the Q3 10-Q, before the 10-K: no presentation
    # has all four parts on one basis (Q2 was never restated)
    recast = [*QUARTERS[0], *_quarter("q1r", "2018-12-31", 28, 12, "2019-07-31")]
    assert derive_q4(_year(), [recast, *QUARTERS[1:]], "BusinessSegments") == (None, "q4_recast")


# A reorganisation in FY2020 restates FY2019's quarters in FY2020's 10-Qs and its year in the
# FY2020 10-K (ASC 280-10-50-34).
Q1R = _quarter("q1r", "2018-12-31", 32, 8, "2020-01-29")
Q2R = _quarter("q2r", "2019-03-31", 22, 13, "2020-04-30")
Q3R = _quarter("q3r", "2019-06-30", 27, 13, "2020-07-30")
YEAR_R = _year("kr", 110, 50, filed="2020-10-30")


def _parts(year=(), q1=(), q2=(), q3=(), as_of="2099-12-31"):
    day = date.fromisoformat(as_of)
    parts = [[*_year(), *year], [*QUARTERS[0], *q1], [*QUARTERS[1], *q2], [*QUARTERS[2], *q3]]
    return [[r for r in p if r.filed_at <= day] for p in parts]


def _accessions(view):
    return [(fp, v.filing.accession_no, v.first_filing.accession_no) for fp, v in view.sources]


def test_q4_a_recast_of_q1_alone_keeps_the_first_presentation_and_names_it():
    view, code = derive_q4(*_parts(q1=Q1R)[:1], _parts(q1=Q1R)[1:], "BusinessSegments")
    assert code is None and view.members == {"A": 25 * M, "B": 20 * M}
    assert view.cutoff == date(2019, 10, 31)
    assert _accessions(view) == [("FY", "k", "k"), ("Q1", "q1", "q1"), ("Q2", "q2", "q2"),
                                 ("Q3", "q3", "q3")]  # fmt: skip
    assert [(fp, f.accession_no) for fp, f in view.changed_later] == [("Q1", "q1r")]


def test_q4_a_recast_that_reached_all_four_parts_gives_the_newest_presentation():
    year, *qs = _parts(YEAR_R, Q1R, Q2R, Q3R)
    view, code = derive_q4(year, qs, "BusinessSegments")
    assert code is None and view.members == {"A": 29 * M, "B": 16 * M} and view.total == 45 * M
    assert view.cutoff == date(2020, 10, 30) and view.changed_later == []
    # each split is first given by the filing that restated it
    assert _accessions(view) == [("FY", "kr", "kr"), ("Q1", "q1r", "q1r"), ("Q2", "q2r", "q2r"),
                                 ("Q3", "q3r", "q3r")]  # fmt: skip
    # point in time: before the FY2020 10-K restates the year, the first presentation
    year, *qs = _parts(YEAR_R, Q1R, Q2R, Q3R, as_of="2020-10-29")
    view, code = derive_q4(year, qs, "BusinessSegments")
    assert code is None and view.members == {"A": 25 * M, "B": 20 * M}
    assert view.cutoff == date(2019, 10, 31)
    assert [(fp, f.filed_at.isoformat()) for fp, f in view.changed_later] == [
        ("Q1", "2020-01-29"), ("Q2", "2020-04-30"), ("Q3", "2020-07-30"),
    ]  # fmt: skip


def test_q4_a_recast_that_has_not_reached_q3_does_not_mix_bases():
    year, *qs = _parts(YEAR_R, Q1R, Q2R)  # FY2019 Q3 never restated
    view, code = derive_q4(year, qs, "BusinessSegments")
    assert code is None and view.cutoff == date(2019, 10, 31)
    assert view.members == {"A": 25 * M, "B": 20 * M}
    assert [fp for fp, _ in view.changed_later] == ["FY", "Q1", "Q2"]


def test_q4_a_second_recast_before_the_first_reached_every_part_does_not_mix_bases():
    # Q2 is restated again a fortnight after its first restatement: a new recast, and Q1 has
    # not been filed since, so the newest presentation would mix bases
    q2rr = _quarter("q2rr", "2019-03-31", 24, 11, "2020-05-15")
    year, *qs = _parts(YEAR_R, Q1R, [*Q2R, *q2rr], Q3R)
    view, code = derive_q4(year, qs, "BusinessSegments")
    assert code is None and view.cutoff == date(2019, 10, 31)
    assert view.members == {"A": 25 * M, "B": 20 * M}


def test_q4_members_that_differ_on_the_newest_presentation_fall_back_to_the_first():
    year_c = [*YEAR_R, row("kr", "BusinessSegments=C;", 5, filed="2020-10-30")]
    year, *qs = _parts(year_c, Q1R, Q2R, Q3R)
    view, code = derive_q4(year, qs, "BusinessSegments")
    assert code is None and view.cutoff == date(2019, 10, 31) and set(view.members) == {"A", "B"}
    # with no earlier presentation, the newest cut-off's reason is the code
    q1c = [*QUARTERS[0], row("q1", "BusinessSegments=C;", 1, end="2018-12-31", quarters=1,
                             filed="2019-01-30", form="10-Q")]  # fmt: skip
    assert derive_q4(_year(), [q1c, *QUARTERS[1:]], "BusinessSegments") == (
        None,
        "q4_members_differ",
    )


def test_q4_a_member_below_zero_from_four_positive_values_is_noted():
    year, *qs = _parts(_year("kr", 70, 90, filed="2020-10-30"), Q1R, Q2R, Q3R)
    view, code = derive_q4(year, qs, "BusinessSegments")
    assert code is None and view.members["A"] == -11 * M
    assert view.notes == [
        {"code": "q4_member_below_zero", "params": {"axis": "BusinessSegments", "members": ["A"]}}
    ]
    view, _ = derive_q4(*_parts(YEAR_R, Q1R, Q2R, Q3R)[:1], _parts(YEAR_R, Q1R, Q2R, Q3R)[1:],
                        "BusinessSegments")  # fmt: skip
    assert view.notes == []


def _renamed_quarter(acc, end, a, b, filed, name="A2"):
    return [
        row(acc, "", a + b, end=end, quarters=1, filed=filed, form="10-Q"),
        row(acc, f"BusinessSegments={name};", a, end=end, quarters=1, filed=filed, form="10-Q"),
        row(acc, "BusinessSegments=B;", b, end=end, quarters=1, filed=filed, form="10-Q"),
    ]


def test_q4_a_renamed_member_with_the_same_values_is_a_relabel_not_a_recast():
    # the year is filed with A's new name A2; Q1 and Q2 are filed again under it, values kept;
    # Q3 never is (Caterpillar's Machinery, Power and Energy, FY2025)
    year = [
        row("k", "", 160),
        row("k", "BusinessSegments=A2;", 100),
        row("k", "BusinessSegments=B;", 60),
    ]
    q1 = [*QUARTERS[0], *_renamed_quarter("q1r", "2018-12-31", 30, 10, "2020-01-29")]
    q2 = [*QUARTERS[1], *_renamed_quarter("q2r", "2019-03-31", 20, 15, "2020-04-30")]
    view, code = derive_q4(year, [q1, q2, QUARTERS[2]], "BusinessSegments")
    assert code is None and view.members == {"A2": 25 * M, "B": 20 * M}
    assert view.cutoff == date(2020, 4, 30) and view.changed_later == []
    q3 = view.sources[3][1]
    assert q3.notes == [
        {"code": "member_renamed", "params": {"member": "A2", "filed_as": "A", "respelled": False}}
    ]
    assert view.sources[1][1].notes == []  # Q1 is read under the new name as filed
    # a dropped member with the others unchanged is a relabel too; an ambiguous pair is not a
    # rename (two dropped members of the same value)
    twin = [row("q", "BusinessSegments=A;", 5, end="2018-12-31", quarters=1, filed="2019-01-30",
                form="10-Q"), row("q", "BusinessSegments=C;", 5, end="2018-12-31", quarters=1,
                filed="2019-01-30", form="10-Q"), row("q2", "BusinessSegments=D;", 5,
                end="2018-12-31", quarters=1, filed="2019-05-01", form="10-Q")]  # fmt: skip
    assert rp._renames([rp._history(twin, "BusinessSegments")]) == {}


def test_q4_limit_a_second_recast_in_a_parts_first_filing_since_the_first_is_not_seen():
    # The known limit (design doc, rule 5): a second reorganisation first shown in Q2's first
    # filing since the first one looks like the first reaching Q2. Q1 stays on the first
    # basis, the other three on the second, with no note. Pinned so a fix (#685's nine-month
    # check) changes this test on purpose.
    q2 = _quarter("q2s", "2019-03-31", 18, 17, "2020-04-30")
    q3 = _quarter("q3s", "2019-06-30", 22, 18, "2020-07-30")
    year, *qs = _parts(_year("ks", 90, 70, filed="2020-10-30"), Q1R, q2, q3)
    view, code = derive_q4(year, qs, "BusinessSegments")
    assert code is None and view.cutoff == date(2020, 10, 30)
    assert view.members == {"A": 18 * M, "B": 27 * M}
    assert view.notes == [] and view.changed_later == []


def test_q4_a_later_relabel_alone_is_not_an_earlier_presentation():
    # the quarters and year are filed again under a new name with the same values: the quarter
    # is on the newest presentation, read under the new name, with no note
    year = [*_year(), row("k2", "", 160, filed="2020-10-30"),
            row("k2", "BusinessSegments=A2;", 100, filed="2020-10-30"),
            row("k2", "BusinessSegments=B;", 60, filed="2020-10-30")]  # fmt: skip
    q1 = [*QUARTERS[0], *_renamed_quarter("q1r", "2018-12-31", 30, 10, "2020-01-29")]
    view, code = derive_q4(year, [q1, *QUARTERS[1:]], "BusinessSegments")
    assert code is None and view.changed_later == []
    assert view.members == {"A2": 25 * M, "B": 20 * M}


def test_q4_a_zero_member_is_no_evidence_of_a_rename():
    zero = [row("q", "BusinessSegments=A;", 0, end="2018-12-31", quarters=1, filed="2019-01-30",
                form="10-Q"), row("q", "BusinessSegments=B;", 5, end="2018-12-31", quarters=1,
                filed="2019-01-30", form="10-Q"), row("q2", "BusinessSegments=C;", 0,
                end="2018-12-31", quarters=1, filed="2019-05-01", form="10-Q"),
            row("q2", "BusinessSegments=B;", 5, end="2018-12-31", quarters=1, filed="2019-05-01",
                form="10-Q")]  # fmt: skip
    assert rp._renames([rp._history(zero, "BusinessSegments")]) == {}


def test_q4_small_differences_each_within_rounding_add_up_to_a_change():
    # 30.0 -> 30.4 -> 30.8 (rounding to millions: half a unit is 0.5M); against the first view
    # the third filing is a change, so the newest presentation is not the unchanged one
    drift = [*QUARTERS[0], *_quarter("q1a", "2018-12-31", 30.4, 10, "2020-01-29"),
             *_quarter("q1b", "2018-12-31", 30.8, 10, "2020-03-01")]  # fmt: skip
    view, code = derive_q4(_year(), [drift, *QUARTERS[1:]], "BusinessSegments")
    assert code is None and view.cutoff == date(2020, 1, 29)
    assert [(fp, f.accession_no) for fp, f in view.changed_later] == [("Q1", "q1b")]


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


def _unknown(dimh="0xbb", ddate="20190930", iprx="0", tag="Revenues"):
    return {"adsh": "0000320193-19-000119", "tag": tag, "version": "us-gaap/2019",
            "ddate": ddate, "qtrs": "4", "uom": "USD", "dimh": dimh, "iprx": iprx,
            "value": "5", "dimn": "1", "dcml": "-6"}  # fmt: skip


def _skips(conn):
    return [
        tuple(r)
        for r in conn.execute(
            "SELECT source_file, cik, filed_at, period_end, quarters, reason, rows "
            "FROM revenue_part_skips ORDER BY period_end"
        )
    ]


def test_rows_with_unknown_axes_are_counted_not_stored(conn):
    extra = [_unknown(), _unknown(iprx="1"), _unknown("0xcc"), _unknown(ddate="20180930")]
    assert load_file(conn, _filtered("2019q4_notes", extra=extra)) == 2  # as before
    expected = [
        ("2019q4_notes", CIK, "2019-10-31", "2018-09-30", 4, "unknown_dimensions", 1),
        ("2019q4_notes", CIK, "2019-10-31", "2019-09-30", 4, "unknown_dimensions", 2),
    ]  # the iprx repeat counts once, two hashes twice
    assert _skips(conn) == expected
    load_file(conn, _filtered("2019q4_notes", extra=extra))
    assert _skips(conn) == expected  # a reload gives the same counts
    stored = conn.execute("SELECT COUNT(*) FROM revenue_part_facts").fetchone()[0]
    assert stored == 2


def test_a_filing_counted_in_two_files_counts_once(conn, periods):
    _store(conn, [row("k", "", 160)])
    conn.execute("INSERT INTO revenue_part_files VALUES ('t2', 'u', 's', 1, 'now', 0)")
    _skip(conn, "k", "2019-09-30", 3)
    conn.execute(
        "INSERT INTO revenue_part_skips VALUES ('t2', ?, 'k', '2019-10-31', '2019-09-30', 4, "
        "'unknown_dimensions', 3)",
        (CIK,),
    )
    r = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")
    assert r["not_read"] == {"unknown_dimension_rows": 3}


def test_an_accession_from_another_file_adds_no_count(conn):
    load_file(conn, _filtered("2019_10_notes"))
    load_file(conn, _filtered("2019q4_notes", extra=[_unknown()]))
    assert _skips(conn) == []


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
            "code": "split_not_reconciled",  # #680 item 6: no reconciling item is filed
            "params": {
                "axis": "BusinessSegments",
                "reason": "no_items_filed",
                "gap": 5 * M,
                "members_sum": 160 * M,
                "allowance_per_figure": 0.5 * M,  # #703: the band, half a unit per figure
                "total": 165 * M,
                "gap_share": 5 / 165,
                "items_filed": [],
                "unread_members": [],
                "items_dropped": [],
            },
        },
        {
            "code": "total_not_warren_revenue",
            "params": {"tag": CONTRACT, "total": 165 * M, "revenue": 160 * M},
        },
    ]
    assert axis["reconciled"] is False and axis["reconciling_items"] == []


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


def test_the_newest_split_is_read_from_its_own_period_not_its_comparatives(conn, periods):
    # #722 item 1: a 10-K repeats earlier years; a member filed only for a comparative year
    # (C, FY2018) is not one of the newest split's members
    k2020 = {"filed": "2020-10-30"}
    _store(conn, [
        *_year(), *(r for q in QUARTERS for r in q),
        row("k2020", "", 170, end="2020-09-30", **k2020),
        row("k2020", "BusinessSegments=A;", 110, end="2020-09-30", **k2020),
        row("k2020", "BusinessSegments=B;", 60, end="2020-09-30", **k2020),
        row("k2020", "", 160, **k2020),
        row("k2020", "BusinessSegments=A;", 100, **k2020),
        row("k2020", "BusinessSegments=B;", 60, **k2020),
        row("k2020", "", 150, end="2018-09-30", **k2020),
        row("k2020", "BusinessSegments=A;", 90, end="2018-09-30", **k2020),
        row("k2020", "BusinessSegments=C;", 60, end="2018-09-30", **k2020),
    ])  # fmt: skip
    axis = revenue_parts(conn, "AAPL", 2019, "Q4", "2020-11-30")["axes"][0]
    assert axis["derived"] and {m["member"] for m in axis["members"]} == {"A", "B"}
    assert axis["presentation"]["members_match_newest"] is True
    rows = [*_year("k2020"), row("k2020", "BusinessSegments=C;", 5, end="2018-09-30")]
    assert {r.segments for r in rp._own_period_rows(rows, "BusinessSegments", "k2020")} == {
        "", "BusinessSegments=A;", "BusinessSegments=B;",
    }  # fmt: skip
    assert rp._own_period_rows(rows, "ProductOrService", "k2020") == []


def test_read_says_which_presentation_a_derived_q4_comes_from(conn, periods):
    _store(conn, [*_year(), *(r for q in QUARTERS for r in q)])
    axis = revenue_parts(conn, "AAPL", 2019, "Q4", "2019-12-31")["axes"][0]
    assert axis["presentation"] == {
        "as_of": "2019-10-31", "changed_later": [], "members_match_newest": True,
    }  # fmt: skip
    assert [n["code"] for n in axis["notes"]] == []
    # next year's first 10-Q restates Q1 with a new member: Q4 stays on the first presentation
    _store(conn, [*Q1R, row("q1r", "BusinessSegments=C;", 1, end="2018-12-31", quarters=1,
                            filed="2020-01-29", form="10-Q")])  # fmt: skip
    axis = revenue_parts(conn, "AAPL", 2019, "Q4", "2020-02-28")["axes"][0]
    assert axis["presentation"]["as_of"] == "2019-10-31"
    assert axis["presentation"]["members_match_newest"] is False  # the newest split has C
    (later,) = axis["presentation"]["changed_later"]
    assert later["period"] == "FY2019Q1" and later["filing"]["accession_no"] == "q1r"
    assert later["filing"]["filed_at"] == "2020-01-29"
    assert {
        "code": "q4_earlier_presentation",
        "params": {
            "axis": "BusinessSegments",
            "as_of": "2019-10-31",
            "periods": [{"fiscal_period": "Q1", "period": "FY2019Q1", "filed_at": "2020-01-29"}],
        },
    } in axis["notes"]
    # each part is still the first presentation's (#682's parts use the cut-off views)
    assert [d["filing"]["accession_no"] for d in axis["derived_from"]] == ["k", "q1", "q2", "q3"]
    fy = revenue_parts(conn, "AAPL", 2019, "FY", "2020-02-28")["axes"][0]
    assert fy["presentation"] is None


def test_read_a_derived_total_within_four_half_units_is_warren_revenue(conn, periods):
    # four figures rounded to millions: a derived total 1.5M off is rounding, not a gap
    periods[3] = Period(2019, "Q4", date(2019, 9, 28), 46.5 * M)
    _store(conn, [*_year(), *(r for q in QUARTERS for r in q)])
    axis = revenue_parts(conn, "AAPL", 2019, "Q4", "2019-12-31")["axes"][0]
    assert [n["code"] for n in axis["notes"]] == []
    periods[3] = Period(2019, "Q4", date(2019, 9, 28), 47.5 * M)
    axis = revenue_parts(conn, "AAPL", 2019, "Q4", "2019-12-31")["axes"][0]
    assert [n["code"] for n in axis["notes"]] == ["total_not_warren_revenue"]


def _goods_year(acc, goods, *, end="2019-09-30", filed="2019-10-31", parts=("A", "B")):
    values = {"A": 100, "B": 60}
    return [
        row(acc, "", 170, end=end, filed=filed),
        *(row(acc, f"ProductOrService={m};", values[m], end=end, filed=filed) for m in parts),
        row(acc, "ProductOrService=Goods;", goods, end=end, filed=filed),
    ]


def _subtotal_notes(axis):
    return [n for n in axis["notes"] if n["code"] == "subtotal_not_confirmed"]


LAST_YEAR = {"end": "2018-09-30", "filed": "2018-11-05"}


def _goods(axis):
    goods = next(m for m in axis["members"] if m["member"] == "Goods")
    # the invariant the app relies on: parts listed exactly when the subtotal is confirmed
    for m in axis["members"]:
        confirmed = bool(m["subtotal_check"] and m["subtotal_check"]["confirmed"])
        assert bool(m["subtotal_of"]) == confirmed
    return goods


def test_a_subtotal_that_holds_in_another_year_is_not_counted_twice(conn, periods):
    _store(conn, [*_goods_year("k", 160), *_goods_year("k18", 160, **LAST_YEAR)])
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert not axis["adds_up"] and axis["gap"] == 10 * M  # 170 − (100 + 60), Goods left out
    goods = _goods(axis)
    assert goods["subtotal_of"] == ["A", "B"] and not goods["in_split"]
    assert goods["subtotal_check"] == {"confirmed": True, "periods_held": 1, "periods_failed": 0}
    assert _subtotal_notes(axis) == []


def test_a_one_period_match_is_not_a_subtotal(conn, periods):
    # #680 item 3: with nothing else filed, Goods = A + B may be chance, so it counts in the gap
    _store(conn, _goods_year("k", 160))
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert not axis["adds_up"] and axis["gap"] == -150 * M  # 170 − (100 + 60 + 160)
    goods = _goods(axis)
    assert goods["subtotal_of"] == []
    assert goods["subtotal_check"] == {"confirmed": False, "periods_held": 0, "periods_failed": 0}
    assert _subtotal_notes(axis) == [
        {
            "code": "subtotal_not_confirmed",
            "params": {
                "axis": "ProductOrService",
                "member": "Goods",
                "parts": ["A", "B"],
                "periods_held": 0,
                "periods_failed": 0,
                "first_failed": None,
            },
        }
    ]


def test_a_match_that_fails_in_another_period_is_chance(conn, periods):
    # Microsoft FY2023 Q1: Product = five product lines within 1M, and in no other quarter
    _store(conn, [
        *_goods_year("k", 160),
        *_goods_year("k18", 150, **LAST_YEAR),  # 150 is not 100 + 60
        *_goods_year("k17", 160, end="2017-09-30", filed="2017-11-03"),  # held once before
    ])  # fmt: skip
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    goods = _goods(axis)
    assert goods["subtotal_check"] == {"confirmed": False, "periods_held": 1, "periods_failed": 1}
    assert axis["gap"] == -150 * M
    (note,) = _subtotal_notes(axis)
    assert note["params"]["first_failed"] == {
        "period_end": "2018-09-30",
        "quarters": 4,
        "accession_no": "k18",
    }


def test_a_period_missing_a_part_is_not_counted(conn, periods):
    _store(conn, [*_goods_year("k", 160), *_goods_year("k18", 999, parts=("A",), **LAST_YEAR)])
    goods = _goods(revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0])
    assert goods["subtotal_check"] == {"confirmed": False, "periods_held": 0, "periods_failed": 0}


def test_a_period_filed_after_the_date_is_not_evidence(conn, periods):
    later = _goods_year("k20", 160, end="2020-09-30", filed="2020-10-30")
    _store(conn, [*_goods_year("k", 160), *later])
    before = _goods(revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0])
    assert before["subtotal_check"]["confirmed"] is False
    after = _goods(revenue_parts(conn, "AAPL", 2019, "FY", "2020-12-31")["axes"][0])
    assert after["subtotal_check"]["confirmed"] is True


def test_a_derived_q4_is_checked_against_filed_periods_and_is_never_evidence(conn, periods):
    quarters = [
        ("q1", "2018-12-31", "2019-01-30", 30, 10),
        ("q2", "2019-03-31", "2019-05-01", 20, 15),
        ("q3", "2019-06-30", "2019-07-31", 25, 15),
    ]
    rows = [
        row("k", "ProductOrService=A;", 100),
        row("k", "ProductOrService=B;", 60),
        row("k", "ProductOrService=Goods;", 160),
        row("k", "", 160),
    ]
    for acc, end, filed, a, b in quarters:
        kw = {"end": end, "filed": filed, "quarters": 1, "form": "10-Q"}
        rows += [
            row(acc, "ProductOrService=A;", a, **kw),
            row(acc, "ProductOrService=B;", b, **kw),
            row(acc, "ProductOrService=Goods;", a + b, **kw),
            row(acc, "", a + b, **kw),
        ]
    _store(conn, rows)
    q4 = revenue_parts(conn, "AAPL", 2019, "Q4", "2019-12-31")["axes"][0]
    assert q4["derived"]
    goods = _goods(q4)
    # Q4 is the year less three quarters: its own match is checked against the four filed ones
    assert goods["subtotal_check"] == {"confirmed": True, "periods_held": 4, "periods_failed": 0}
    year = _goods(revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0])
    # the year is in its split, so Goods is outside it and checked against Q1–Q3 only
    assert year["subtotal_check"] == {"confirmed": True, "periods_held": 3, "periods_failed": 0}


def test_a_renamed_part_leaves_no_evidence_and_says_so(conn, periods):
    # a real subtotal whose part was named otherwise last year (Walmart's SamsClub, later
    # SamsClubSegment): no other period reports all its parts, so it is not confirmed (#680)
    last = [
        row("k18", "", 170, **LAST_YEAR),
        row("k18", "ProductOrService=A;", 100, **LAST_YEAR),
        row("k18", "ProductOrService=OldB;", 60, **LAST_YEAR),
        row("k18", "ProductOrService=Goods;", 160, **LAST_YEAR),
    ]
    _store(conn, [*_goods_year("k", 160), *last])
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    goods = _goods(axis)
    assert goods["subtotal_check"] == {"confirmed": False, "periods_held": 0, "periods_failed": 0}
    assert [n["params"]["member"] for n in _subtotal_notes(axis)] == ["Goods"]


@pytest.mark.parametrize(("off", "holds"), [(0, True), (1.5 * M, True), (1.5 * M + 1, False)])
def test_a_period_holds_within_its_own_allowance(off, holds):
    view = rp.AxisView(
        "ProductOrService", CONTRACT, None, -6, {"A": 100 * M, "B": 60 * M, "G": 160 * M + off},
        row("x", "", 0),
    )  # fmt: skip
    check = rp.subtotal_check("G", ["A", "B"], [rp.FiledPeriod(date(2018, 9, 30), 4, view)])
    assert check["confirmed"] is holds and check["periods_failed"] == (0 if holds else 1)


# -- the rounding allowance beside "adds up" (#680 item 2) --------------------------------------


def test_the_allowance_and_difference_sit_beside_adds_up(conn, periods):
    _store(conn, _year())
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    # two members at -6 and the total: three half-millions
    assert axis["tolerance"] == 1.5 * M and axis["split_difference"] == 0
    assert axis["tolerance_basis"] == "filed"


def test_a_coarse_member_widens_the_allowance_pg_fy2025_regions(conn, periods):
    # P&G FY2025 regions: 42,700M + 41,600M against 84,284M, the regions filed at -8
    _store(conn, [
        row("k", "", 84284),
        row("k", "Geographical=US;", 42700, decimals=-8),
        row("k", "Geographical=NonUs;", 41600, decimals=-8),
    ])  # fmt: skip
    region = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert region["adds_up"] and region["decimals"] == -8
    assert region["tolerance"] == 150 * M and region["split_difference"] == -16 * M


def test_an_axis_that_does_not_add_up_has_no_allowance(conn, periods):
    _store(conn, [r if r.segments else row("k", "", 165) for r in _year()])
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert not axis["adds_up"] and axis["tolerance"] is None and axis["split_difference"] is None
    assert axis["tolerance_basis"] is None


def test_a_derived_q4_states_its_allowance(conn, periods):
    _store(conn, [*_year(), *(r for q in QUARTERS for r in q)])
    axis = revenue_parts(conn, "AAPL", 2019, "Q4", "2019-12-31")["axes"][0]
    assert axis["derived"] and axis["tolerance"] == 1.5 * M and axis["split_difference"] == 0
    assert axis["tolerance_basis"] == "derived_one_unit_per_figure"


def _calc11_coarsest(size, decimals):
    """Written apart from the code: each of `size` members and the total may be off by half
    the last rounded digit at the coarsest precision (XBRL Calculations 1.1, round-to-nearest)."""
    return (size + 1) * (10**-decimals) / 2


@pytest.mark.parametrize(
    ("size", "decimals", "expected"),
    [(2, -6, 1.5 * M), (5, -6, 3 * M), (2, -8, 150 * M), (3, -3, 2000), (1, 0, 1.0)],
)
def test_the_allowance_matches_a_hand_worked_formula(size, decimals, expected):
    assert rp.split_tolerance(size, decimals) == expected == _calc11_coarsest(size, decimals)
    assert rp.split_tolerance(2, None) == 1.5  # exact figures: half a dollar each


def test_the_reported_allowance_is_the_edge_find_split_uses():
    apple = {m: v for m, v in APPLE_FY2019.items() if m != "Product"}
    edge = rp.split_tolerance(5, -6)
    assert find_split(apple, 260174 * M + edge, -6) is not None
    assert find_split(apple, 260174 * M + edge + 1, -6) is None


def test_more_than_twenty_members_are_not_searched(conn, periods):
    many = [row("k", "", 210)] + [row("k", f"BusinessSegments=M{i:02d};", 10) for i in range(21)]
    _store(conn, many)
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert not axis["adds_up"] and len(axis["members"]) == 21
    assert {"code": "too_many_members", "params": {"members": 21}} in axis["notes"]
    assert all(m["subtotal_of"] == [] for m in axis["members"])


def test_the_default_date_is_the_last_day_ended_in_new_york(conn, periods):
    _store(conn, _year())
    # 03:00 UTC on Nov 30 is still Nov 29 in New York, so the last ended day is Nov 28
    fixed = lambda: datetime(2026, 11, 30, 3, 0, tzinfo=UTC)  # noqa: E731
    r = revenue_parts(conn, "AAPL", 2019, "FY", now=fixed)
    assert r["as_of"] == "2026-11-28"
    assert revenue_parts_series(conn, "AAPL", years=1, now=fixed)["as_of"] == "2026-11-28"


def test_the_default_clock_is_timezone_aware():
    import inspect

    default = inspect.signature(revenue_parts).parameters["now"].default
    assert default().tzinfo is not None


# -- what is not read (#680 item 4) -------------------------------------------------------------


def _skip(conn, accession, end, rows, filed="2019-10-31", quarters=4):
    conn.execute("INSERT OR IGNORE INTO revenue_part_files VALUES ('t', 'u', 's', 1, 'now', 0)")
    conn.execute(
        "INSERT INTO revenue_part_skips VALUES ('t', ?, ?, ?, ?, ?, 'unknown_dimensions', ?)",
        (CIK, accession, filed, end, quarters, rows),
    )


def test_not_read_counts_the_newest_filings_unknown_axes(conn, periods):
    _store(conn, [*_year(), *_year("recast", 90, 70, filed="2020-10-30")])
    _skip(conn, "k", "2019-09-30", 3)
    _skip(conn, "recast", "2019-09-30", 2, filed="2020-10-30")
    _skip(conn, "k", "2018-09-30", 7)  # another period
    assert revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["not_read"] == {
        "unknown_dimension_rows": 3
    }
    later = revenue_parts(conn, "AAPL", 2019, "FY", "2020-12-31")
    assert later["not_read"] == {"unknown_dimension_rows": 2}  # the recast's, not both


def test_a_period_with_only_unknown_axes_still_counts(conn, periods):
    _store(conn, [row("k", "", 160)])
    _skip(conn, "k", "2019-09-30", 4)
    r = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")
    assert r["axes"] == [] and r["not_read"] == {"unknown_dimension_rows": 4}


def test_rows_outside_fiscal_periods_are_counted_by_period(conn, periods):
    _store(conn, [
        *_year(),
        row("k", "", 50, end="2019-09-23"),  # 5 days from the year end: read, not counted
        row("k", "BusinessSegments=A;", 10, end="2019-10-12"),  # 14 days: no period
        row("k", "", 30, end="2019-10-12"),
        row("q", "", 30, end="2019-10-12", filed="2019-11-05", form="10-Q"),
        row("late", "", 30, end="2017-09-30", filed="2020-01-15"),  # filed after the date
    ])  # fmt: skip
    r = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")
    expected = {
        "rows": 3,
        "filings": 2,
        "periods": [{"period_end": "2019-10-12", "quarters": 4, "rows": 3, "filings": 2}],
    }
    assert r["rows_outside_fiscal_periods"] == expected
    series = revenue_parts_series(conn, "AAPL", "2019-12-31", years=1)
    assert series["rows_outside_fiscal_periods"] == expected
    assert all("not_read" in p for p in series["periods"])


# -- each part's change against a year earlier (#683) ---------------------------------------------


@pytest.fixture
def two_years(monkeypatch):
    got = [
        Period(2018, "FY", date(2018, 9, 29), 150 * M),
        Period(2019, "FY", date(2019, 9, 28), 160 * M),
    ]
    monkeypatch.setattr(rp, "warren_periods", lambda conn, cik, as_of: got)
    return got


def _split(acc, end, filed, total, form="10-K", quarters=4, **members):
    return [
        row(acc, "", total, end=end, filed=filed, form=form, quarters=quarters),
        *(row(acc, f"BusinessSegments={m};", v, end=end, filed=filed, form=form,
              quarters=quarters) for m, v in members.items()),
    ]  # fmt: skip


Y18, Y19 = "2018-09-30", "2019-09-30"


def _change(conn, as_of="2019-12-31"):
    (axis,) = revenue_parts(conn, "AAPL", 2019, "FY", as_of)["axes"]
    return axis, {m["member"]: m["change"] for m in axis["members"]}


def _codes(change):
    return [n["code"] for n in change["notes"]]


def test_a_year_against_the_comparative_column_of_its_own_filing(conn, two_years):
    _store(conn, [
        *_split("k18", Y18, "2018-10-31", 150, A=85, B=65),  # older presentation, not used
        *_split("k19", Y19, "2019-10-31", 160, A=100, B=60),
        *_split("k19", Y18, "2019-10-31", 150, A=80, B=70),
    ])  # fmt: skip
    axis, members = _change(conn)
    change = axis["change"]
    assert change["previous_period"] == "FY2018" and change["same_filing"]
    assert change["previous_filing"]["accession_no"] == "k19"
    assert change["previous_total"] == 150 * M and change["total_change"] == 10 * M
    assert change["total_growth"] == pytest.approx(10 / 150)
    assert change["parts_add_up"] and change["added"] == change["removed"] == []
    a, b = members["A"], members["B"]
    assert (a["previous_value"], a["amount"]) == (80 * M, 20 * M)
    assert a["growth"] == pytest.approx(0.25) and b["growth"] == pytest.approx(-1 / 7)
    assert a["contribution"] == pytest.approx(20 / 150)
    assert a["contribution"] + b["contribution"] == pytest.approx(change["total_growth"])
    assert a["share_of_change"] == pytest.approx(2.0) and b["share_of_change"] == pytest.approx(-1)
    assert a["share_of_change"] + b["share_of_change"] == pytest.approx(1.0)
    # B fell while the total rose, A rose by more than all of it
    assert change["notes"] == [{"code": "offsetting_changes", "params": {"members": ["A", "B"]}}]


def test_a_year_earlier_from_another_filing_with_no_recast_between(conn, two_years):
    _store(conn, [
        *_split("k18", Y18, "2018-10-31", 150, A=80, B=70),
        *_split("k19", Y19, "2019-10-31", 160, A=88, B=72),
    ])  # fmt: skip
    axis, members = _change(conn)
    assert not axis["change"]["same_filing"]
    assert axis["change"]["previous_filing"]["accession_no"] == "k18"
    assert _codes(axis["change"]) == ["previous_from_other_filing"]
    assert axis["change"]["notes"][0]["params"] == {
        "read_on": "2019-10-31", "previous_read_on": "2018-10-31",
    }  # fmt: skip
    assert members["A"]["amount"] == 8 * M and members["B"]["share_of_change"] == pytest.approx(0.2)


def test_a_recast_between_the_two_filings_gives_no_part_changes(conn, two_years):
    # Microsoft fiscal 2025: segments kept their names and moved revenue between them; a
    # quarter filed again after the recast shows it (analyst, design review)
    q1 = "2018-12-31"
    _store(conn, [
        *_split("k18", Y18, "2018-10-31", 150, A=80, B=70),
        *_split("q1", q1, "2019-01-30", 40, form="10-Q", quarters=1, A=30, B=10),
        *_split("q1b", q1, "2019-05-01", 40, form="10-Q", quarters=1, A=20, B=20),
        *_split("k19", Y19, "2019-10-31", 160, A=100, B=60),
    ])  # fmt: skip
    axis, members = _change(conn)
    change = axis["change"]
    assert _codes(change) == ["previous_basis_differs"]
    assert change["notes"][0]["params"]["recasts"] == ["2019-05-01"]
    assert change["total_change"] == 10 * M and not change["parts_add_up"]  # the total still moves
    for m in members.values():
        assert m["previous_value"] is not None
        assert m["amount"] is m["growth"] is m["contribution"] is m["share_of_change"] is None


def test_a_recast_filed_after_the_date_is_not_seen(conn, two_years):
    q1 = "2018-12-31"
    _store(conn, [
        *_split("k18", Y18, "2018-10-31", 150, A=80, B=70),
        *_split("k19", Y19, "2019-10-31", 160, A=100, B=60),
        *_split("q1", q1, "2019-01-30", 40, form="10-Q", quarters=1, A=30, B=10),
        *_split("q1b", q1, "2020-05-01", 40, form="10-Q", quarters=1, A=20, B=20),
        *_split("k20", Y18, "2020-10-30", 150, A=90, B=60),  # the year earlier, refiled later
    ])  # fmt: skip
    axis, members = _change(conn)
    assert _codes(axis["change"]) == ["previous_from_other_filing", "offsetting_changes"]
    assert members["A"]["previous_value"] == 80 * M  # not k20's 90, filed after the date


def test_a_renamed_member_is_compared_under_its_new_name(conn, two_years):
    q1 = "2017-12-31"
    _store(conn, [
        *_split("k18", Y18, "2018-10-31", 150, A=80, Old=70),
        *_split("q", q1, "2018-01-30", 30, form="10-Q", quarters=1, A=20, Old=10),
        *_split("q2", q1, "2019-01-30", 30, form="10-Q", quarters=1, A=20, B=10),  # a relabel
        *_split("k19", Y19, "2019-10-31", 160, A=100, B=60),
    ])  # fmt: skip
    axis, members = _change(conn)
    renamed = {
        "code": "member_renamed",
        "params": {"member": "B", "filed_as": "Old", "respelled": False},
    }
    assert renamed in axis["change"]["notes"]
    assert members["B"]["amount"] == -10 * M and axis["change"]["added"] == []
    assert members["B"]["notes"] == [renamed]
    assert members["A"]["notes"] == [] and axis["change"]["parts_add_up"]


def test_a_new_member_and_a_flat_total(conn, two_years):
    _store(conn, [
        *_split("k19", Y19, "2019-10-31", 160, A=100, B=50, C=10),
        *_split("k19", Y18, "2019-10-31", 160, A=80, B=70, D=10),
    ])  # fmt: skip
    axis, members = _change(conn)
    change = axis["change"]
    assert members["C"] is None and change["added"] == ["C"] and change["removed"] == ["D"]
    assert change["removed_members"] == [{"member": "D", "previous_value": 10 * M}]
    assert change["total_change"] == 0 and change["total_growth"] == 0
    assert _codes(change) == ["total_change_within_rounding", "members_change"]
    assert members["A"]["share_of_change"] is None and members["A"]["contribution"] is not None
    assert not change["parts_add_up"]


def test_a_part_from_zero_has_no_growth(conn, two_years):
    _store(conn, [
        *_split("k19", Y19, "2019-10-31", 160, A=150, B=10),
        *_split("k19", Y18, "2019-10-31", 150, A=150, B=0),
    ])  # fmt: skip
    _, members = _change(conn)
    b = members["B"]
    assert b["amount"] == 10 * M and b["growth"] is None and b["share_of_change"] == 1
    assert b["notes"] == [{"code": "previous_not_positive", "params": {"previous_value": 0}}]


def test_parts_that_do_not_add_up_in_one_period_say_so(conn, two_years):
    _store(conn, [
        *_split("k19", Y19, "2019-10-31", 160, A=100, B=40),  # 20 short: no split
        *_split("k19", Y18, "2019-10-31", 150, A=80, B=70),
    ])  # fmt: skip
    axis, _ = _change(conn)
    assert "split_not_in_both" in _codes(axis["change"]) and not axis["change"]["parts_add_up"]


def test_no_year_earlier_period_or_split(conn, periods, two_years):
    _store(conn, _split("k19", Y19, "2019-10-31", 160, A=100, B=60))
    axis, members = _change(conn)  # FY2018 is a Warren period with no split on the axis
    assert _codes(axis["change"]) == ["no_previous_axis"]
    assert axis["change"]["previous_period"] == "FY2018" and members["A"] is None
    assert axis["notes"] == []  # the axis's own notes are unchanged


def test_the_first_year_has_no_year_earlier(conn, periods):
    _store(conn, _year())
    axis, members = _change(conn)
    assert _codes(axis["change"]) == ["no_previous_period"]
    assert axis["change"]["previous_period"] is None and set(members.values()) == {None}


def test_the_series_reads_the_year_before_its_first_for_the_comparison_only(conn, two_years):
    _store(conn, [
        *_split("k18", Y18, "2018-10-31", 150, A=80, B=70),
        *_split("k19", Y19, "2019-10-31", 160, A=100, B=60),
        *_split("k19", Y18, "2019-10-31", 150, A=80, B=70),
    ])  # fmt: skip
    series = revenue_parts_series(conn, "AAPL", "2019-12-31", years=1)
    (only,) = series["periods"]
    assert only["period"] == "FY2019" and only["axes"][0]["change"]["same_filing"]
    single = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")
    assert only["axes"][0]["change"] == single["axes"][0]["change"]
    full = revenue_parts_series(conn, "AAPL", "2019-12-31", years=2)
    assert _codes(full["periods"][0]["axes"][0]["change"]) == ["no_previous_period"]
    assert full["periods"][1]["axes"][0]["members"] == single["axes"][0]["members"]


def test_the_pair_comes_from_an_older_filing_that_shows_this_split_unchanged(conn, two_years):
    # the year is read from next year's 10-K (its comparative); its own 10-K holds both years
    _store(conn, [
        *_split("k18", Y18, "2018-10-31", 150, A=85, B=65),
        *_split("k19", Y19, "2019-10-31", 160, A=100, B=60),
        *_split("k19", Y18, "2019-10-31", 150, A=80, B=70),
        *_split("k20", Y19, "2020-10-30", 160, A=100, B=60),
    ])  # fmt: skip
    axis, members = _change(conn, "2020-12-31")
    assert axis["filing"]["accession_no"] == "k20"
    assert axis["change"]["same_filing"]
    assert axis["change"]["previous_filing"]["accession_no"] == "k19"
    assert members["A"]["previous_value"] == 80 * M  # k19's column, not k18's 85
    # a later recast of this year: no filing shows the new split beside the year earlier, and
    # the recast lies between the two filings read
    _store(conn, _split("k20b", Y19, "2020-11-02", 160, A=90, B=70))
    axis, members = _change(conn, "2020-12-31")
    assert not axis["change"]["same_filing"] and members["A"]["amount"] is None
    assert axis["change"]["notes"][0]["code"] == "previous_basis_differs"


def _month_end(y, m):
    return date(y, m, calendar.monthrange(y, m)[1])


def test_a_derived_year_earlier_quarter_names_its_four_values(conn, monkeypatch):
    # the app's Fuente panel opens every figure, the year earlier's too (product lead)
    got = [Period(y, fp, _month_end(y if m < 12 else y - 1, m), 0) for y in (2018, 2019)
           for fp, m in (("Q1", 12), ("Q2", 3), ("Q3", 6), ("Q4", 9), ("FY", 9))]  # fmt: skip
    monkeypatch.setattr(rp, "warren_periods", lambda conn, cik, as_of: got)
    rows = []
    for y in (2018, 2019):
        k = 10 * (y - 2018)
        rows += _split(f"k{y}", f"{y}-09-30", f"{y}-10-31", 160 + k, A=100 + k, B=60)
        quarters = ((f"{y - 1}-12-31", 30, 10), (f"{y}-03-31", 20, 15), (f"{y}-06-30", 25, 15))
        for q, (end, a, b) in enumerate(quarters, 1):
            rows += _split(f"q{q}-{y}", end, f"{y}-0{2 * q}-15", a + b, form="10-Q",
                           quarters=1, A=a, B=b)  # fmt: skip
    _store(conn, rows)
    (axis,) = revenue_parts(conn, "AAPL", 2019, "Q4", "2019-12-31")["axes"]
    change = axis["change"]
    assert axis["derived"] and change["same_filing"] is None
    assert change["previous_filing"]["accession_no"] == "k2018"  # the year's, as on `filing`
    assert [d["period"] for d in change["previous_derived_from"]] == [
        "FY2018", "FY2018Q1", "FY2018Q2", "FY2018Q3",
    ]  # fmt: skip
    assert change["previous_presentation"]["as_of"] == "2018-10-31"
    a = next(m for m in axis["members"] if m["member"] == "A")["change"]
    assert a["previous_value"] == 25 * M and a["amount"] == 10 * M
    assert a["previous_value"] == sum(d["sign"] * d["value"] for d in a["previous_derived_from"])
    assert _codes(change)[0] == "previous_from_other_filing"
    assert change["notes"][0]["params"] == {
        "read_on": "2019-10-31",
        "previous_read_on": "2018-10-31",
    }


def test_a_rename_filed_later_leaves_a_table_under_its_old_names_whole(conn, two_years):
    # gatekeeper: Walmart's FY2024 Q1 10-Q gives both years as SamsClubUS; a later filing
    # relabels it SamsClubSegment. The pair from that one table must still match
    q1 = "2019-12-31"
    _store(conn, [
        *_split("k19", Y19, "2019-10-31", 160, A=100, Old=60),
        *_split("k19", Y18, "2019-10-31", 150, A=80, Old=70),
        *_split("q1", q1, "2020-01-30", 40, form="10-Q", quarters=1, A=30, Old=10),
        *_split("q1b", q1, "2020-05-01", 40, form="10-Q", quarters=1, A=30, B=10),  # relabel
    ])  # fmt: skip
    axis, members = _change(conn, "2020-06-30")
    change = axis["change"]
    assert change["same_filing"] and change["added"] == change["removed"] == []
    assert "member_renamed" not in _codes(change) and change["parts_add_up"]
    assert members["Old"]["amount"] == -10 * M and members["Old"]["notes"] == []


# -- #696: renames that cannot apply, and periods of different lengths ---------------------------


def test_two_old_names_renamed_to_one_are_named_in_a_note(conn, two_years):
    # gatekeeper 1 on PR #695: X and Y were each relabelled B in a later filing; FY2018 files
    # both, so neither can take the newest name there, and the note says why
    _store(conn, [
        *_split("q", "2017-12-31", "2018-01-30", 30, form="10-Q", quarters=1, A=20, X=10),
        *_split("qb", "2017-12-31", "2019-01-30", 30, form="10-Q", quarters=1, A=20, B=10),
        *_split("r", "2018-03-31", "2018-04-30", 25, form="10-Q", quarters=1, A=20, Y=5),
        *_split("rb", "2018-03-31", "2019-04-30", 25, form="10-Q", quarters=1, A=20, B=5),
        *_split("k18", Y18, "2018-10-31", 150, A=80, X=40, Y=30),
        *_split("k19", Y19, "2019-10-31", 160, A=100, B=60),
    ])  # fmt: skip
    axis, members = _change(conn)
    change = axis["change"]
    clash = [n for n in change["notes"] if n["code"] == "rename_clash"]
    assert clash == [
        {
            "code": "rename_clash",
            "params": {"newest": "B", "members": ["X", "Y"], "side": "previous"},
        }
    ]
    # each kept as filed: B is new, X and Y are gone, as members_change already said
    assert members["B"] is None and change["added"] == ["B"] and change["removed"] == ["X", "Y"]


def test_an_old_name_filed_beside_its_newest_is_a_clash_on_that_side(conn, two_years):
    _store(conn, [
        *_split("q", "2017-12-31", "2018-01-30", 30, form="10-Q", quarters=1, A=20, Old=10),
        *_split("qb", "2017-12-31", "2018-05-30", 30, form="10-Q", quarters=1, A=20, B=10),
        *_split("k19", Y19, "2019-10-31", 160, A=90, Old=10, B=60),
        *_split("k19", Y18, "2019-10-31", 150, A=80, Old=10, B=60),
    ])  # fmt: skip
    axis, members = _change(conn)
    clash = [n["params"] for n in axis["change"]["notes"] if n["code"] == "rename_clash"]
    assert clash == [
        {"newest": "B", "members": ["B", "Old"], "side": "current"},
        {"newest": "B", "members": ["B", "Old"], "side": "previous"},
    ]
    assert members["Old"]["amount"] == 0 and members["B"]["amount"] == 0  # each against itself


def test_no_clash_note_when_every_rename_applies(conn, two_years):
    _store(conn, [
        *_split("k18", Y18, "2018-10-31", 150, A=80, Old=70),
        *_split("q", "2017-12-31", "2018-01-30", 30, form="10-Q", quarters=1, A=20, Old=10),
        *_split("q2", "2017-12-31", "2019-01-30", 30, form="10-Q", quarters=1, A=20, B=10),
        *_split("k19", Y19, "2019-10-31", 160, A=100, B=60),
    ])  # fmt: skip
    axis, _ = _change(conn)
    assert "rename_clash" not in _codes(axis["change"])


def _years_with_starts(monkeypatch, previous_start, start="2018-09-30"):
    got = [
        Period(2018, "FY", date(2018, 9, 29), 150 * M, date.fromisoformat(previous_start)),
        Period(2019, "FY", date(2019, 9, 28), 160 * M, date.fromisoformat(start)),
    ]
    monkeypatch.setattr(rp, "warren_periods", lambda conn, cik, as_of: got)


def _one_table(conn):
    _store(conn, [
        *_split("k19", Y19, "2019-10-31", 160, A=100, B=60),
        *_split("k19", Y18, "2019-10-31", 150, A=80, B=70),
    ])  # fmt: skip


def test_a_53_week_year_against_52_says_so(conn, monkeypatch):
    # analyst 2 on PR #695: Apple's FY2023 Q1 had 14 weeks against 13; a year of 53 against 52
    _years_with_starts(monkeypatch, "2017-09-24")  # 371 days against 364
    _one_table(conn)
    result = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")
    assert (result["period_start"], result["days"]) == ("2018-09-30", 364)
    (axis,) = result["axes"]
    note = axis["change"]["notes"][-1]
    assert note == {"code": "period_length_differs", "params": {"days": 364, "prior_days": 371}}
    # the reported figures' note, same code, rule and params (analyst, design review)
    assert axis["change"]["previous_period_start"] == "2017-09-24"
    assert axis["change"]["previous_days"] == 371
    # the change is still given, as reported: the note says how to read it
    assert axis["change"]["total_growth"] == pytest.approx(10 / 150)


@pytest.mark.parametrize(
    ("previous_start", "noted"),
    [
        ("2017-10-01", False),  # 364 days, as FY2019
        ("2017-09-30", False),  # 1 day longer: a leap day
        ("2017-09-29", False),  # 2 days longer
        ("2017-09-28", True),  # 3 days longer: the edge (#700)
        ("2017-09-25", True),  # 6 days longer: Coca-Cola's Friday quarter ends move this much
        ("2017-09-24", True),  # 7 days longer: a 53-week year
        ("2017-10-08", True),  # 7 days shorter
    ],
)
def test_the_length_rule_is_the_reported_figures_rule(conn, monkeypatch, previous_start, noted):
    # 3 days since #700 (it was 7, which missed Coca-Cola's moved quarter ends): one constant for
    # the reported figures, the input charts and the revenue-part changes
    assert LENGTH_NOTE_DAYS == 3
    # one object, defined with the data layer, so revenue_parts need not import analysis (#730)
    assert LENGTH_NOTE_DAYS is period_lengths.LENGTH_NOTE_DAYS
    _years_with_starts(monkeypatch, previous_start)
    _one_table(conn)
    axis, _ = _change(conn)
    assert ("period_length_differs" in _codes(axis["change"])) is noted


def test_no_length_note_without_a_start(conn, two_years):
    _one_table(conn)
    result = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")
    assert result["period_start"] is None and result["days"] is None
    change = result["axes"][0]["change"]
    assert change["previous_period_start"] is None and change["previous_days"] is None
    assert "period_length_differs" not in _codes(result["axes"][0]["change"])


def test_rename_clashes_agree_with_newest_names():
    renames = {"X": "B", "Y": "B", "Old": "New"}
    names = ["A", "X", "Y", "Old"]
    assert rp._rename_clashes(names, renames) == {"B": ["X", "Y"]}
    kept = rp._newest_names(names, renames)
    assert kept == {"A": "A", "X": "X", "Y": "Y", "Old": "New"}
    # every name in a clash keeps its own, and every name that keeps its own despite a rename
    # is in a clash
    in_clash = {n for g in rp._rename_clashes(names, renames).values() for n in g}
    assert {n for n in names if renames.get(n, n) != kept[n]} == in_clash


# -- segments that reconcile to revenue (#680 item 6) -------------------------------------------

GROSS = "ConsolidationItems=OperatingSegments;"
OUTSIDE = "ConsolidationItems=OperatingSegmentsExcludingIntersegmentElimination;"


def _cat_rows(acc="k", *, end="2019-09-30", filed="2019-10-31", corporate=-5, order=1):
    """Caterpillar-like: each segment gross, net of sales to other segments, and one-axis for
    one segment; the reportable segments' sum; and the corporate item that reconciles."""
    kw = {"end": end, "filed": filed, "tag": REV}
    rows = [
        row(acc, "", 100 + 60 + 7 + corporate, **kw),
        row(acc, f"BusinessSegments=A;{GROSS}", 110, **kw),
        row(acc, f"BusinessSegments=A;{OUTSIDE}", 100, **kw),
        row(acc, "BusinessSegments=A;", 100, **kw),
        row(acc, f"BusinessSegments=B;{GROSS}", 64, **kw),
        row(acc, f"BusinessSegments=B;{OUTSIDE}", 60, **kw),
        row(acc, f"BusinessSegments=Agg;{GROSS}", 174, **kw),
        row(acc, f"BusinessSegments=Agg;{OUTSIDE}", 160, **kw),
        row(acc, f"BusinessSegments=AllOther;{OUTSIDE}", 7, **kw),
        row(acc, "BusinessSegments=B;ConsolidationItems=IntersegmentElimination;", -4, **kw),
        row(acc, "ConsolidationItems=CorporateNonSegment;", corporate, **kw),
        row(acc, "ConsolidationItems=IntersegmentElimination;", -14, **kw),
        row(acc, "ConsolidationItems=EliminationsAndReconcilingItems;", corporate - 14, **kw),
        row(acc, "ConsolidationItems=OperatingSegments;", 181, **kw),  # a segment sum
    ]
    return rows[::order]


@pytest.mark.parametrize("order", [1, -1])
def test_outside_sales_win_over_sales_including_other_segments_in_any_order(order):
    rows = _cat_rows(order=order)
    view = axis_view(rows, "BusinessSegments")
    assert view.members == {"A": 100 * M, "B": 60 * M, "Agg": 160 * M, "AllOther": 7 * M}
    assert view.outside_sales
    assert view.notes == []  # the one-axis A equals its outside sales: no disagreement
    assert view.items == {
        "CorporateNonSegment": -5 * M,
        "IntersegmentElimination": -14 * M,
        "EliminationsAndReconcilingItems": -19 * M,
    }


def test_the_gross_pair_alone_is_still_read_and_disagreement_is_order_independent():
    rows = [
        row("f", "", 100),
        row("f", f"BusinessSegments=A;{GROSS}", 70),
        row("f", "BusinessSegments=A;", 69),
        row("f", f"BusinessSegments=B;{GROSS}", 30),
    ]
    for ordered in (rows, rows[::-1]):
        view = axis_view(ordered, "BusinessSegments")
        assert view.members == {"A": 69 * M, "B": 30 * M} and not view.outside_sales
        assert view.notes == [
            {
                "code": "member_forms_disagree",
                "params": {"member": "A", "one_axis": 69 * M, "two_axes": 70 * M},
            }
        ]


def _split_notes(axis):
    return [n for n in axis["notes"] if n["code"].startswith("split_")]


def test_caterpillar_like_segments_reconcile_with_the_corporate_item(conn, periods):
    _store(conn, [*_cat_rows(), *_cat_rows("k18", end="2018-09-30", filed="2018-11-05")])
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    agg = next(m for m in axis["members"] if m["member"] == "Agg")
    assert agg["subtotal_of"] == ["A", "B"] and agg["subtotal_check"]["confirmed"]
    assert not axis["adds_up"] and axis["gap"] == -5 * M and axis["outside_sales"]
    assert axis["members_include_intersegment"] is False
    assert axis["intersegment_evidence"] == "outside_sales"
    assert axis["reconciled"] is True
    assert _split_notes(axis) == [
        {
            "code": "split_reconciled",
            "params": {
                "axis": "BusinessSegments",
                "gap": -5 * M,
                "members_sum": 167 * M,
                # #703: three members counted (the aggregate is a subtotal), one item, the total
                "allowance": 2.5 * M,
                "allowance_per_figure": 0.5 * M,
                "items": [{"item": "CorporateNonSegment", "value": -5 * M}],
            },
        }
    ]
    items = {i["item"]: i for i in axis["reconciling_items"]}
    # largest first by size, so the eliminations are not last (#703 item 3)
    assert [i["item"] for i in axis["reconciling_items"]] == [
        "EliminationsAndReconcilingItems",
        "IntersegmentElimination",
        "CorporateNonSegment",
    ]
    assert [i["item"] for i in axis["reconciling_items"] if i["in_reconciliation"]] == [
        "CorporateNonSegment"
    ]
    assert items["CorporateNonSegment"]["filing"]["accession_no"] == "k"
    assert items["CorporateNonSegment"]["derived_from"] is None


def _ko_rows(acc="k", *, corporate=2, filed="2019-10-31", end="2019-09-30"):
    """Coca-Cola-like: gross segments, eliminations and corporate, and a row with their sum."""
    kw = {"end": end, "filed": filed, "tag": REV}
    return [
        row(acc, "", 100 + 60 - 8 + corporate, **kw),
        row(acc, f"BusinessSegments=A;{GROSS}", 100, **kw),
        row(acc, f"BusinessSegments=B;{GROSS}", 60, **kw),
        row(acc, "ConsolidationItems=ConsolidationEliminations;", -8, **kw),
        row(acc, "ConsolidationItems=CorporateNonSegment;", corporate, **kw),
        row(acc, "ConsolidationItems=MaterialReconcilingItems;", 160, **kw),
    ]


def test_coca_cola_like_eliminations_and_corporate_explain_the_gap(conn, periods):
    _store(conn, _ko_rows())
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert axis["reconciled"] is True and not axis["outside_sales"]
    # a custom elimination item, matched by name (#722 item 2)
    assert axis["members_include_intersegment"] is True
    assert axis["intersegment_evidence"] == "other_elimination_item"
    assert axis["intersegment_evidence_name"] == "ConsolidationEliminations"
    (note,) = _split_notes(axis)
    assert note["params"]["items"] == [
        {"item": "ConsolidationEliminations", "value": -8 * M},
        {"item": "CorporateNonSegment", "value": 2 * M},
    ]
    used = {i["item"]: i["in_reconciliation"] for i in axis["reconciling_items"]}
    assert used == {
        "MaterialReconcilingItems": False,
        "CorporateNonSegment": True,
        "ConsolidationEliminations": True,
    }


def test_the_standard_elimination_item_is_named_first(conn, periods):
    # #722 item 2: both a standard and a custom elimination close the gap; the evidence names
    # the standard IntersegmentElimination
    kw = {"tag": REV}
    _store(conn, [
        row("k", "", 100 + 60 - 8 + 2, **kw),
        row("k", f"BusinessSegments=A;{GROSS}", 100, **kw),
        row("k", f"BusinessSegments=B;{GROSS}", 60, **kw),
        row("k", "ConsolidationItems=OtherEliminations;", -3, **kw),
        row("k", "ConsolidationItems=IntersegmentElimination;", -5, **kw),
        row("k", "ConsolidationItems=CorporateNonSegment;", 2, **kw),
    ])  # fmt: skip
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert axis["reconciled"] is True and axis["members_include_intersegment"] is True
    assert axis["intersegment_evidence"] == "intersegment_elimination_item"
    assert axis["intersegment_evidence_name"] == "IntersegmentElimination"


def test_an_elimination_member_that_adds_up_makes_the_others_gross(conn, periods):
    _store(conn, [
        row("k", "", 152),
        row("k", "BusinessSegments=A;", 100),
        row("k", "BusinessSegments=B;", 60),
        row("k", "BusinessSegments=Eliminations;", -8),
    ])  # fmt: skip
    (axis,) = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"]
    assert axis["adds_up"] and axis["members_include_intersegment"] is True
    assert axis["intersegment_evidence"] == "elimination_member"
    assert axis["intersegment_evidence_name"] == "Eliminations"
    # Coca-Cola also files the member IntersegmentElimination: named before any other
    _store(
        conn,
        [
            row("k2", "", 152, filed="2019-11-30"),
            row("k2", "BusinessSegments=A;", 100, filed="2019-11-30"),
            row("k2", "BusinessSegments=B;", 60, filed="2019-11-30"),
            row("k2", "BusinessSegments=IntersegmentElimination;", -8, filed="2019-11-30"),
        ],
    )
    (axis,) = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"]
    assert axis["members_include_intersegment"] is True
    assert axis["intersegment_evidence"] == "intersegment_elimination_member"
    assert axis["intersegment_evidence_name"] == "IntersegmentElimination"


def test_an_elimination_outside_the_segment_axis_cannot_set_the_flag(conn, periods):
    # #722 item 2: "IntercompanyEliminations" on a product axis, or one-axis on the product
    # axis beside a segment split it would close, is not a segment elimination
    _store(conn, [
        row("k", "", 152),
        row("k", "BusinessSegments=A;", 100),
        row("k", "BusinessSegments=B;", 60),
        row("k", "ProductOrService=X;", 160),
        row("k", "ProductOrService=IntercompanyEliminations;", -8),
    ])  # fmt: skip
    axes = {a["kind"]: a for a in revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"]}
    product, segment = axes["product"], axes["segment"]
    assert product["adds_up"]
    assert product["members_include_intersegment"] is product["intersegment_evidence"] is None
    assert not segment["adds_up"] and not segment["reconciled"]
    assert segment["members_include_intersegment"] is segment["intersegment_evidence"] is None
    assert segment["intersegment_evidence_name"] is None
    # an elimination-named item that is not a reconciling item (here a segments' sum) neither
    view = replace(rp.axis_view(_year(), "BusinessSegments"), items={"IntercompanyEliminations": 1})
    roles = {"IntercompanyEliminations": "segments_sum"}
    got = rp._include_intersegment(view, ["A", "B"], False, ["IntercompanyEliminations"], roles)
    assert got == (None, None, None)
    # a line mixing corporate items and eliminations (Caterpillar's name) counts as an
    # elimination when it closes the gap on members that are not outside sales (pinned)
    mixed = "CorporateReconcilingItemsAndEliminations"
    got = rp._include_intersegment(view, ["A", "B"], False, [mixed], {mixed: "reconciling"})
    assert got == (True, "other_elimination_item", mixed)


def test_a_plural_intersegment_name_is_another_elimination_name():
    # #724 gatekeeper: only the standard `IntersegmentElimination` is the first code; a plural
    # custom name falls to the other-name codes, as an item and as a member
    view = rp.axis_view(_year(), "BusinessSegments")
    plural = "IntersegmentEliminations"
    got = rp._include_intersegment(view, ["A", "B"], False, [plural], {plural: "reconciling"})
    assert got == (True, "other_elimination_item", plural)
    assert rp._include_intersegment(view, ["A", "B", plural], True, [], {}) == (
        True, "elimination_member", plural,
    )  # fmt: skip


def test_an_axis_over_the_item_cap_gives_no_evidence(conn, periods):
    # #724 gatekeeper: past MAX_ITEMS no match is tried, so nothing is known about the basis,
    # even with an `IntersegmentElimination` item among the items
    items = [("IntersegmentElimination", -8)] + [(f"Corp{i}", 0.5) for i in range(rp.MAX_ITEMS)]
    _store(conn, [
        row("k", "", 152 + rp.MAX_ITEMS * 0.5),
        row("k", "BusinessSegments=A;", 100),
        row("k", "BusinessSegments=B;", 60),
        *[row("k", f"ConsolidationItems={name};", value) for name, value in items],
    ])  # fmt: skip
    (axis,) = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"]
    (note,) = _split_notes(axis)
    assert note["code"] == "split_not_reconciled"
    assert note["params"]["reason"] == "too_many_items"
    assert axis["members_include_intersegment"] is None
    assert axis["intersegment_evidence"] is axis["intersegment_evidence_name"] is None


def test_an_axis_over_the_member_cap_gives_no_evidence(conn, periods):
    members = {f"S{i:02d}": 10 for i in range(rp.MAX_MEMBERS + 1)}
    _store(conn, [
        row("k", "", 10 * len(members) - 5),
        *[row("k", f"BusinessSegments={m};", v) for m, v in members.items()],
        row("k", "ConsolidationItems=IntersegmentElimination;", -5),
    ])  # fmt: skip
    (axis,) = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"]
    (note,) = _split_notes(axis)
    assert note["params"]["reason"] == "too_many_members"
    assert axis["members_include_intersegment"] is None
    assert axis["intersegment_evidence"] is axis["intersegment_evidence_name"] is None


def test_an_item_within_rounding_reconciles_and_one_dollar_past_does_not():
    # two members, one item and the total at dcml -6: 4 half-millions of allowance
    assert rp.reconcile(5 * M + 2 * M, {"Corp": 5 * M}, 2, -6) == ["Corp"]
    assert rp.reconcile(5 * M + 2 * M + 1, {"Corp": 5 * M}, 2, -6) is None
    # the full set is tried first; a smaller set only when it does not match
    assert rp.reconcile(-6 * M, {"Corp": 2 * M, "Elim": -8 * M, "Sum": 160 * M}, 2, -6) == [
        "Corp",
        "Elim",
    ]


def test_walmart_like_no_item_filed_is_not_reconciled_with_its_share(conn, periods):
    kw = {"tag": REV}
    _store(conn, [
        row("k", "", 160.036, **kw, decimals=-3),
        row("k", f"BusinessSegments=A;{GROSS}", 100, **kw, decimals=-3),
        row("k", f"BusinessSegments=B;{GROSS}", 60, **kw, decimals=-3),
    ])  # fmt: skip
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert axis["reconciled"] is False and axis["reconciling_items"] == []
    (note,) = _split_notes(axis)
    assert note["code"] == "split_not_reconciled"
    assert note["params"]["reason"] == "no_items_filed"
    assert note["params"]["gap_share"] == pytest.approx(0.036 / 160.036)


def test_items_that_do_not_match_say_so(conn, periods):
    _store(conn, _ko_rows())
    _store(conn, [row("k", "ConsolidationItems=Other;", 1, tag=REV)])
    # members 160 against a total of 140: no set of −8, +2 and +1 is −20 (160 is their sum)
    conn.execute("UPDATE revenue_part_facts SET value = ? WHERE segments = ''", (140 * M,))
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    (note,) = _split_notes(axis)
    assert note["code"] == "split_not_reconciled"
    assert note["params"]["reason"] == "items_do_not_match"
    assert note["params"]["items_filed"] == [
        "ConsolidationEliminations",
        "CorporateNonSegment",
        "MaterialReconcilingItems",
        "Other",
    ]


def test_exxon_like_members_on_unread_pairs_are_named(conn, periods):
    # one half only (#708 item 1): US without NonUs is not the whole segment
    kw = {"tag": REV}
    _store(conn, [
        row("k", "", 160, **kw),
        row("k", "BusinessSegments=Corporate;", 1, **kw),
        row("k", "BusinessSegments=Upstream;Geographical=US;", 50, **kw),
        row("k", "BusinessSegments=Upstream;Geographical=Europe;", 109, **kw),
    ])  # fmt: skip
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    (note,) = _split_notes(axis)
    assert note["params"]["reason"] == "members_not_read"
    assert note["params"]["unread_members"] == ["Upstream"]


# -- a segment filed as its US and NonUs halves (#708 item 1) -----------------------------------


def _xom_rows(acc="k", *, end="2019-09-30", filed="2019-10-31", form="10-K", quarters=4,
              up=(50, 109), energy=(120, 180), elim=-140, corporate=1, gross_sum=True):  # fmt: skip
    """Exxon-like: each segment only as US and NonUs pairs, gross of sales to other segments;
    the intersegment elimination and corporate one-axis; the segments' gross sum as filed."""
    kw = {"end": end, "filed": filed, "tag": REV, "form": form, "quarters": quarters}
    segments = sum(up) + sum(energy)
    rows = [
        row(acc, "", segments + elim + corporate, **kw),
        row(acc, "BusinessSegments=Upstream;Geographical=US;", up[0], **kw),
        row(acc, "BusinessSegments=Upstream;Geographical=NonUs;", up[1], **kw),
        row(acc, "BusinessSegments=EnergyProducts;Geographical=US;", energy[0], **kw),
        row(acc, "BusinessSegments=EnergyProducts;Geographical=NonUs;", energy[1], **kw),
        row(acc, "ConsolidationItems=IntersegmentElimination;", elim, **kw),
        row(acc, "ConsolidationItems=CorporateNonSegment;", corporate, **kw),
        row(acc, "Geographical=US;ProductOrService=Sales;", 1, **kw),  # another pair, left out
    ]
    if gross_sum:
        rows.append(row(acc, GROSS, segments, **kw))
    return rows


def test_region_half():
    assert rp.region_half("BusinessSegments=Upstream;Geographical=US;") == (
        "BusinessSegments", "Upstream", "US",
    )  # fmt: skip
    assert rp.region_half("Geographical=NonUs;BusinessSegments=Upstream;") == (
        "BusinessSegments", "Upstream", "NonUs",
    )  # fmt: skip
    assert rp.region_half("BusinessSegments=Upstream;Geographical=Europe;") is None
    # only the member US closes NonUs: a custom "US and Canada" is not its complement
    assert rp.region_half("BusinessSegments=Upstream;Geographical=UnitedStatesAndCanada;") is None
    assert rp.region_half("ProductOrService=Sales;Geographical=US;") is None  # segments only
    assert rp.region_half("BusinessSegments=Upstream;") is None
    assert rp.region_half("BusinessSegments=A;Geographical=US;ProductOrService=B;") is None


def test_exxon_like_segments_are_the_sum_of_their_us_and_non_us_halves(conn, periods):
    _store(conn, _xom_rows())
    r = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")
    axis = next(a for a in r["axes"] if a["kind"] == "segment")
    members = {m["member"]: m for m in axis["members"]}
    assert {n: m["value"] for n, m in members.items()} == {
        "EnergyProducts": 300 * M, "Upstream": 159 * M,
    }  # fmt: skip
    assert members["Upstream"]["summed_from"] == [
        {"axis": "Geographical", "member": "NonUs", "filed_as": None, "value": 109 * M,
         "decimals": -6},
        {"axis": "Geographical", "member": "US", "filed_as": None, "value": 50 * M,
         "decimals": -6},
    ]  # fmt: skip
    assert axis["filing"]["accession_no"] == "k"
    # gross members: the filing's own elimination and corporate items close the gap
    assert not axis["adds_up"] and axis["gap"] == -139 * M
    assert axis["reconciled"] is True and axis["members_include_intersegment"] is True
    assert axis["intersegment_evidence"] == "intersegment_elimination_item"
    assert axis["intersegment_evidence_name"] == "IntersegmentElimination"
    (note,) = _split_notes(axis)
    assert [i["item"] for i in note["params"]["items"]] == [
        "CorporateNonSegment", "IntersegmentElimination",
    ]  # fmt: skip
    # the segments' gross sum is not an item (rule 9), so it is not counted twice
    assert [i["item"] for i in axis["reconciling_items"]] == [
        "IntersegmentElimination", "CorporateNonSegment",
    ]  # fmt: skip
    # the halves are read, so they are no longer listed as left out; other pairs still are
    assert not [x for x in r["left_out"] if x.startswith("BusinessSegments")]
    assert "Geographical=US;ProductOrService=Sales;" in r["left_out"]


def test_a_one_axis_member_wins_over_its_halves(conn, periods):
    # Johnson & Johnson files its segments one-axis and as halves: the one-axis row is read
    kw = {"tag": REV}
    _store(conn, [
        row("k", "", 160, **kw),
        row("k", "BusinessSegments=A;", 100, **kw),
        row("k", "BusinessSegments=B;", 60, **kw),
        row("k", "BusinessSegments=A;Geographical=US;", 40, **kw),
        row("k", "BusinessSegments=A;Geographical=NonUs;", 61, **kw),
    ])  # fmt: skip
    r = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")
    (axis,) = r["axes"]
    assert axis["adds_up"] and axis["members_include_intersegment"] is False
    assert axis["intersegment_evidence"] == "no_elimination"
    assert [(m["member"], m["value"], m["summed_from"]) for m in axis["members"]] == [
        ("A", 100 * M, None), ("B", 60 * M, None),
    ]  # fmt: skip
    assert "BusinessSegments=A;Geographical=US;" in r["left_out"]  # not used, so still listed


def test_halves_on_another_tag_or_a_missing_half_are_not_summed(conn, periods):
    _store(conn, [
        row("k", "", 160, tag=REV),
        row("k", "BusinessSegments=A;", 160, tag=REV),
        row("k", "BusinessSegments=B;Geographical=US;", 50, tag=REV),
        row("k", "BusinessSegments=B;Geographical=NonUs;", 60, tag=CONTRACT),
    ])  # fmt: skip
    (axis,) = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"]
    assert [m["member"] for m in axis["members"]] == ["A"]


def test_a_filing_with_only_halves_reports_on_the_axis_and_wins_when_newest(conn, periods):
    # an older filing gave the segments one-axis; the newer one only as halves (rule 2)
    _store(conn, [
        *_split("old", "2019-09-30", "2019-10-31", 459, Upstream=150, EnergyProducts=309),
        *_xom_rows("new", filed="2020-02-20"),
    ])  # fmt: skip
    axis = next(
        a
        for a in revenue_parts(conn, "AAPL", 2019, "FY", "2020-03-01")["axes"]
        if a["kind"] == "segment"
    )
    assert axis["filing"]["accession_no"] == "new"
    assert {m["member"]: m["value"] for m in axis["members"]} == {
        "EnergyProducts": 300 * M, "Upstream": 159 * M,
    }  # fmt: skip
    # as of a day before the newer filing, the older one is read (point in time)
    older = revenue_parts(conn, "AAPL", 2019, "FY", "2020-02-19")["axes"][0]
    assert older["filing"]["accession_no"] == "old"


# -- a segment filed as two one-axis members named for its halves (#722 item 4) -----------------


def _flat_rows(acc="q", *, end="2019-03-31", filed="2019-05-01", form="10-Q", quarters=1,
               up=(20, 30), chem=(5, 7), corporate=1, non_us="NonUs"):  # fmt: skip
    """Exxon's 10-Qs of 2018-2022: each segment as UpstreamNonUs and UpstreamUnitedStates,
    one-axis, outside sales, adding up to revenue with corporate and financing."""
    kw = {"end": end, "filed": filed, "tag": CONTRACT, "form": form, "quarters": quarters}
    return [
        row(acc, "", sum(up) + sum(chem) + corporate, **kw),
        row(acc, "BusinessSegments=UpstreamUnitedStates;", up[0], **kw),
        row(acc, "BusinessSegments=UpstreamNonUs;", up[1], **kw),
        row(acc, "BusinessSegments=ChemicalUnitedStates;", chem[0], **kw),
        row(acc, f"BusinessSegments=Chemical{non_us};", chem[1], **kw),
        row(acc, "BusinessSegments=CorporateAndFinancing;", corporate, **kw),
    ]


def test_flat_half():
    assert rp.flat_half("UpstreamNonUs") == ("Upstream", "NonUs")
    assert rp.flat_half("ChemicalNonUS") == ("Chemical", "NonUs")  # not ("ChemicalNon", "US")
    assert rp.flat_half("EnergyProductsUnitedStates") == ("EnergyProducts", "US")
    assert rp.flat_half("WalmartUS") == ("Walmart", "US")  # a candidate; never read alone
    assert rp.flat_half("Upstream") is None
    assert rp.flat_half("US") is None and rp.flat_half("NonUs") is None  # no segment name
    assert rp.flat_half("UnitedStates") is None


def test_flat_members_named_for_halves_are_read_as_their_segment(conn, periods):
    _store(conn, _flat_rows(non_us="NonUS"))
    r = revenue_parts(conn, "AAPL", 2019, "Q2", "2019-06-30")
    (axis,) = [a for a in r["axes"] if a["kind"] == "segment"]
    members = {m["member"]: m for m in axis["members"]}
    assert {n: m["value"] for n, m in members.items()} == {
        "Upstream": 50 * M, "Chemical": 12 * M, "CorporateAndFinancing": 1 * M,
    }  # fmt: skip
    assert axis["adds_up"] and axis["members_include_intersegment"] is False
    assert members["Chemical"]["summed_from"] == [
        {"axis": "BusinessSegments", "member": "NonUs", "filed_as": "ChemicalNonUS",
         "value": 7 * M, "decimals": -6},
        {"axis": "BusinessSegments", "member": "US", "filed_as": "ChemicalUnitedStates",
         "value": 5 * M, "decimals": -6},
    ]  # fmt: skip
    assert members["CorporateAndFinancing"]["summed_from"] is None
    assert not [x for x in r["left_out"] if x.startswith("BusinessSegments")]


def test_a_lone_half_name_or_a_segment_filed_whole_is_read_as_filed(conn, periods):
    # Walmart-like: WalmartUS has no NonUs partner; Chemical is filed whole beside its halves
    kw = {"end": "2019-03-31", "filed": "2019-05-01", "form": "10-Q", "quarters": 1}
    _store(conn, [
        row("q", "", 112, **kw),
        row("q", "BusinessSegments=WalmartUS;", 60, **kw),
        row("q", "BusinessSegments=SamsClubUS;", 40, **kw),
        row("q", "BusinessSegments=Chemical;", 12, **kw),
        row("q", "BusinessSegments=ChemicalUnitedStates;", 5, **kw),
        row("q", "BusinessSegments=ChemicalNonUs;", 7, **kw),
    ])  # fmt: skip
    (axis,) = revenue_parts(conn, "AAPL", 2019, "Q2", "2019-06-30")["axes"]
    assert sorted(m["member"] for m in axis["members"]) == [
        "Chemical", "ChemicalNonUs", "ChemicalUnitedStates", "SamsClubUS", "WalmartUS",
    ]  # fmt: skip
    assert all(m["summed_from"] is None for m in axis["members"])


def test_flat_halves_are_read_on_a_segment_axis_only():
    # #722 analyst: J&J files Geographical=WesternHemisphereExcludingUS, whose name ends in "US"
    # but means the opposite; on a region axis no name is ever paired, even with a partner
    kw = {
        "tag": CONTRACT,
        "form": "10-Q",
        "quarters": 1,
        "filed": "2019-05-01",
        "end": "2019-03-31",
    }
    rows = [
        row("q", "Geographical=WesternHemisphereExcludingUS;", 20, **kw),
        row("q", "Geographical=WesternHemisphereExcludingNonUs;", 30, **kw),
    ]
    view = rp._filing_view(rows, "Geographical", "q")
    assert sorted(view.members) == [
        "WesternHemisphereExcludingNonUs", "WesternHemisphereExcludingUS",
    ] and not view.summed  # fmt: skip


def test_flat_halves_of_two_periods_or_one_half_twice_are_not_summed():
    kw = {"tag": CONTRACT, "form": "10-Q", "quarters": 1, "filed": "2019-05-01"}
    rows = [
        row("q", "BusinessSegments=UpstreamUnitedStates;", 20, end="2019-03-31", **kw),
        row("q", "BusinessSegments=UpstreamNonUs;", 30, end="2018-03-31", **kw),
    ]
    view = rp._filing_view(rows, "BusinessSegments", "q")
    assert sorted(view.members) == ["UpstreamNonUs", "UpstreamUnitedStates"] and not view.summed
    rows = [
        row("q", "BusinessSegments=UpstreamUnitedStates;", 20, end="2019-03-31", **kw),
        row("q", "BusinessSegments=UpstreamNonUs;", 30, end="2019-03-31", **kw),
        row("q", "BusinessSegments=UpstreamNonUS;", 30, end="2019-03-31", **kw),
    ]
    view = rp._filing_view(rows, "BusinessSegments", "q")
    assert "Upstream" not in view.members and not view.summed


def test_flat_members_compare_with_the_year_earlier_as_segments(conn, two_years):
    # one filing gives the period and the year earlier, both as flat halves (one table)
    kw = {"filed": "2019-10-31", "form": "10-K", "quarters": 4}
    _store(conn, [
        *_flat_rows("k", end="2019-09-30", **kw),
        *_flat_rows("k", end="2018-09-30", up=(10, 30), chem=(5, 5), **kw),
    ])  # fmt: skip
    (axis,) = [
        a
        for a in revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"]
        if a["kind"] == "segment"
    ]
    up = next(m for m in axis["members"] if m["member"] == "Upstream")
    assert up["change"]["previous_value"] == 40 * M and up["change"]["amount"] == 10 * M
    assert axis["change"]["same_filing"] is True


XOM_QUARTERS = [  # (FSN end, filed, Upstream halves, Energy halves, elimination)
    ("2018-12-31", "2019-01-30", (10, 25), (30, 40), -30),
    ("2019-03-31", "2019-05-01", (12, 26), (28, 45), -35),
    ("2019-06-30", "2019-07-31", (14, 30), (32, 50), -38),
]


def test_no_q4_from_a_gross_year_less_net_quarters(conn, periods):
    # #708 analyst: the year's halves are gross with an elimination item; the quarters' halves
    # are net (no item), on the same tag and members, so subtracting would mix two bases
    rows = _xom_rows("k")
    for i, (end, filed, up, energy, _) in enumerate(XOM_QUARTERS):
        q = [r for r in _xom_rows(f"q{i}", end=end, filed=filed, form="10-Q", quarters=1,
                                  up=up, energy=energy, elim=0, gross_sum=False)
             if "ConsolidationItems" not in r.segments]  # fmt: skip
        rows += q
    _store(conn, rows)
    r = revenue_parts(conn, "AAPL", 2019, "Q4", "2019-12-31")
    assert not [a for a in r["axes"] if a["kind"] == "segment"]
    assert {"code": "q4_intersegment_differs", "params": {"axis": "BusinessSegments"}} in r["notes"]


def test_halves_are_paired_within_a_period_across_comparative_columns(conn, periods):
    # #721 gatekeeper: a filing gives each half for its own period and the year earlier; on all
    # periods' rows the halves must still pair, so the filing reports on the axis (rule 2)
    rows = [*_xom_rows("k"), *_xom_rows("k", end="2018-09-30", up=(40, 90))]
    assert [r.accession_no for r in rp._filings_on_axis(rows, "BusinessSegments")] == ["k"]
    halves = rp._halves(rows, "BusinessSegments", "k")[REV]
    assert [h.period_end for h in halves["Upstream"]] == [date(2019, 9, 30)] * 2  # the newest


def test_a_derived_q4_from_halves_names_each_part_halves(conn, periods):
    rows = _xom_rows("k")
    for i, (end, filed, up, energy, elim) in enumerate(XOM_QUARTERS):
        rows += _xom_rows(f"q{i}", end=end, filed=filed, form="10-Q", quarters=1,
                          up=up, energy=energy, elim=elim)  # fmt: skip
    _store(conn, rows)
    axis = next(
        a
        for a in revenue_parts(conn, "AAPL", 2019, "Q4", "2019-12-31")["axes"]
        if a["kind"] == "segment"
    )
    assert axis["derived"]
    up = next(m for m in axis["members"] if m["member"] == "Upstream")
    assert up["value"] == (159 - 35 - 38 - 44) * M and up["summed_from"] is None
    fy, q1 = up["derived_from"][0], up["derived_from"][1]
    assert fy["value"] == 159 * M and [h["value"] for h in fy["summed_from"]] == [109 * M, 50 * M]
    assert q1["value"] == 35 * M and [h["value"] for h in q1["summed_from"]] == [25 * M, 10 * M]
    # the newest filing on the axis gives the same segments only as halves (#721 gatekeeper)
    assert axis["presentation"]["members_match_newest"] is True
    assert axis["reconciled"] is True and axis["members_include_intersegment"] is True


def test_product_and_region_axes_have_no_reconciling_items(conn, periods):
    _store(conn, [
        row("k", "", 165, tag=REV),
        row("k", "ProductOrService=A;", 100, tag=REV),
        row("k", "ProductOrService=B;", 60, tag=REV),
        row("k", "ConsolidationItems=CorporateNonSegment;", 5, tag=REV),
    ])  # fmt: skip
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert axis["kind"] == "product" and axis["reconciling_items"] == []
    assert axis["reconciled"] is False
    assert _split_notes(axis)[0]["params"]["reason"] == "no_items_filed"


def test_an_axis_that_adds_up_is_not_reconciled_and_gets_no_split_note(conn, periods):
    _store(conn, [*_year()])
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert axis["adds_up"] and axis["reconciled"] is None and _split_notes(axis) == []


def test_an_item_filed_after_the_date_is_not_read(conn, periods):
    _store(conn, [r for r in _ko_rows() if not r.segments.startswith("ConsolidationItems")])
    _store(conn, [
        row("late", "", 154, tag=REV, filed="2020-01-31"),
        row("late", f"BusinessSegments=A;{GROSS}", 100, tag=REV, filed="2020-01-31"),
        row("late", f"BusinessSegments=B;{GROSS}", 60, tag=REV, filed="2020-01-31"),
        row("late", "ConsolidationItems=CorporateNonSegment;", -6, tag=REV, filed="2020-01-31"),
    ])  # fmt: skip
    before = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert before["reconciled"] is False and before["reconciling_items"] == []
    after = revenue_parts(conn, "AAPL", 2019, "FY", "2020-02-28")["axes"][0]
    assert after["reconciled"] is True


def _ko_quarter(acc, end, a, b, corporate, filed):
    kw = {"end": end, "quarters": 1, "filed": filed, "tag": REV, "form": "10-Q"}
    rows = [
        row(acc, "", a + b + (corporate or 0), **kw),
        row(acc, f"BusinessSegments=A;{GROSS}", a, **kw),
        row(acc, f"BusinessSegments=B;{GROSS}", b, **kw),
    ]
    if corporate is not None:
        rows.append(row(acc, "ConsolidationItems=CorporateNonSegment;", corporate, **kw))
    return rows


KO_QUARTERS = [
    ("2018-12-31", 25, 15, 4, "2019-01-30"),
    ("2019-03-31", 25, 15, 4, "2019-04-30"),
    ("2019-06-30", 25, 15, 4, "2019-07-30"),
]


def test_a_derived_q4_reconciles_with_derived_items(conn, periods):
    year = [
        row("k", "", 176, tag=REV),
        row("k", f"BusinessSegments=A;{GROSS}", 100, tag=REV),
        row("k", f"BusinessSegments=B;{GROSS}", 60, tag=REV),
        row("k", "ConsolidationItems=CorporateNonSegment;", 16, tag=REV),
    ]
    _store(conn, [*year, *(r for i, q in enumerate(KO_QUARTERS)
                            for r in _ko_quarter(f"q{i}", *q))])  # fmt: skip
    axis = revenue_parts(conn, "AAPL", 2019, "Q4", "2019-12-31")["axes"][0]
    assert axis["derived"] and axis["reconciled"] is True
    (item,) = axis["reconciling_items"]
    assert item["item"] == "CorporateNonSegment" and item["value"] == 4 * M
    assert item["filing"] is None and item["derived"]
    assert [p["value"] for p in item["derived_from"]] == [16 * M, 4 * M, 4 * M, 4 * M]


def test_a_derived_q4_with_an_item_missing_in_one_part_says_so(conn, periods):
    year = [
        row("k", "", 176, tag=REV),
        row("k", f"BusinessSegments=A;{GROSS}", 100, tag=REV),
        row("k", f"BusinessSegments=B;{GROSS}", 60, tag=REV),
        row("k", "ConsolidationItems=CorporateNonSegment;", 16, tag=REV),
    ]
    quarters = [*KO_QUARTERS[:2], ("2019-06-30", 25, 15, None, "2019-07-30")]
    _store(conn, [*year, *(r for i, q in enumerate(quarters)
                            for r in _ko_quarter(f"q{i}", *q))])  # fmt: skip
    axis = revenue_parts(conn, "AAPL", 2019, "Q4", "2019-12-31")["axes"][0]
    assert axis["reconciled"] is False and axis["reconciling_items"] == []
    (note,) = _split_notes(axis)
    assert note["params"]["reason"] == "q4_item_missing"
    assert note["params"]["items_dropped"] == ["CorporateNonSegment"]


@given(
    st.dictionaries(st.sampled_from("ABCDE"), st.integers(-(10**9), 10**9), min_size=1),
    st.integers(-(10**9), 10**9),
    st.integers(0, 6),
    st.sampled_from([None, -3, -6]),
)
def test_a_reconciliation_always_closes_within_its_allowance(items, gap, counted, decimals):
    found = rp.reconcile(float(gap), {k: float(v) for k, v in items.items()}, counted, decimals)
    if found is not None:
        allowed = rp.split_tolerance(counted + len(found), decimals)
        assert abs(sum(items[i] for i in found) - gap) <= allowed


def test_item_roles_keep_sums_and_netted_eliminations_out_of_the_match():
    # Caterpillar FY2025: the total row is corporate + eliminations; eliminations are netted
    roles = rp.item_roles(
        {"Corp": -805 * M, "Interseg": -5888 * M, "ElimAndRec": -6693 * M}, 68394 * M, 5, -6, True
    )
    assert roles == {"Corp": "reconciling", "Interseg": "reconciling", "ElimAndRec": "sum_of_items"}
    roles = rp.item_roles(
        {"CorporateNonSegment": -805 * M, rp.INTERSEGMENT: -5888 * M}, 68394 * M, 5, -6, True
    )
    assert roles[rp.INTERSEGMENT] == "netted_in_outside_sales"
    # Coca-Cola FY2025: a row that repeats the segments' sum
    roles = rp.item_roles(
        {"Elim": -1009 * M, "Corp": 144 * M, "Material": 48806 * M}, 48806 * M, 5, -6, False
    )
    assert roles == {"Elim": "reconciling", "Corp": "reconciling", "Material": "segments_sum"}


def test_a_mis_signed_elimination_cannot_reconcile_outside_sales():
    # Caterpillar's Q2 2026 10-Q gave Q2 2025's eliminations as +1,479M (its own 10-Q: −1,497M);
    # with the members at outside sales the eliminations are netted, so only corporate is tried
    items = {"CorporateNonSegment": -192 * M, rp.INTERSEGMENT: 1479 * M, "ElimAndRec": -1671 * M}
    roles = rp.item_roles(items, 16761 * M, 5, -6, True)
    usable = {i: v for i, v in items.items() if roles[i] == "reconciling"}
    assert rp.reconcile(-192 * M, usable, 5, -6) == ["CorporateNonSegment"]


def test_gross_less_its_elimination_pair_agrees_with_the_one_axis_row():
    # Caterpillar FY2025 All Other: one-axis 46, gross 327, elimination pair −281
    rows = [
        row("f", "", 400),
        row("f", "BusinessSegments=AllOther;", 46),
        row("f", f"BusinessSegments=AllOther;{GROSS}", 327),
        row("f", "BusinessSegments=AllOther;ConsolidationItems=IntersegmentElimination;", -281),
        row("f", f"BusinessSegments=B;{GROSS}", 354),
    ]
    assert axis_view(rows, "BusinessSegments").notes == []


# -- #703: the derived allowance, the caps, item order, unread members on the split's tag ------


def test_reconcile_per_figure_widens_the_band_at_its_edge():
    # two members, one item and the total at dcml -6: 4 half-millions, times four when derived
    assert rp.reconcile(5 * M + 8 * M, {"Corp": 5 * M}, 2, -6, per_figure=4) == ["Corp"]
    assert rp.reconcile(5 * M + 8 * M + 1, {"Corp": 5 * M}, 2, -6, per_figure=4) is None
    assert rp.reconcile(5 * M + 8 * M, {"Corp": 5 * M}, 2, -6) is None


def _derived_year(corporate_fy, total_fy):
    return [
        row("k", "", total_fy, tag=REV),
        row("k", f"BusinessSegments=A;{GROSS}", 100, tag=REV),
        row("k", f"BusinessSegments=B;{GROSS}", 60, tag=REV),
        row("k", "ConsolidationItems=CorporateNonSegment;", corporate_fy, tag=REV),
    ]


def _store_derived(conn, corporate_fy, total_fy):
    _store(conn, [*_derived_year(corporate_fy, total_fy), *(r for i, q in enumerate(KO_QUARTERS)
                  for r in _ko_quarter(f"q{i}", *q))])  # fmt: skip


def test_a_derived_q4_item_inside_four_roundings_reconciles(conn, periods):
    # Q4: members A 25, B 15 (derived), total 176 - 132 = 44 + 5.9 more; corporate derived 4.
    # Gap 4 + 5.9 = 9.9M against corporate 4M: off by 5.9M. Two members, one item and the
    # total (4 figures) at one half-million each and four roundings each allow 8M.
    _store_derived(conn, 16, 181.9)
    axis = revenue_parts(conn, "AAPL", 2019, "Q4", "2019-12-31")["axes"][0]
    assert axis["derived"] and not axis["adds_up"]
    assert axis["reconciled"] is True
    (note,) = _split_notes(axis)
    assert note["params"]["allowance"] == 8 * M
    assert note["params"]["allowance_per_figure"] == 2 * M


def test_a_derived_q4_item_past_four_roundings_does_not_reconcile(conn, periods):
    _store_derived(conn, 16, 184.1)  # off by 8.1M: past the 8M band
    axis = revenue_parts(conn, "AAPL", 2019, "Q4", "2019-12-31")["axes"][0]
    assert axis["reconciled"] is False
    (note,) = _split_notes(axis)
    assert note["params"]["reason"] == "items_do_not_match"


def test_a_derived_q4_gap_inside_its_roundings_says_so(conn, periods):
    # No item filed; the derived gap is 2.5M, past the split search's one half-unit per
    # figure (1.5M for two members and the total) but inside four (6M): rounding, not a gap.
    year = _derived_year(16, 162.5)[:3]
    quarters = [(e, a, b, None, f) for e, a, b, _, f in KO_QUARTERS]
    _store(conn, [*year, *(r for i, q in enumerate(quarters)
                            for r in _ko_quarter(f"q{i}", *q))])  # fmt: skip
    axis = revenue_parts(conn, "AAPL", 2019, "Q4", "2019-12-31")["axes"][0]
    assert axis["derived"] and not axis["adds_up"] and axis["gap"] == pytest.approx(2.5 * M)
    (note,) = _split_notes(axis)
    assert note["params"]["reason"] == "gap_within_rounding"


def test_more_than_twenty_members_with_a_total_say_so(conn, periods):
    many = [row("k", "", 215)] + [row("k", f"BusinessSegments=M{i:02d};", 10) for i in range(21)]
    _store(conn, many)
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert axis["reconciled"] is False and axis["gap"] == 5 * M
    (note,) = _split_notes(axis)
    assert note["code"] == "split_not_reconciled"
    assert note["params"]["reason"] == "too_many_members"


def _items_rows(count):
    rows = [
        row("k", "", 160 + count, tag=REV),
        row("k", f"BusinessSegments=A;{GROSS}", 100, tag=REV),
        row("k", f"BusinessSegments=B;{GROSS}", 60, tag=REV),
    ]
    # items of 1M each with distinct sizes in thousands, so no item is the sum of others
    return rows + [
        row("k", f"ConsolidationItems=Item{i:02d};", 1 + i / 1000, tag=REV, decimals=-3)
        for i in range(count)
    ]


def test_more_than_twelve_items_are_not_matched(conn, periods):
    _store(conn, _items_rows(13))
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert axis["reconciled"] is False
    assert len(axis["reconciling_items"]) == 13
    assert all(i["role"] is None for i in axis["reconciling_items"])
    (note,) = _split_notes(axis)
    assert note["params"]["reason"] == "too_many_items"


def test_twelve_items_are_still_given_roles(conn, periods):
    _store(conn, _items_rows(12))
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert all(i["role"] is not None for i in axis["reconciling_items"])
    assert _split_notes(axis)[0]["params"].get("reason") != "too_many_items"


def test_items_are_listed_largest_first_by_size(conn, periods):
    _store(conn, _ko_rows())
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    assert [i["item"] for i in axis["reconciling_items"]] == [
        "MaterialReconcilingItems",  # 160
        "ConsolidationEliminations",  # -8, before +2 though lower when signed
        "CorporateNonSegment",
    ]


def test_an_unread_pair_on_another_tag_does_not_make_members_not_read(conn, periods):
    _store(conn, [
        *_ko_rows(),
        row("k", "BusinessSegments=Upstream;Geographical=US;", 50, tag=CONTRACT),
    ])  # fmt: skip
    conn.execute("UPDATE revenue_part_facts SET value = ? WHERE segments = '' AND xbrl_concept = ?",
                 (140 * M, REV))  # fmt: skip
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    (note,) = _split_notes(axis)
    assert note["params"]["reason"] == "items_do_not_match"
    assert note["params"]["unread_members"] == []


def test_an_unread_pair_on_the_split_tag_still_makes_members_not_read(conn, periods):
    _store(conn, [
        *_ko_rows(),
        row("k", "BusinessSegments=Upstream;Geographical=US;", 50, tag=REV),
    ])  # fmt: skip
    # the KO-like rows reconcile, so make the gap unexplained by moving the total
    conn.execute("UPDATE revenue_part_facts SET value = ? WHERE segments = ''", (140 * M,))
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    (note,) = _split_notes(axis)
    assert note["params"]["reason"] == "members_not_read"
    assert note["params"]["unread_members"] == ["Upstream"]


# -- the year-earlier change of reconciling items (#703 item 9) ---------------------------------


def _ko_year(acc, end, filed, *, corporate, filed_corporate=None, elim=-8, extra=None):
    """A Coca-Cola-like year: gross segments A and B, an elimination and a corporate item.
    `filed_corporate` files a corporate item that does not match the gap (`items_do_not_match`);
    `extra` adds one more item."""
    kw = {"end": end, "filed": filed, "tag": REV}
    rows = [
        row(acc, "", 100 + 60 + elim + corporate, **kw),
        row(acc, f"BusinessSegments=A;{GROSS}", 100, **kw),
        row(acc, f"BusinessSegments=B;{GROSS}", 60, **kw),
        row(acc, "ConsolidationItems=ConsolidationEliminations;", elim, **kw),
        row(
            acc,
            "ConsolidationItems=CorporateNonSegment;",
            corporate if filed_corporate is None else filed_corporate,
            **kw,
        ),
    ]
    if extra:
        rows.append(row(acc, f"ConsolidationItems={extra[0]};", extra[1], **kw))
    return rows


def _items(axis):
    return {i["item"]: i["change"] for i in axis["reconciling_items"]}


def test_items_are_compared_with_the_same_items_a_year_earlier(conn, two_years):
    _store(conn, [
        *_ko_year("k18", Y18, "2018-10-31", corporate=3, extra=("MaterialReconcilingItems", 9)),
        *_ko_year("k19", Y19, "2019-10-31", corporate=2, elim=-10),
    ])  # fmt: skip
    axis, _ = _change(conn)
    change = axis["change"]
    assert axis["reconciled"] is True and change["previous_reconciled"] is True
    assert _items(axis) == {
        "ConsolidationEliminations": {
            "previous_value": -8 * M,
            "amount": -2 * M,
            "previous_in_reconciliation": True,
            "previous_role": "reconciling",
            "notes": [],
        },
        "CorporateNonSegment": {
            "previous_value": 3 * M,
            "amount": -1 * M,
            "previous_in_reconciliation": True,
            "previous_role": "reconciling",
            "notes": [],
        },
    }
    # the gap is the items' sum in both years, so its change is theirs
    assert change["previous_gap"] == -5 * M and axis["gap"] == -8 * M
    assert change["gap_change"] == -3 * M
    # the bridge (professor): members' amounts plus reconciled items' amounts = total change
    members = sum(m["change"]["amount"] for m in axis["members"])
    items = sum(c["amount"] for c in _items(axis).values())
    assert members + items == change["total_change"] == -3 * M
    assert change["removed_items"] == [
        {"item": "MaterialReconcilingItems", "previous_value": 9 * M}
    ]
    assert "reconciled_in_one_year" not in _codes(change)
    # members untouched: gross segments that do not add up, so no shares that add to one
    assert not change["parts_add_up"] and "split_not_in_both" in _codes(change)


def test_an_item_filed_only_this_year_has_no_change(conn, two_years):
    _store(conn, [
        *_ko_year("k18", Y18, "2018-10-31", corporate=3),
        *_ko_year("k19", Y19, "2019-10-31", corporate=2, extra=("MaterialReconcilingItems", 9)),
    ])  # fmt: skip
    axis, _ = _change(conn)
    items = _items(axis)
    assert items["MaterialReconcilingItems"] is None
    assert items["CorporateNonSegment"]["amount"] == -1 * M
    assert axis["change"]["removed_items"] == []


@pytest.mark.parametrize("off_year", ["previous", "current"])
def test_a_gap_reconciled_in_one_year_only_gets_a_code(conn, two_years, off_year):
    off = {"filed_corporate": 20}  # the corporate item filed does not close the gap
    _store(conn, [
        *_ko_year("k18", Y18, "2018-10-31", corporate=3, **(off if off_year == "previous" else {})),
        *_ko_year("k19", Y19, "2019-10-31", corporate=6, **(off if off_year == "current" else {})),
    ])  # fmt: skip
    axis, _ = _change(conn)
    change = axis["change"]
    current = off_year != "current"
    assert axis["reconciled"] is current and change["previous_reconciled"] is not current
    (note,) = [n for n in change["notes"] if n["code"] == "reconciled_in_one_year"]
    assert note["params"] == {
        "reconciled": current,
        "previous_reconciled": not current,
        "reason": "items_do_not_match",
    }
    # the items' amounts are still given: they are filed figures on one basis
    assert _items(axis)["CorporateNonSegment"]["previous_in_reconciliation"] is not current


def test_one_year_adding_up_gives_no_reconciled_code(conn, two_years):
    _store(conn, [
        *_split("k18", Y18, "2018-10-31", 150, A=80, B=70),
        *_ko_year("k19", Y19, "2019-10-31", corporate=2),
    ])  # fmt: skip
    axis, _ = _change(conn)
    change = axis["change"]
    assert change["previous_reconciled"] is None and change["previous_gap"] == 0
    assert "reconciled_in_one_year" not in _codes(change)
    assert "split_not_in_both" in _codes(change)
    # since #708 item 1: segments that add up with no elimination are net of sales to one
    # another, these are gross, so the gap change (-6M) would mix two bases and is not given
    assert "intersegment_basis_differs" in _codes(change)
    assert change["gap_change"] is None
    assert all(c is None for c in _items(axis).values())  # no item filed a year earlier


@pytest.mark.parametrize("gross_year", ["current", "previous"])
def test_gross_segments_against_outside_sales_give_no_part_changes(conn, two_years, gross_year):
    # #708 item 1: Exxon's 10-Qs of 2022-23 gave segments net of sales to one another (they
    # add up to revenue); its filings since 2025 give them gross, with the elimination as an item
    net = lambda acc, end, filed: _split(acc, end, filed, 150, A=80, B=70)  # noqa: E731
    gross = lambda acc, end, filed: _ko_year(acc, end, filed, corporate=2)  # noqa: E731
    old, new = (net, gross) if gross_year == "current" else (gross, net)
    _store(conn, [*old("k18", Y18, "2018-10-31"), *new("k19", Y19, "2019-10-31")])
    axis, members = _change(conn)
    change = axis["change"]
    (note,) = [n for n in change["notes"] if n["code"] == "intersegment_basis_differs"]
    assert note["params"] == {"gross": gross_year}
    assert change["total_change"] is not None  # the totals are still compared
    assert change["gap_change"] is None and not change["parts_add_up"]
    for m in members.values():
        assert m["previous_value"] is not None
        assert m["amount"] is m["growth"] is m["contribution"] is m["share_of_change"] is None


def test_outside_sales_and_net_segments_are_on_one_basis(conn, two_years):
    _store(conn, [
        *_split("k18", Y18, "2018-10-31", 150, A=80, B=70),
        *_split("k19", Y19, "2019-10-31", 160, A=88, B=72),
    ])  # fmt: skip
    axis, members = _change(conn)
    assert axis["members_include_intersegment"] is False
    assert axis["intersegment_evidence"] == "no_elimination"
    assert "intersegment_basis_differs" not in _codes(axis["change"])
    assert members["A"]["amount"] == 8 * M


def test_a_recast_between_gives_items_their_previous_value_but_no_amount(conn, two_years):
    q1 = "2018-12-31"
    _store(conn, [
        *_ko_year("k18", Y18, "2018-10-31", corporate=3),
        *_split("q1", q1, "2019-01-30", 40, form="10-Q", quarters=1, A=30, B=10),
        *_split("q1b", q1, "2019-05-01", 40, form="10-Q", quarters=1, A=20, B=20),
        *_ko_year("k19", Y19, "2019-10-31", corporate=2),
    ])  # fmt: skip
    axis, _ = _change(conn)
    change = axis["change"]
    assert "previous_basis_differs" in _codes(change)
    assert change["previous_gap"] == -5 * M and change["gap_change"] is None
    assert _items(axis)["CorporateNonSegment"] == {
        "previous_value": 3 * M,
        "amount": None,
        "previous_in_reconciliation": True,
        "previous_role": "reconciling",
        "notes": [],
    }


def test_no_year_earlier_leaves_the_items_change_empty(conn, periods):
    _store(conn, _ko_rows())
    axis = revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"][0]
    change = axis["change"]
    assert _codes(change) == ["no_previous_period"]
    assert (change["previous_gap"], change["gap_change"], change["previous_reconciled"]) == (
        None,
        None,
        None,
    )
    assert change["removed_items"] == [] and all(c is None for c in _items(axis).values())


def test_a_sum_or_netted_item_gets_no_amount(conn, two_years):
    # Caterpillar-like: the intersegment elimination is netted out of outside sales and
    # EliminationsAndReconcilingItems is the sum of two items; only the corporate item explains
    # the gap in its own right, so only it gets an amount (analyst)
    _store(conn, [*_cat_rows("k18", end=Y18, filed="2018-11-05", corporate=-3),
                  *_cat_rows("k19", end=Y19, filed="2019-11-05")])  # fmt: skip
    (axis,) = [a for a in revenue_parts(conn, "AAPL", 2019, "FY", "2019-12-31")["axes"]]
    items = _items(axis)
    assert items["CorporateNonSegment"]["amount"] == -2 * M
    for name in ("IntersegmentElimination", "EliminationsAndReconcilingItems"):
        assert items[name]["amount"] is None
        assert [n["code"] for n in items[name]["notes"]] == ["item_not_reconciling"]
    assert items["IntersegmentElimination"]["notes"][0]["params"] == {
        "role": "netted_in_outside_sales",
        "previous_role": "netted_in_outside_sales",
    }


def test_a_comparative_item_that_differs_from_its_own_filing_gets_no_amount(conn, two_years):
    # the year earlier's comparative column in k19 says the corporate item was 3; the year
    # earlier's own filing said -3 (a sign flipped, as Caterpillar's eliminations once did)
    k19_prior = _ko_year("k19", Y18, "2019-10-31", corporate=3)
    _store(conn, [
        *_ko_year("k18", Y18, "2018-10-31", corporate=3, filed_corporate=-3),
        *k19_prior,
        *_ko_year("k19", Y19, "2019-10-31", corporate=2),
    ])  # fmt: skip
    axis, _ = _change(conn)
    assert axis["change"]["same_filing"]
    corp = _items(axis)["CorporateNonSegment"]
    assert corp["previous_value"] == 3 * M and corp["amount"] is None
    (note,) = corp["notes"]
    assert note["code"] == "previous_item_differs"
    assert (note["params"]["previous_value"], note["params"]["own_value"]) == (3 * M, -3 * M)
    assert _items(axis)["ConsolidationEliminations"]["amount"] == 0


def test_a_member_that_became_an_item_gives_no_gap_change(conn, two_years):
    kw = {"end": Y18, "filed": "2018-10-31", "tag": REV}
    _store(conn, [
        row("k18", "", 152, **kw),
        row("k18", f"BusinessSegments=A;{GROSS}", 100, **kw),
        row("k18", f"BusinessSegments=B;{GROSS}", 60, **kw),
        row("k18", f"BusinessSegments=Eliminations;{GROSS}", -8, **kw),
        *_ko_year("k19", Y19, "2019-10-31", corporate=0),
    ])  # fmt: skip
    axis, _ = _change(conn)
    change = axis["change"]
    assert change["removed"] == ["Eliminations"] and "members_change" in _codes(change)
    assert change["previous_gap"] == 0 and change["gap_change"] is None


def test_the_new_change_codes_are_catalogued():
    assert "reconciled_in_one_year" in rp.CHANGE_NOTE_CODES
    assert rp.CHANGE_NOTE_CODES[-1] == "intersegment_basis_differs"  # #708 item 1
    assert rp.ITEM_CHANGE_NOTE_CODES == ("item_not_reconciling", "previous_item_differs")


# -- #700 item 2: renames folded in filing order ---------------------------------------------------


def _relabel(
    filed: str, before: dict, after: dict, acc: str | None = None, tier: int = 0
) -> rp.Step:
    """One relabel step: a filing whose split renames members of `before` to `after`."""
    from types import SimpleNamespace

    filing = SimpleNamespace(
        filed_at=date.fromisoformat(filed), accession_no=acc or filed, tier=tier
    )
    view = SimpleNamespace(members=after, decimals=0)
    was = SimpleNamespace(members=before, decimals=0)
    return rp.Step(filing, view, True, False, was)


def test_a_reverted_rename_leaves_the_newest_name():
    # gatekeeper 1 on PR #699: A -> B, then a later filing renames B back to A
    history = [
        _relabel("2024-02-01", {"A": 100.0, "C": 50.0}, {"B": 100.0, "C": 50.0}),
        _relabel("2025-02-01", {"B": 100.0, "C": 50.0}, {"A": 100.0, "C": 50.0}),
    ]
    renames = rp._renames([history])
    assert renames == {"B": "A"}
    # the year earlier filed as B and today's A are compared under one name, A
    assert rp._newest_names(["A", "C"], renames) == {"A": "A", "C": "C"}
    assert rp._newest_names(["B", "C"], renames) == {"B": "A", "C": "C"}
    # the order of the parts' histories does not matter, only the filing dates
    assert rp._renames([history[1:], history[:1]]) == {"B": "A"}


def test_a_chain_of_renames_ends_at_the_newest_name():
    history = [
        _relabel("2024-02-01", {"A": 100.0, "C": 50.0}, {"B": 100.0, "C": 50.0}),
        _relabel("2025-02-01", {"B": 100.0, "C": 50.0}, {"D": 100.0, "C": 50.0}),
    ]
    assert rp._renames([history]) == {"A": "D", "B": "D"}


def test_two_parts_that_disagree_in_one_filing_give_no_rename():
    # analyst 2, design review of #700
    one = [_relabel("2024-02-01", {"A": 100.0, "C": 50.0}, {"B": 100.0, "C": 50.0}, "k24")]
    two = [_relabel("2024-02-01", {"A": 100.0, "C": 50.0}, {"X": 100.0, "C": 50.0}, "k24")]
    assert rp._renames([one, two]) == {}
    assert rp._renames([one, one]) == {"A": "B"}  # two parts that agree are one rename


_NAMES = st.sampled_from(["A", "B", "C", "D", "E"])


@given(
    relabels=st.lists(st.tuples(_NAMES, _NAMES), max_size=8),
    names=st.lists(_NAMES, unique=True, max_size=5),
)
def test_renames_hold_no_cycle_and_every_rename_kept_back_is_a_clash(relabels, names):
    # each relabel in its own filing, a year apart; the split keeps one other member, Z
    history = [
        _relabel(f"{2010 + i}-02-01", {old: 100.0, "Z": 1.0}, {new: 100.0, "Z": 1.0})
        for i, (old, new) in enumerate(relabels)
        if old != new
    ]
    renames = rp._renames([history])
    assert not set(renames.values()) & set(renames)  # no chain, no cycle
    kept = rp._newest_names(names, renames)
    in_clash = {n for g in rp._rename_clashes(names, renames).values() for n in g}
    # every name that keeps its own despite a rename is in a clash note (#696 agreement)
    assert {n for n in names if renames.get(n, n) != kept[n]} <= in_clash


# -- #711 item 1: relabels in one filing that touch one name both ways -----------------------------


def test_a_chain_inside_one_filing_gives_no_rename():
    # gatekeeper 1 on PR #710: X -> Y in one part, Y -> Z in another, same filing
    one = [_relabel("2024-02-01", {"X": 100.0, "C": 50.0}, {"Y": 100.0, "C": 50.0}, "k24")]
    two = [_relabel("2024-02-01", {"Y": 70.0, "C": 50.0}, {"Z": 70.0, "C": 50.0}, "k24")]
    assert rp._renames([one, two]) == {}
    # the same shape with the names in the other order (Z -> Y, Y -> X) gives the same
    three = [_relabel("2024-02-01", {"Z": 100.0, "C": 50.0}, {"Y": 100.0, "C": 50.0}, "k24")]
    four = [_relabel("2024-02-01", {"Y": 70.0, "C": 50.0}, {"X": 70.0, "C": 50.0}, "k24")]
    assert rp._renames([three, four]) == {}


def test_a_swap_inside_one_filing_gives_no_rename_and_keeps_the_others():
    one = [_relabel("2024-02-01", {"A": 100.0, "E": 9.0}, {"B": 100.0, "F": 9.0}, "k24")]
    two = [_relabel("2024-02-01", {"B": 70.0, "C": 50.0}, {"A": 70.0, "C": 50.0}, "k24")]
    assert rp._renames([one, two]) == {"E": "F"}  # E -> F touches neither A nor B


def test_relabels_filed_on_one_day_are_one_group():
    # #711 item 2: a 10-K and a 10-K/A filed the same day are not ordered by accession number
    first = [_relabel("2024-02-01", {"A": 100.0, "C": 50.0}, {"B": 100.0, "C": 50.0}, "0001-24-9")]
    then = [_relabel("2024-02-01", {"B": 100.0, "C": 50.0}, {"A": 100.0, "C": 50.0}, "0001-24-1")]
    assert rp._renames([first + then]) == {}
    # filings that agree on one day are one rename; a later day still reverts it
    agree = [_relabel("2024-02-01", {"A": 100.0, "C": 50.0}, {"B": 100.0, "C": 50.0}, "0001-24-1")]
    later = [_relabel("2025-02-01", {"B": 100.0, "C": 50.0}, {"A": 100.0, "C": 50.0})]
    assert rp._renames([first, agree]) == {"A": "B"}
    assert rp._renames([first, agree, later]) == {"B": "A"}


_PERMUTATIONS = st.permutations(["A", "B", "C", "D", "E"])


@given(
    filings=st.lists(
        st.tuples(st.integers(0, 3), st.lists(st.tuples(_NAMES, _NAMES), min_size=1, max_size=4)),
        max_size=5,
    ),
    order=_PERMUTATIONS,
)
def test_renames_do_not_depend_on_name_or_part_order(filings, order):
    # several relabels per filing, each in its own part; filings fall on four possible days, so
    # two filings often share a day with different accession numbers (#711 item 2)
    def histories(names: dict[str, str]) -> list[list[rp.Step]]:
        return [
            [
                _relabel(
                    f"{2010 + day}-02-01",
                    {names[old]: 100.0 + k, "Z": 1.0},
                    {names[new]: 100.0 + k, "Z": 1.0},
                    f"acc-{i}",
                )
            ]
            for i, (day, relabels) in enumerate(filings)
            for k, (old, new) in enumerate(relabels)
            if old != new
        ]

    plain = rp._renames(histories({n: n for n in "ABCDE"}))
    # the order of the parts (and so of a day's filings) changes nothing
    assert rp._renames(histories({n: n for n in "ABCDE"})[::-1]) == plain
    # renaming every name renames the result the same way: spelling never matters
    sigma = dict(zip("ABCDE", order, strict=True))
    assert rp._renames(histories(sigma)) == {sigma[r]: sigma[n] for r, n in plain.items()}
    assert not set(plain.values()) & set(plain)  # no chain, no cycle


# -- #714 item 1: a note when a contradictory rename is not applied --------------------------------


def _conflict_rows(day_two="2019-01-30"):
    # X -> Y in one quarter and Y -> X in another: a swap, filed on 2019-01-30 (and `day_two`)
    return [
        *_split("q", "2017-12-31", "2018-01-30", 30, form="10-Q", quarters=1, A=20, X=10),
        *_split("qb", "2017-12-31", "2019-01-30", 30, form="10-Q", quarters=1, A=20, Y=10),
        *_split("r", "2018-03-31", "2018-04-30", 25, form="10-Q", quarters=1, A=20, Y=5),
        *_split("rb", "2018-03-31", day_two, 25, form="10-Q", quarters=1, A=20, X=5),
        *_split("k18", Y18, "2018-10-31", 150, A=80, X=70),
        *_split("k19", Y19, "2019-10-31", 160, A=100, Y=60),
    ]  # fmt: skip


def test_a_swap_on_one_day_is_named_in_a_conflict_note(conn, two_years):
    _store(conn, _conflict_rows())
    axis, members = _change(conn)
    change = axis["change"]
    assert [n for n in change["notes"] if n["code"] == "rename_conflict"] == [
        {"code": "rename_conflict", "params": {"members": ["X", "Y"], "filed_at": "2019-01-30"}}
    ]
    # the note changes nothing else: both kept as filed, as members_change says
    assert change["added"] == ["Y"] and change["removed"] == ["X"] and members["Y"] is None
    assert "members_change" in _codes(change) and "member_renamed" not in _codes(change)
    assert "rename_conflict" in rp.CHANGE_NOTE_CODES


def test_one_contradiction_repeated_on_two_days_is_one_note(conn, two_years):
    # analyst 1: later filings repeat the comparatives, so the swap recurs; the newest day names it
    _store(conn, [
        *_conflict_rows(),
        *_split("qc", "2017-12-31", "2019-04-30", 30, form="10-Q", quarters=1, A=20, X=10),
        *_split("rc", "2018-03-31", "2019-04-30", 25, form="10-Q", quarters=1, A=20, Y=5),
    ])  # fmt: skip
    axis, _ = _change(conn)
    conflict = [n["params"] for n in axis["change"]["notes"] if n["code"] == "rename_conflict"]
    assert conflict == [{"members": ["X", "Y"], "filed_at": "2019-04-30"}]


def test_a_conflict_is_found_under_a_name_renamed_before_it(conn, two_years):
    # analyst 2: W -> X on its own, then the X <-> Y swap; the year earlier files W
    rows = [r for r in _conflict_rows() if r.accession_no != "k18"]
    _store(conn, [
        *rows,
        *_split("k18", Y18, "2018-10-31", 150, A=80, W=70),
        *_split("p", "2017-09-30", "2017-10-30", 30, form="10-Q", quarters=1, A=20, W=10),
        *_split("pb", "2017-09-30", "2018-02-28", 30, form="10-Q", quarters=1, A=20, X=10),
    ])  # fmt: skip
    axis, _ = _change(conn)
    assert axis["change"]["removed"] == ["W"] and axis["change"]["added"] == ["Y"]
    conflict = [n["params"] for n in axis["change"]["notes"] if n["code"] == "rename_conflict"]
    assert conflict == [{"members": ["W", "Y"], "filed_at": "2019-01-30"}]


def test_relabels_on_different_days_are_no_conflict(conn, two_years):
    # the same two relabels on two days fold in date order (#700): Y -> X wins, no note
    _store(conn, _conflict_rows(day_two="2019-02-28"))
    axis, _ = _change(conn)
    assert "rename_conflict" not in _codes(axis["change"])


def test_a_later_rename_that_settles_the_names_leaves_no_note(conn, two_years):
    # a later 10-Q relabels X -> Y on its own: the two years are matched, nothing is removed
    _store(conn, [
        *_conflict_rows(),
        *_split("s", "2018-06-30", "2018-07-30", 25, form="10-Q", quarters=1, A=20, X=5),
        *_split("sb", "2018-06-30", "2019-07-30", 25, form="10-Q", quarters=1, A=20, Y=5),
    ])  # fmt: skip
    axis, _ = _change(conn)
    assert "rename_conflict" not in _codes(axis["change"])
    assert axis["change"]["added"] == axis["change"]["removed"] == []


def test_no_conflict_note_without_a_name_on_each_side(conn, two_years):
    # Y is filed on both sides, so only X is removed: nothing new to be the same line
    _store(conn, [*_conflict_rows(), *_split("k18b", Y18, "2018-11-30", 150, A=80, X=40, Y=30)])
    axis, _ = _change(conn)
    assert "X" in axis["change"]["removed"] and not axis["change"]["added"]
    assert "rename_conflict" not in _codes(axis["change"])


def test_rename_conflicts_group_the_dropped_relabels_by_day():
    swap = [
        [_relabel("2024-02-01", {"A": 100.0, "E": 9.0}, {"B": 100.0, "F": 9.0}, "k24")],
        [_relabel("2024-02-01", {"B": 70.0, "C": 50.0}, {"A": 70.0, "C": 50.0}, "k24")],
    ]
    assert rp._rename_conflicts(swap) == [(date(2024, 2, 1), ["A", "B"])]  # E -> F applies
    chain = [
        [_relabel("2024-02-01", {"X": 100.0, "C": 50.0}, {"Y": 100.0, "C": 50.0}, "k24")],
        [_relabel("2024-02-01", {"Y": 70.0, "C": 50.0}, {"Z": 70.0, "C": 50.0}, "k24")],
    ]
    assert rp._rename_conflicts(chain) == [(date(2024, 2, 1), ["X", "Y", "Z"])]
    two_ways = [
        [_relabel("2024-02-01", {"A": 100.0, "C": 50.0}, {"B": 100.0, "C": 50.0}, "k24")],
        [_relabel("2024-02-01", {"A": 100.0, "C": 50.0}, {"X": 100.0, "C": 50.0}, "k24")],
    ]
    assert rp._rename_conflicts(two_ways) == [(date(2024, 2, 1), ["A", "B", "X"])]
    # two unrelated swaps on one day are two groups (professor 1)
    other = [
        [_relabel("2024-02-01", {"C": 30.0, "Q": 1.0}, {"D": 30.0, "Q": 1.0}, "k24")],
        [_relabel("2024-02-01", {"D": 20.0, "Q": 1.0}, {"C": 20.0, "Q": 1.0}, "k24")],
    ]
    assert rp._rename_conflicts(
        [
            *swap[1:],
            *other,
            [_relabel("2024-02-01", {"A": 100.0, "E": 9.0}, {"B": 100.0, "E": 9.0}, "k24")],
        ]
    ) == [
        (date(2024, 2, 1), ["A", "B"]),
        (date(2024, 2, 1), ["C", "D"]),
    ]
    agree = [two_ways[0], two_ways[0]]
    assert rp._rename_conflicts(agree) == [] and rp._renames(agree) == {"A": "B"}
    # a name relabelled two ways is contested: a relabel to it the same day is dropped too
    back = [_relabel("2024-02-01", {"B": 7.0, "C": 5.0}, {"A": 7.0, "C": 5.0}, "k24")]
    assert rp._renames([*two_ways, back]) == {}
    assert rp._rename_conflicts([*two_ways, back]) == [(date(2024, 2, 1), ["A", "B", "X"])]


@given(
    filings=st.lists(
        st.tuples(st.integers(0, 3), st.lists(st.tuples(_NAMES, _NAMES), min_size=1, max_size=4)),
        max_size=5,
    ),
    order=_PERMUTATIONS,
)
def test_rename_conflicts_are_exactly_the_dropped_relabels(filings, order):
    # the #711 generator: relabels per filing, each in its own part, on four possible days
    def histories(names: dict[str, str]) -> list[list[rp.Step]]:
        return [
            [
                _relabel(
                    f"{2010 + day}-02-01",
                    {names[old]: 100.0 + k, "Z": 1.0},
                    {names[new]: 100.0 + k, "Z": 1.0},
                    f"acc-{i}",
                )
            ]
            for i, (day, relabels) in enumerate(filings)
            for k, (old, new) in enumerate(relabels)
            if old != new
        ]

    plain = histories({n: n for n in "ABCDE"})
    conflicts = rp._rename_conflicts(plain)
    # the part order and the spelling of names change nothing
    assert rp._rename_conflicts(plain[::-1]) == conflicts
    sigma = dict(zip("ABCDE", order, strict=True))
    renamed = sorted((d, sorted(sigma[n] for n in g)) for d, g in conflicts)
    assert sorted(rp._rename_conflicts(histories(sigma))) == renamed
    for (day, tier), relabels in rp._relabels(plain).items():
        assert tier == 0  # no amendments here (#714 item 2)
        groups = [set(g) for d, g in conflicts if d == day]
        names = [n for g in groups for n in g]
        assert len(names) == len(set(names))  # groups are disjoint
        # the rule written out apart from the code (professor 2): a relabel applies when its
        # old name is relabelled one way only and is no target, and its new name is not renamed
        pairs = {(r, n) for r, ns in relabels.items() for n in ns}
        targets = {n for _, n in pairs}
        kept = {r: n for r, n in pairs if len(relabels[r]) == 1 and r not in targets}
        kept = {r: n for r, n in kept.items() if n not in relabels}
        assert rp._day_relabels(relabels)[0] == kept
        dropped = pairs - set(kept.items())
        # every dropped pair sits inside one group, and every group is joined by dropped pairs
        assert all(any({r, n} <= g for g in groups) for r, n in dropped)
        for g in groups:
            seen, edges = {min(g)}, [p for p in dropped if set(p) <= g]
            while grow := {x for p in edges if set(p) & seen for x in p} - seen:
                seen |= grow
            assert seen == g
        # no name an applied relabel renames is in a conflict (#711's one-pass rule); its new
        # name may be, as two old names relabelled to one are kept
        assert not set(kept) & set(names)


# -- #714 item 2: a same-day amendment comes after its original ---------------------------------


def _filed_split(acc, members, *, form="10-K", filed="2024-11-01", end="2024-09-30", cik=CIK):
    total = sum(members.values())
    return [
        replace(row(acc, "", total, end=end, filed=filed, form=form), cik=cik),
        *(
            replace(row(acc, f"BusinessSegments={m};", v, end=end, filed=filed, form=form), cik=cik)
            for m, v in members.items()
        ),
    ]


def _renames_of(rows):
    return rp._renames([rp._history(rp._tiered(rows), "BusinessSegments")])


YEAR_BEFORE = _filed_split("a", {"A": 60, "B": 40}, filed="2023-11-01")


@pytest.mark.parametrize("accs", [("k-1", "k-2"), ("k-2", "k-1")])
def test_a_same_day_amendment_reverting_a_relabel_wins_whatever_the_accession(accs):
    # the 10-K misnames A as X; its 10-K/A the same day corrects it back to A
    original, amendment = accs
    rows = [
        *YEAR_BEFORE,
        *_filed_split(original, {"X": 60, "B": 40}),
        *_filed_split(amendment, {"A": 60, "B": 40}, form="10-K/A"),
    ]
    tiered = rp._tiered(rows)
    assert len(tiered) == len(rows)
    assert [r.accession_no for r in tiered] == [r.accession_no for r in rows]
    assert {r.accession_no for r in tiered if r.tier} == {amendment}
    assert _renames_of(rows) == {"X": "A"}
    assert axis_view(tiered, "BusinessSegments").filing.accession_no == amendment
    # without the order (before #714 item 2) the answer hung on the accession numbers: the
    # amendment read last gave X -> A beside A -> X, dropped as a clash; read first, A -> X
    flat = [replace(r, tier=0) for r in tiered]
    before = {} if amendment > original else {"A": "X"}
    assert rp._renames([rp._history(flat, "BusinessSegments")]) == before


def test_a_same_day_amendment_relabel_follows_the_original():
    # the 10-K renames A -> X; the same-day 10-K/A renames X -> Y: a chain in order, not a clash
    rows = [
        *YEAR_BEFORE,
        *_filed_split("k-2", {"X": 60, "B": 40}),
        *_filed_split("k-1", {"Y": 60, "B": 40}, form="10-K/A"),
    ]
    assert _renames_of(rows) == {"A": "Y", "X": "Y"}


@pytest.mark.parametrize(
    "extra",
    [
        # an amendment of last year's 10-K (another own period) the same day
        _filed_split("old-a", {"X": 60, "B": 40}, form="10-K/A", end="2023-09-30"),
        # a second original the same day
        _filed_split("q", {"X": 60, "B": 40}, form="10-Q", end="2024-06-30"),
        # a 10-Q/A beside the 10-K
        _filed_split("qa", {"X": 60, "B": 40}, form="10-Q/A"),
        # an amendment under the company's other CIK (analyst 1: XOM's successor CIK)
        _filed_split("other", {"X": 60, "B": 40}, form="10-K/A", cik="0002115436"),
    ],
)
def test_any_other_same_day_mix_stays_one_group(extra):
    rows = [
        *YEAR_BEFORE,
        *_filed_split("k-2", {"X": 60, "B": 40}),
        *_filed_split("k-1", {"A": 60, "B": 40}, form="10-K/A"),
        *extra,
    ]
    assert not any(r.tier for r in rp._tiered(rows))


def test_an_amendment_alone_or_on_another_day_is_not_tiered():
    rows = [*YEAR_BEFORE, *_filed_split("k", {"A": 60, "B": 40}, form="10-K/A")]
    assert not any(r.tier for r in rp._tiered(rows))
    later = [
        *_filed_split("k", {"A": 60, "B": 40}),
        *_filed_split("ka", {"A": 60, "B": 40}, form="10-K/A", filed="2024-11-02"),
    ]
    assert not any(r.tier for r in rp._tiered(later))


@given(
    accs=st.lists(st.sampled_from(["0001-1", "0001-2", "0001-3", "0002-1"]), min_size=3,
                  max_size=3, unique=True),
    amend=st.booleans(),
)  # fmt: skip
def test_tiers_and_renames_do_not_depend_on_accession_numbers(accs, amend):
    # professor: the tier only refines the order; without an amendment every row is tier 0
    a, k, ka = accs
    rows = [
        *_filed_split(a, {"A": 60, "B": 40}, filed="2023-11-01"),
        *_filed_split(k, {"X": 60, "B": 40}),
        *_filed_split(ka, {"A": 60, "B": 40}, form="10-K/A" if amend else "10-K", end="2024-09-30"),
    ]
    tiered = rp._tiered(rows)
    assert {r.accession_no for r in tiered if r.tier} == ({ka} if amend else set())
    if amend:  # two same-day originals stay ordered by accession number, as before
        assert _renames_of(rows) == {"X": "A"}


# -- one member across its spellings (#727) -----------------------------------------------------


def _spelled(acc, end, a, corporate, filed, name, *, quarters=1, form="10-Q"):
    kw = {"end": end, "quarters": quarters, "filed": filed, "form": form}
    return [
        row(acc, "", a + corporate, **kw),
        row(acc, "BusinessSegments=Upstream;", a, **kw),
        row(acc, f"BusinessSegments={name};", corporate, **kw),
    ]


# Exxon: its 10-Qs spell the corporate line CorporateAndFinancing, its 10-K
# Corporateandfinancingmember (the element is CorporateandfinancingmemberMember; the SEC's
# notes data trims one "Member")
SPELLED_QUARTERS = [
    _spelled("q1", "2018-12-31", 30, 1, "2019-01-30", "CorporateAndFinancing"),
    _spelled("q2", "2019-03-31", 20, 2, "2019-05-01", "CorporateAndFinancing"),
    _spelled("q3", "2019-06-30", 25, 3, "2019-07-31", "CorporateAndFinancing"),
]
SPELLED_YEAR = _spelled(
    "k", "2019-09-30", 100, 10, "2019-10-31", "Corporateandfinancingmember", quarters=4,
    form="10-K",
)  # fmt: skip


def test_spelling_key():
    assert rp.spelling_key("Corporateandfinancingmember") == "corporateandfinancing"
    assert rp.spelling_key("CorporateAndFinancingMember") == "corporateandfinancing"
    assert rp.spelling_key("CorporateAndFinancing") == "corporateandfinancing"
    assert rp.spelling_key("Member") == "member"  # a name is never folded to nothing
    assert rp.spelling_key("NonUsMember") == "nonus"
    assert rp.spelling_key("Oilandgas") == rp.spelling_key("OilAndGas")
    assert rp.spelling_key("Product") != rp.spelling_key("Products")  # no plural folding
    assert rp.spelling_key("SalesDomain") == "salesdomain"  # only "Member" is dropped


def test_q4_a_member_spelled_two_ways_is_one_member():
    # before #727 the year and the quarters named different members: q4_members_differ
    view, code = derive_q4(SPELLED_YEAR, SPELLED_QUARTERS, "BusinessSegments")
    assert code is None and view.derived
    # the newest filing among the four parts is the 10-K: its spelling names the member
    assert view.members == {"Upstream": 25 * M, "Corporateandfinancingmember": 4 * M}
    for _fp, q in view.sources[1:]:
        assert q.notes == [
            {"code": "member_renamed", "params": {"member": "Corporateandfinancingmember",
             "filed_as": "CorporateAndFinancing", "respelled": True}},
        ]  # fmt: skip
    assert view.sources[0][1].notes == []  # the year is read as filed


def test_q4_two_spellings_one_filing_gives_side_by_side_are_two_members():
    year = [*SPELLED_YEAR, row("k", "BusinessSegments=CorporateAndFinancing;", 0)]
    assert rp._spellings([rp._history(year, "BusinessSegments")]) == {}
    view, code = derive_q4(year, SPELLED_QUARTERS, "BusinessSegments")
    assert view is None and code == "q4_members_differ"


def test_two_spellings_on_the_newest_day_fold_nothing():
    # filings on one day are not ordered (#711): which spelling is newest cannot be told
    a = _spelled("a", "2019-03-31", 20, 2, "2019-05-01", "CorporateAndFinancing")
    b = _spelled("b", "2018-03-31", 20, 2, "2019-05-01", "Corporateandfinancing")
    histories = [rp._history(a, "BusinessSegments"), rp._history(b, "BusinessSegments")]
    assert rp._spellings(histories) == {}
    # one day later, the later filing's spelling wins
    c = _spelled("c", "2018-06-30", 20, 2, "2019-05-02", "CORPORATEANDFINANCING")
    assert rp._spellings([*histories, rp._history(c, "BusinessSegments")]) == {
        "CorporateAndFinancing": "CORPORATEANDFINANCING",
        "Corporateandfinancing": "CORPORATEANDFINANCING",
    }


def test_relabels_and_respellings_resolve_to_one_newest_name():
    # a relabel A -> Bee, then a respelling of Bee to BEE: A ends at BEE
    assert rp._with_spellings({"A": "Bee"}, {"Bee": "BEE"}) == {"A": "BEE", "Bee": "BEE"}
    # a respelling, then a relabel of the newest spelling
    assert rp._with_spellings({"BEE": "C"}, {"Bee": "BEE"}) == {"Bee": "C", "BEE": "C"}
    # a relabel of an older spelling reaches the name's other spellings' target too
    assert rp._with_spellings({"Bee": "C"}, {"BEE": "Bee"}) == {"Bee": "C", "BEE": "C"}
    # the two maps disagree on which spelling is newest: the relabel wins, and nothing loops
    assert rp._with_spellings({"ab": "AB"}, {"AB": "ab"}) == {"ab": "AB"}
    assert rp._rename_note("C", "Bee")["params"]["respelled"] is False
    assert rp._rename_note("BEE", "Bee")["params"]["respelled"] is True


def test_a_year_on_year_change_across_spellings_matches_the_member(conn, two_years):
    _store(conn, [
        *_split("k18", Y18, "2018-10-31", 150, Upstream=140, CorporateAndFinancingMember=10),
        *_split("k19", Y19, "2019-10-31", 160, Upstream=148, Corporateandfinancingmember=12),
    ])  # fmt: skip
    axis, members = _change(conn)
    assert "members_change" not in _codes(axis["change"])
    note = {"code": "member_renamed", "params": {"member": "Corporateandfinancingmember",
            "filed_as": "CorporateAndFinancingMember", "respelled": True}}  # fmt: skip
    assert note in axis["change"]["notes"]
    corporate = members["Corporateandfinancingmember"]
    assert corporate["previous_value"] == 10 * M and corporate["amount"] == 2 * M
    assert note in corporate["notes"]


def test_a_series_gives_a_member_one_name_across_its_spellings(conn, periods):
    _store(conn, [r for q in SPELLED_QUARTERS for r in q] + SPELLED_YEAR)
    series = revenue_parts_series(conn, "AAPL", "2019-12-31", years=1)
    names = {
        (p["period"], m["member"], m["series_member"])
        for p in series["periods"]
        for a in p["axes"]
        for m in a["members"]
        if m["member"] != "Upstream"
    }
    # the year (newest period) names it; the quarters keep their filed name in `member`
    assert names == {
        ("FY2019Q1", "CorporateAndFinancing", "Corporateandfinancingmember"),
        ("FY2019Q2", "CorporateAndFinancing", "Corporateandfinancingmember"),
        ("FY2019Q3", "CorporateAndFinancing", "Corporateandfinancingmember"),
        ("FY2019Q4", "Corporateandfinancingmember", "Corporateandfinancingmember"),
        ("FY2019", "Corporateandfinancingmember", "Corporateandfinancingmember"),
    }
    assert series["member_order"]["BusinessSegments"] == [
        "Upstream", "Corporateandfinancingmember",
    ]  # fmt: skip
    assert not [n for n in series["notes"] if n["code"] == "members_change"]
    # one period alone: series_member is the filed name
    one = revenue_parts(conn, "AAPL", 2019, "Q1", "2019-12-31")
    assert all(m["series_member"] == m["member"] for m in one["axes"][0]["members"])


def test_a_series_keeps_two_spellings_one_period_gives_as_two_members():
    results = [
        {"axes": [{"axis": "BusinessSegments", "members": [{"member": "Ab"}, {"member": "AB"}]}]},
        {"axes": [{"axis": "BusinessSegments", "members": [{"member": "ab"}]}]},
    ]
    rp._series_names(results)
    assert [m["series_member"] for r in results for m in r["axes"][0]["members"]] == [
        "Ab", "AB", "ab",
    ]  # fmt: skip


# -- tag choice after folding flat halves (#727 item 2) -----------------------------------------


def test_folding_halves_can_change_which_tag_has_the_most_members():
    kw = {"end": "2019-03-31", "quarters": 1, "filed": "2019-05-01", "form": "10-Q"}
    # CONTRACT: four members, two of them halves of Upstream, so three after folding
    contract = [
        row("q", "BusinessSegments=UpstreamUnitedStates;", 20, tag=CONTRACT, **kw),
        row("q", "BusinessSegments=UpstreamNonUs;", 30, tag=CONTRACT, **kw),
        row("q", "BusinessSegments=Chemical;", 12, tag=CONTRACT, **kw),
        row("q", "BusinessSegments=Downstream;", 40, tag=CONTRACT, **kw),
    ]
    revenues = [  # REV, ranked first by the concept map: three plain members
        row("q", "BusinessSegments=Upstream;", 50, tag=REV, **kw),
        row("q", "BusinessSegments=Chemical;", 12, tag=REV, **kw),
        row("q", "BusinessSegments=Downstream;", 40, tag=REV, **kw),
    ]
    # a tie at three after folding: the concept map's priority picks REV
    view = rp._filing_view([*contract, *revenues], "BusinessSegments", "q")
    assert view.tag == REV and not view.summed
    # REV with two members only: CONTRACT's three (after folding) win, its halves summed
    view = rp._filing_view([*contract, *revenues[1:]], "BusinessSegments", "q")
    assert view.tag == CONTRACT and set(view.summed) == {"Upstream"}
    assert view.members == {"Upstream": 50 * M, "Chemical": 12 * M, "Downstream": 40 * M}


# -- half-like names never read as a half (#727 item 3) -----------------------------------------


def test_unpaired_flat_halves_lists_lone_halves_and_spellings_the_rule_misses(conn):
    kw = {"end": "2019-03-31", "quarters": 1, "filed": "2019-05-01", "form": "10-Q"}
    _store(conn, [
        row("q", "BusinessSegments=UpstreamUnitedStates;", 20, **kw),  # paired below
        row("q", "BusinessSegments=UpstreamNonUs;", 30, **kw),
        row("q", "BusinessSegments=WalmartUS;", 60, **kw),  # no WalmartNonUs anywhere
        row("q", "BusinessSegments=ChemicalNonus;", 7, **kw),  # a spelling flat_half misses
        row("q", "Geographical=WesternHemisphereExcludingUS;", 9, **kw),  # a region axis
        row("q", "BusinessSegments=Chemical;", 12, **kw),  # no half
        row("q2", "BusinessSegments=WalmartUS;", 61, **{**kw, "filed": "2019-08-01"}),
    ])  # fmt: skip
    found = rp.unpaired_flat_halves(conn)
    assert [(f["member"], f["reason"], f["segment"], f["region"], f["filings"]) for f in found] == [
        ("ChemicalNonus", "spelling_not_read", None, None, 1),
        ("WalmartUS", "no_partner", "Walmart", "US", 2),
    ]  # fmt: skip
    assert found[1]["ticker"] == "AAPL" and found[1]["first_filed"] == "2019-05-01"
    assert found[1]["last_filed"] == "2019-08-01"


def test_unpaired_flat_halves_reads_only_filings_on_or_before_as_of(conn):
    kw = {"end": "2019-03-31", "quarters": 1, "form": "10-Q"}
    _store(conn, [
        row("q", "BusinessSegments=UpstreamUnitedStates;", 20, filed="2019-05-01", **kw),
        row("q2", "BusinessSegments=UpstreamNonUs;", 30, filed="2019-08-01", **kw),  # partner later
        row("q3", "BusinessSegments=ChemicalNonus;", 7, filed="2019-09-01", **kw),
        row("q4", "BusinessSegments=SamsClubUS;", 9, filed="2026-12-05", **kw),  # after the default
    ])  # fmt: skip
    # as of 2019-06-30 the US half has no partner yet, and the later spelling is not seen
    early = rp.unpaired_flat_halves(conn, as_of="2019-06-30")
    assert [(f["member"], f["reason"], f["last_filed"]) for f in early] == [
        ("UpstreamUnitedStates", "no_partner", "2019-05-01"),
    ]
    # on the day the partner is filed both halves exist, but in different filings: still unpaired
    mid = rp.unpaired_flat_halves(conn, as_of=date(2019, 8, 1))
    assert [(f["member"], f["reason"]) for f in mid] == [
        ("UpstreamNonUs", "no_partner"),
        ("UpstreamUnitedStates", "no_partner"),
    ]
    # the default is the last day ended in New York (2026-12-04 here): the filing of 2026-12-05
    # is not read
    late = rp.unpaired_flat_halves(conn, now=lambda: datetime(2026, 12, 5, 12, tzinfo=UTC))
    assert [f["member"] for f in late] == [
        "ChemicalNonus", "UpstreamNonUs", "UpstreamUnitedStates",
    ]  # fmt: skip


def test_halves_command_takes_an_as_of(conn, monkeypatch, capsys):
    kw = {"end": "2019-03-31", "quarters": 1, "form": "10-Q"}
    _store(conn, [
        row("q", "BusinessSegments=WalmartUS;", 60, filed="2019-05-01", **kw),
        row("q2", "BusinessSegments=SamsClubUS;", 9, filed="2019-08-01", **kw),
    ])  # fmt: skip
    monkeypatch.setattr(cli, "get_db_connection", lambda: nullcontext(conn))
    assert cli.main(["revenue-parts", "halves", "--as-of", "2019-06-30", "--json"]) == 0
    assert [f["member"] for f in json.loads(capsys.readouterr().out)] == ["WalmartUS"]


# --- backlog #735: a mistyped --as-of is a usage error, refused before any database work ---

_AS_OF_COMMANDS = [
    ["report", "--ticker", "XOM"],
    ["revenue-parts", "show", "--ticker", "XOM"],
    ["revenue-parts", "halves"],
]


def _no_db():
    raise AssertionError("the database was opened for a refused date")


@pytest.mark.parametrize("command", _AS_OF_COMMANDS)
@pytest.mark.parametrize(
    "bad", ["2019-13-01", "2019-02-30", "20191201", "2019-W48-7", "", "١٢٣٤-01-01"]
)
def test_a_mistyped_as_of_is_one_usage_error(command, bad, monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_db_connection", _no_db)
    with pytest.raises(SystemExit) as exit_:
        cli.main([*command, "--as-of", bad])
    assert exit_.value.code == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert f"argument --as-of: expected YYYY-MM-DD, got {bad!r}" in err
    assert "Traceback" not in err


def test_report_passes_a_good_as_of_on_as_a_date(monkeypatch, tmp_path):
    seen = []

    class _Report:
        ticker = "XOM"
        unexplained: list = []
        explained: list = []

        def to_markdown(self):
            return ""

    def fake_build_report(conn, ticker, as_of=None):
        seen.append(as_of)
        return _Report()

    monkeypatch.setattr(cli, "get_db_connection", lambda: nullcontext(None))
    monkeypatch.setattr(cli, "build_report", fake_build_report)
    monkeypatch.setattr(cli, "REPORTS_DIR", tmp_path / "data" / "reports")
    assert cli.main(["report", "--ticker", "XOM", "--as-of", "2019-06-30"]) == 0
    assert cli.main(["report", "--ticker", "XOM"]) == 0
    assert seen == [date(2019, 6, 30), None]


def test_show_passes_a_good_as_of_on_as_a_date(monkeypatch):
    seen = []

    def fake_series(conn, ticker, as_of, years=5):
        seen.append(as_of)
        return {"periods": [], "notes": [], "rows_outside_fiscal_periods": {"rows": 0}}

    monkeypatch.setattr(cli, "get_db_connection", lambda: nullcontext(None))
    monkeypatch.setattr(cli, "revenue_parts_series", fake_series)
    assert cli.main(["revenue-parts", "show", "--ticker", "XOM", "--as-of", "2019-06-30"]) == 0
    assert seen == [date(2019, 6, 30)]


def test_show_with_a_period_passes_a_good_as_of_on_as_a_date(monkeypatch, capsys):
    """Backlog #738 item 2: `revenue-parts show --period … --as-of` hands `revenue_parts` a date."""
    seen = []

    def fake_parts(conn, ticker, year, period, as_of):
        seen.append((ticker, year, period, as_of))
        return {}

    monkeypatch.setattr(cli, "get_db_connection", lambda: nullcontext(None))
    monkeypatch.setattr(cli, "revenue_parts", fake_parts)
    args = ["revenue-parts", "show", "--ticker", "XOM", "--period", "FY2019", "--as-of",
            "2019-06-30", "--json"]  # fmt: skip
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == {}
    assert seen == [("XOM", 2019, "FY", date(2019, 6, 30))]


# -- #775: a derived Q4 is never cut between a 10-K and its same-day 10-K/A --------------------


def _same_day_year(amended, *, form="10-K/A", amended_filed="2019-10-31"):
    """The year's 10-K on the quarters' basis (A 100, B 60), and a second filing of the year."""
    second = [
        row("ka", "", sum(amended.values()), filed=amended_filed, form=form),
        *(row("ka", f"BusinessSegments={m};", v, filed=amended_filed, form=form)
          for m, v in amended.items()),
    ]  # fmt: skip
    return [*_year(), *second]


def _q4_tiered(year):
    tiered = rp._tiered([*year, *(r for q in QUARTERS for r in q)])
    parts = [[r for r in tiered if r.quarters == 4]]
    parts += [[r for r in tiered if r.accession_no == q[0].accession_no] for q in QUARTERS]
    return tiered, derive_q4(parts[0], parts[1:], "BusinessSegments")


def test_q4_a_same_day_amendment_that_moves_the_year_is_refused_not_cut_before():
    # The 10-K/A corrects the year's split the day the 10-K is filed, total unchanged. No date
    # ever saw the 10-K alone (Warren keeps no filing time), and the amendment restates what it
    # amends (Rule 12b-15): the year is the amendment's, the quarters are not on its basis, so
    # the quarter is refused, never derived from the superseded 10-K (#775 analyst)
    tiered, (view, code) = _q4_tiered(_same_day_year({"A": 90, "B": 70}))
    assert {r.accession_no for r in tiered if r.tier} == {"ka"}
    assert (view, code) == (None, "q4_recast")


def test_q4_a_same_day_amendment_that_repeats_the_year_gives_the_newest_presentation():
    tiered, (view, code) = _q4_tiered(_same_day_year({"A": 100, "B": 60}))
    assert {r.accession_no for r in tiered if r.tier} == {"ka"}
    assert code is None and view.members == {"A": 25 * M, "B": 20 * M}
    assert view.filing.accession_no == "ka" and view.changed_later == []
    assert view.cutoff == date(2019, 10, 31)


def test_q4_an_amendment_filed_a_day_later_keeps_the_presentation_a_date_saw():
    # filed the next day, the 10-K alone was public for a day: that presentation is derived,
    # and the amendment is named as a later filing that moved the year (#680)
    tiered, (view, code) = _q4_tiered(
        _same_day_year({"A": 90, "B": 70}, amended_filed="2019-11-01")
    )
    assert not any(r.tier for r in tiered)
    assert code is None and view.members == {"A": 25 * M, "B": 20 * M}
    assert view.cutoff == date(2019, 10, 31)
    assert [(fp, f.accession_no, f.form) for fp, f in view.changed_later] == [
        ("FY", "ka", "10-K/A")
    ]
