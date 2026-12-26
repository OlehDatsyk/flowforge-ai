"""
Pytest configuration for FlowForge AI.

Forces an isolated, temporary SQLite database (and no AI keys) before any
application module is imported, so the test suite never touches a
developer's real flowforge.db and always exercises the "no AI configured"
path unless a test explicitly monkeypatches a provider.
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.gettempdir()}/flowforge_test.db")
os.environ["OPENAI_API_KEY"] = ""
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["SCHEDULER_POLL_SECONDS"] = "3600"  # keep the background scheduler quiet during tests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from fastapi.testclient import TestClient

TEST_DB_PATH = Path(tempfile.gettempdir()) / "flowforge_test.db"


@pytest.fixture(scope="session", autouse=True)
def _fresh_test_database():
    """Delete any leftover test database exactly once, before the whole
    test session starts -- not per-test, which would pull the SQLite file
    out from under the shared, module-level SQLAlchemy engine and connection
    pool created in database.py."""
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()
    yield
    # Close the pooled connections first: on Windows an open SQLite file
    # cannot be deleted (WinError 32), which turned the last test into an
    # error at teardown.
    from database import engine

    engine.dispose()
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()


@pytest.fixture()
def client():
    import app as app_module

    with TestClient(app_module.app) as c:
        yield c
