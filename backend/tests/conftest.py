import os

# Tests use an in-memory database, never the real file. Set before the app is imported.
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture
def client() -> TestClient:
    # Fresh empty tables for every test, so tests can't affect each other.
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    return TestClient(app)
