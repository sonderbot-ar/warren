import pytest

from domains.llm import __main__ as cli
from domains.llm.client import FakeClient
from shared_kernel.database import apply_migrations, get_db_connection
from tests.llm.test_extract import answer
from tests.news.conftest import add_companies


@pytest.fixture
def conn(db_path):
    """A migrated database with the eight Phase 1 companies, as the news tests' (backlog #759)."""
    with get_db_connection(db_path) as conn:
        apply_migrations(conn)
        add_companies(conn)
        yield conn


@pytest.fixture
def wired(conn, db_path, tmp_path, monkeypatch):
    """The CLI on the test database, with a fake model and a report folder in tmp."""
    monkeypatch.setattr(
        cli, "get_db_connection", lambda path=None: get_db_connection(path or db_path)
    )
    monkeypatch.setattr(cli, "DB_PATH", db_path)
    monkeypatch.setattr(cli, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    fake = FakeClient(answer())
    monkeypatch.setattr(cli, "AnthropicClient", lambda key: fake)
    return fake
