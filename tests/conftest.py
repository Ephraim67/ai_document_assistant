"""Shared pytest fixtures.

These tests are UNIT and API-VALIDATION tests: they run with no Docker,
no database, no MinIO, and no API keys. Anything that would touch an
external service is either tested directly (pure functions) or through
FastAPI's TestClient with the network-touching parts never reached.

Run from the project root:

    pytest            # everything
    pytest -v         # verbose, one line per test
    pytest tests/test_chunking.py   # one file
"""

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="session")
def client():
    """TestClient WITHOUT lifespan startup.

    Instantiated directly (not as a context manager) so the lifespan
    never runs — it would try to reach Postgres/MinIO. These API tests
    only exercise validation and auth-guard behavior, which happens
    BEFORE any database access.
    """
    return TestClient(app, raise_server_exceptions=False)