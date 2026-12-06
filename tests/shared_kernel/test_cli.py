"""The date types every command line uses (backlogs #735, #738, #741, #744)."""

import argparse
from datetime import UTC, date, datetime

import pytest

from shared_kernel import cli
from shared_kernel.cli import day, month, month_from, utc_instant


@pytest.mark.parametrize(
    ("text", "expected"),
    [("2019-06-30", date(2019, 6, 30)), ("2020-02-29", date(2020, 2, 29)),
     ("0001-01-01", date(1, 1, 1))],
)  # fmt: skip
def test_a_real_day_in_the_one_form_is_read(text, expected):
    assert day(text) == expected


@pytest.mark.parametrize(
    "bad",
    ["2019-13-01", "2019-02-30", "2019-02-29", "20191201", "2019-W48-7", "", "١٢٣٤-01-01",
     "2019-2-1", " 2019-02-01", "2019-02-01 ", "2019-02-01T00:00", "2019-02-01\n"],
)  # fmt: skip
def test_anything_else_is_refused_with_the_form_and_the_text(bad):
    with pytest.raises(argparse.ArgumentTypeError) as refused:
        day(bad)
    assert str(refused.value) == f"expected YYYY-MM-DD, got {bad!r}"


# A time and a month (backlog #741)

NOW = datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def pinned_clock(monkeypatch):
    monkeypatch.setattr(cli, "_now", lambda: NOW)


@pytest.mark.parametrize(
    "text", ["2026-11-20T09:00:00Z", "2020-02-29T23:59:59Z", "2026-12-05T12:00:00Z"]
)
def test_a_past_utc_time_in_the_stored_form_is_returned_unchanged(text, pinned_clock):
    assert utc_instant(text) == text


@pytest.mark.parametrize(
    "bad",
    ["2026-11-20t09:00:00Z", "2026-11-20T09:00:00z", "2026-11-20T09:00:00",
     "2026-11-20T09:00:00+00:00", "2026-11-20 09:00:00Z", "2026-11-20T24:00:00Z",
     "2026-11-20T23:59:60Z", "2019-02-30T09:00:00Z", "2026-11-20T9:00:00Z", "2026-11-20",
     "yesterday", "", "٢٠٢٦-11-20T09:00:00Z", "2026-11-20T09:00:00Z\n"],
)  # fmt: skip
def test_any_other_time_is_refused_with_the_form(bad, pinned_clock):
    with pytest.raises(argparse.ArgumentTypeError) as refused:
        utc_instant(bad)
    assert str(refused.value) == f"expected YYYY-MM-DDTHH:MM:SSZ (UTC), got {bad!r}"


def test_a_time_after_now_is_refused_because_the_cap_would_not_hold(pinned_clock):
    with pytest.raises(argparse.ArgumentTypeError) as refused:
        utc_instant("2026-12-05T12:00:01Z")
    assert str(refused.value) == (
        "'2026-12-05T12:00:01Z' is in the future: AI spend since then is always $0, "
        "so the cap would not hold"
    )


def test_the_clock_is_utc_and_aware():
    assert cli._now().tzinfo is UTC


@pytest.mark.parametrize("text", ["2018-03", "2018-12", "2019-01", "0001-01"])
def test_a_month_in_the_one_form_is_returned_unchanged(text):
    assert month(text) == text


@pytest.mark.parametrize(
    "bad", ["2018-3", "2018", "2018-00", "2018-13", "2018-03-01", "201803", "", " 2018-03",
            "2018-03\n", "٢٠١٨-03"],
)  # fmt: skip
def test_any_other_month_is_refused_with_the_form(bad):
    with pytest.raises(argparse.ArgumentTypeError) as refused:
        month(bad)
    assert str(refused.value) == f"expected YYYY-MM, got {bad!r}"


@pytest.mark.parametrize("text", ["2009-01", "2009-02", "2009-03", "2018-03", "2026-12"])
def test_a_month_on_or_after_the_first_is_returned_unchanged(text):
    assert month_from("2009-01", "the data starts in 2009")(text) == text


@pytest.mark.parametrize("early", ["0001-01", "0018-03", "1018-03", "2008-12"])
def test_a_month_before_the_first_is_refused_with_the_reason(early):
    with pytest.raises(argparse.ArgumentTypeError) as refused:
        month_from("2009-01", "the data starts in 2009")(early)
    assert str(refused.value) == f"{early!r} is before 2009-01: the data starts in 2009"


@pytest.mark.parametrize("bad", ["2018-3", "", "0018-3"])
def test_the_form_is_checked_before_the_floor(bad):
    with pytest.raises(argparse.ArgumentTypeError) as refused:
        month_from("2009-01", "the data starts in 2009")(bad)
    assert str(refused.value) == f"expected YYYY-MM, got {bad!r}"


def test_a_floor_in_the_wrong_form_is_refused_when_built():
    with pytest.raises(argparse.ArgumentTypeError):
        month_from("2009-1", "a typo in the code")


def test_the_floored_month_reads_as_a_month_and_a_shared_check():
    checked = month_from("2009-01", "the data starts in 2009")
    assert checked.__name__ == "month"
    assert checked.__module__ == "shared_kernel.cli"
