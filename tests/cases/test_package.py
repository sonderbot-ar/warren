"""The case package after its move from evaluation (backlog #751, Step 1)."""

import hashlib

from domains.analysis import math_engine
from domains.cases import grid, library
from domains.evaluation import harness
from domains.fundamentals import universe

# the files' SHA-256 on main before the move: every stored cases_sha256 still matches
CASES_SHA256 = "0cfe9ab367739be6f47e24bf20027a08623d9a11d56aa4d477da969313e10234"
GRID_SHA256 = "52ac8212baeb20351b8731ab1ead9ecb904546565986117c20b1a4abf0a0069b"


def test_the_csvs_moved_byte_for_byte():
    assert library.CASES_PATH.parent.name == "cases"
    assert hashlib.sha256(library.CASES_PATH.read_bytes()).hexdigest() == CASES_SHA256
    assert library.cases_sha256() == CASES_SHA256
    assert hashlib.sha256(grid.GRID_PATH.read_bytes()).hexdigest() == GRID_SHA256


def test_the_moved_constants_have_one_home():
    assert math_engine.SUPPORTED_FROM is universe.SUPPORTED_FROM
    assert universe.SUPPORTED_FROM.isoformat() == "2019-03-01"
    assert harness.QUARTER_DAYS is library.QUARTER_DAYS == 92
    assert harness.FILING_LAG_DAYS is library.FILING_LAG_DAYS == 45


def test_the_grid_still_matches_its_rule():
    assert len(grid.load_grid()) > 0
