"""The same-day filing order both stores share (backlog #714 item 2, #719 item 1)."""

from datetime import date

from hypothesis import given
from hypothesis import strategies as st

from domains.fundamentals.filing_order import Filing, later_same_day

DAY = date(2020, 8, 7)
CIK = "0000080424"
FY20 = (2020, "FY")


def _f(acc, form, own=FY20, cik=CIK, day=DAY):
    return Filing(acc, cik, form, day, own)


def test_an_amendment_of_the_same_day_original_comes_after_it():
    assert later_same_day([_f("b", "10-K/A"), _f("a", "10-K")]) == {"b"}
    assert later_same_day([_f("a", "10-Q/A", (2020, "Q1")), _f("b", "10-Q", (2020, "Q1"))]) == {"a"}


def test_two_amendments_of_one_original_both_come_after_it():
    assert later_same_day([_f("k", "10-K"), _f("a1", "10-K/A"), _f("a2", "10-K/A")]) == {
        "a1",
        "a2",
    }


def test_any_other_mix_stays_unordered():
    # a second original that day
    assert later_same_day([_f("k", "10-K"), _f("q", "10-Q"), _f("a", "10-K/A")]) == set()
    # Apple, 2010-01-25: a 10-K/A of the year beside the next quarter's 10-Q
    assert later_same_day([_f("q", "10-Q", (2010, "Q1")), _f("a", "10-K/A", (2009, "FY"))]) == set()
    # an amendment of another period, of another form, under another CIK
    assert later_same_day([_f("k", "10-K"), _f("a", "10-K/A", (2019, "FY"))]) == set()
    assert later_same_day([_f("k", "10-K"), _f("a", "10-Q/A")]) == set()
    assert later_same_day([_f("k", "10-K"), _f("a", "10-K/A", cik="0002115436")]) == set()
    # two amendments, no original
    assert later_same_day([_f("a1", "10-K/A"), _f("a2", "10-K/A")]) == set()


def test_an_unknown_own_period_is_never_ordered():
    assert later_same_day([_f("k", "10-K", None), _f("a", "10-K/A", None)]) == set()
    assert later_same_day([_f("k", "10-K"), _f("a", "10-K/A", None)]) == set()


def test_an_amendment_alone_or_on_another_day_is_not_later():
    assert later_same_day([]) == set()
    assert later_same_day([_f("a", "10-K/A")]) == set()
    nxt = date(2020, 8, 8)
    assert later_same_day([_f("k", "10-K"), _f("a", "10-K/A", day=nxt)]) == set()


def test_a_filing_passed_once_per_row_counts_once():
    rows = [_f("k", "10-K")] * 5 + [_f("a", "10-K/A")] * 3
    assert later_same_day(rows) == {"a"}


FORMS = ["10-K", "10-K/A", "10-Q", "10-Q/A"]
filings = st.lists(
    st.builds(
        Filing,
        st.sampled_from(["a", "b", "c", "d", "e"]),
        st.sampled_from([CIK, "0002115436"]),
        st.sampled_from(FORMS),
        st.sampled_from([DAY, date(2020, 8, 8)]),
        st.sampled_from([FY20, (2020, "Q1"), None]),
    ),
    max_size=8,
).map(lambda fs: list({f.accession_no: f for f in fs}.values()))  # one form per accession


@given(filings, st.randoms(use_true_random=False))
def test_the_order_the_filings_are_given_in_does_not_matter(fs, rnd):
    shuffled = list(fs)
    rnd.shuffle(shuffled)
    assert later_same_day(shuffled) == later_same_day(fs)


@given(filings)
def test_only_amendments_on_a_day_with_their_original_come_later(fs):
    later = later_same_day(fs)
    for f in fs:
        if f.accession_no in later:
            assert f.form.endswith("/A") and f.own is not None
            same_day = [g for g in fs if g.filed_at == f.filed_at and g.accession_no not in later]
            assert len(same_day) == 1 and same_day[0].form == f.form[:-2]
