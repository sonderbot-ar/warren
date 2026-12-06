"""The coded shape and its guard in the kernel (backlog #749)."""

import dataclasses

import pytest

from domains.analysis import coded as analysis_coded
from shared_kernel.coded import Coded, require_code


def test_analysis_reexports_the_kernel_objects():
    assert analysis_coded.Coded is Coded
    assert analysis_coded.require_code is require_code


def test_require_code_passes_none_and_a_listed_code():
    require_code(None, frozenset({"a"}), "test")
    require_code("a", frozenset({"a"}), "test")


def test_require_code_refuses_any_other_code_naming_the_kind():
    with pytest.raises(RuntimeError, match="unknown test refusal code 'b'"):
        require_code("b", frozenset({"a"}), "test refusal")


def test_coded_is_frozen_and_compares_by_value():
    c = Coded("x", {"n": 1}, "text")
    assert c == Coded("x", {"n": 1}, "text")
    with pytest.raises(dataclasses.FrozenInstanceError):
        c.code = "y"
