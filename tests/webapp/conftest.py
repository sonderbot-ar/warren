import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from webapp.answer import NoRun
from webapp.app import create_app

# 18:00 UTC on nov.04 is 13:00 in New York, so the last ended day is nov.03
NOW = datetime(2026, 11, 4, 18, 0, tzinfo=UTC)
LATEST = "2026-11-03"


@pytest.fixture
def client(db_path):
    return TestClient(create_app(db_path=db_path, clock=lambda: NOW), follow_redirects=False)


@pytest.fixture
def answer_client():
    """A test app that serves only the stored answer for AAPL on 30 Oct 2026 (`fixtures/`) and
    never touches a database; shared by the answer and cells tests."""
    bundle = json.loads(
        (Path(__file__).parent / "fixtures" / "answer_aapl_2026-10-30.json").read_text("utf-8")
    )

    def loader(ticker, corte):
        if (ticker, corte) != ("AAPL", date(2026, 10, 30)):
            raise NoRun(f"{ticker} {corte}")
        return bundle

    return TestClient(create_app(clock=lambda: NOW, bundle_loader=loader), follow_redirects=False)
