"""Backlog #807: `track_record` and `run_ranges` called without any option, frozen.

Each of the two calls keeps gaining opt-in fields (`scaled=True` since #785). Every such PR had
to show by hand that a call without the option still gives what `main` gave. These tests freeze
both calls' text and JSON on a hand-made database, so CI shows it instead.

The frozen files are in `tests/evaluation/golden/`. A later change that adds a key to the JSON
must keep it `null` without its option and name it in `NEW_NULL_KEYS`; any other change to a
frozen file fails here. Regenerate the files (`WARREN_WRITE_GOLDEN=1 python -m pytest -n 0
tests/evaluation/test_golden_plain.py`) only for a change meant to alter the plain output, and
say so in the PR. A regeneration freezes the keys named in `NEW_NULL_KEYS` into the files,
so empty that dict in the same change.
"""

import json
import os
from datetime import date
from pathlib import Path

import pytest

from domains.evaluation import run_ranges as RN
from domains.evaluation import track_record as T
from tests.evaluation.conftest import CHOICES
from tests.evaluation.test_run_ranges import history
from tests.evaluation.test_track_record import ASOF, N, origin, q
from tests.evaluation.test_track_record_scaled import own_history

GOLDEN = Path(__file__).parent / "golden"
WRITE = os.environ.get("WARREN_WRITE_GOLDEN") == "1"

# Keys a later change adds to either call's JSON, which must be null without its option. Name the
# key with the PR that added it, e.g. "streak": "#123". Empty when the files were frozen.
NEW_NULL_KEYS: dict[str, str] = {}

RUN_ON = date(2021, 6, 15)
RUN_ID = f"TST_{RUN_ON.isoformat()}_1"


@pytest.fixture
def golden_db(company):
    """Two companies with misses known by 2020-06-01 (TST's own 13, OTH's 25 per horizon 1–3),
    three scored TST origins in 2021 (one quarter inside, one below, one at horizon 2), and
    a 2021-06-15 run with forecast outputs for quarters 1–5 and one
    later year (Y3, which the range leaves out, as on real runs)."""
    history(company, "OTH")
    own_history(company)
    origin(company, date(2021, 3, 15), [q(1, "FY2021Q1"), q(2, "FY2021Q2", rev=104.0)],
           bench={"FY2021Q1": (95.0, 9.0), "FY2021Q2": (99.0, None)})  # fmt: skip
    origin(company, date(2021, 1, 4), [q(1, "FY2020Q4", rev=80.0, ebit=7.0, end="2020-12-31")])
    origin(company, date(2021, 2, 1), [q(1, "FY2021Q1", rev=101.0)])
    origin(company, RUN_ON, [])  # the run asked about; its quarters are not reported by 2021-07-01
    periods = ["FY2021Q2", "FY2021Q3", "FY2021Q4", "FY2022Q1", "FY2022Q2"]
    outputs = [("revenue", p, 100.0 + i) for i, p in enumerate(periods, start=1)]
    outputs += [("ebit", p, 10.0 + i / 10) for i, p in enumerate(periods, start=1)]
    outputs += [("revenue", "Y3", 430.0), ("ebit", "Y3", 43.0)]
    company.executemany(
        "INSERT INTO run_outputs (run_id, name, period, value) VALUES (?, ?, ?, ?)",
        [(RUN_ID, name, period, value) for name, period, value in outputs],
    )
    # every real run stores the owner's choices (v0.5.1); with none, `choices_differ` would fire
    # on "not recorded" (backlog #846), which is not what these files freeze
    run_ids = [r[0] for r in company.execute("SELECT run_id FROM runs")]
    company.executemany(
        "INSERT INTO assumptions (run_id, name, period, value, source, method) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [(rid, a.name, a.period, a.value, a.source, a.method)
         for rid in run_ids for a in (c.as_assumption() for c in CHOICES.values())],
    )  # fmt: skip
    company.commit()
    return company


def _as_json(d: dict) -> str:
    return json.dumps(d, indent=1, ensure_ascii=False) + "\n"


def _new_keys(got, want, path="$"):
    """Remove from `got` (in place) the keys `want` lacks; each must be in NEW_NULL_KEYS and null.
    Returns the problems found."""
    problems = []
    if isinstance(got, dict) and isinstance(want, dict):
        for key in [k for k in got if k not in want]:
            if key not in NEW_NULL_KEYS:
                problems.append(f"{path}.{key}: new key not named in NEW_NULL_KEYS")
            elif got[key] is not None:
                problems.append(f"{path}.{key}: new key is {got[key]!r} without its option")
            del got[key]
        for key in got:
            problems += _new_keys(got[key], want[key], f"{path}.{key}")
    elif isinstance(got, list) and isinstance(want, list) and len(got) == len(want):
        for i, (g, w) in enumerate(zip(got, want, strict=True)):
            problems += _new_keys(g, w, f"{path}[{i}]")
    return problems


def _check(name: str, d: dict, text: str) -> None:
    json_path, text_path = GOLDEN / f"{name}.json", GOLDEN / f"{name}.txt"
    if WRITE:
        GOLDEN.mkdir(exist_ok=True)
        json_path.write_text(_as_json(d), encoding="utf-8")
        text_path.write_text(text + "\n", encoding="utf-8")
    want = json.loads(json_path.read_text(encoding="utf-8"))
    got = json.loads(_as_json(d))
    assert _new_keys(got, want) == []
    assert _as_json(got) == json_path.read_text(encoding="utf-8")
    assert text + "\n" == text_path.read_text(encoding="utf-8")


def test_track_record_without_options_is_frozen(golden_db):
    rec = T.track_record(golden_db, "TST", ASOF, N)
    _check("track_record_plain", rec.to_dict(), T.render(rec))


def test_run_ranges_without_options_is_frozen(golden_db):
    out = RN.run_ranges(golden_db, RUN_ID, N)
    _check("run_ranges_plain", out.to_dict(), RN.render(out))


def test_the_frozen_files_hold_real_bands_and_cells():
    """The fixture reaches the parts the options add to: bands with numbers, judged or counted
    coverage and track-record cells, and rows with a benchmark."""
    rr = json.loads((GOLDEN / "run_ranges_plain.json").read_text(encoding="utf-8"))
    assert any(b["revenue"] and b["ebit"] for q in rr["quarters"] for b in q["bands"])
    assert any(q["horizon"] > 4 for q in rr["quarters"])
    tr = json.loads((GOLDEN / "track_record_plain.json").read_text(encoding="utf-8"))
    assert tr["rows"] and tr["summaries"]
    held = {x["ranges"]["pooled"]["held"] for r in tr["rows"] for x in r["items"].values()}
    assert {"inside", "below", "above"} <= held
    assert any(x["closer"] == "warren" for r in tr["rows"] for x in r["items"].values())
    assert all(c["n"] > 0 for c in rr["coverage"])


def test_new_keys_must_be_named_and_null(monkeypatch):
    want = {"a": 1, "b": [{"c": 2}]}
    assert _new_keys({"a": 1, "b": [{"c": 2}]}, want) == []
    assert _new_keys({"a": 1, "x": None, "b": [{"c": 2}]}, want) == [
        "$.x: new key not named in NEW_NULL_KEYS"
    ]
    monkeypatch.setitem(NEW_NULL_KEYS, "x", "#test")
    got = {"a": 1, "b": [{"c": 2, "x": None}], "x": None}
    assert _new_keys(got, want) == [] and got == want
    assert _new_keys({"a": 1, "b": [{"c": 2, "x": 0}]}, want) == [
        "$.b[0].x: new key is 0 without its option"
    ]
