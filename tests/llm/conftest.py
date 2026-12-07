import pytest

from shared_kernel.database import apply_migrations, get_db_connection
from tests.news.conftest import add_companies


@pytest.fixture
def conn(db_path):
    """A migrated database with the eight Phase 1 companies, as the news tests' (backlog #759)."""
    with get_db_connection(db_path) as conn:
        apply_migrations(conn)
        add_companies(conn)
        yield conn
