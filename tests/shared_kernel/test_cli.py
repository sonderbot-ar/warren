"""The one day type every command line uses (backlogs #735, #738)."""

import argparse
from datetime import date

import pytest

from shared_kernel.cli import day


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
