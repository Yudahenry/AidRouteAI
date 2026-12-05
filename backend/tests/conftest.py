import os
import uuid

import pytest
from fastapi.testclient import TestClient

# Tests need a real Postgres: the invariants under test live in the schema.
os.environ.setdefault("DATABASE_URL", os.environ.get("TEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/aidroute_test"))
os.environ.setdefault("GROQ_API_KEY", "")

from app.config import get_settings  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    get_settings.cache_clear()
    with TestClient(create_app()) as c:
        yield c


def new_session() -> dict[str, str]:
    return {"X-Session-ID": str(uuid.uuid4())}


@pytest.fixture
def session_headers() -> dict[str, str]:
    return new_session()
