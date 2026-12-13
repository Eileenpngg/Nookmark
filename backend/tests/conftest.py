import os

# Tests use an in-memory database, never the real file. Set before the app is imported.
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
# Environment variables win over .env, so tests never see the real Groq key.
os.environ["GROQ_API_KEY"] = "test-key"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Tests never fetch real pages. A test can override this to return fake details."""
    monkeypatch.setattr("app.routers.items.fetch_details", lambda link: None)

    def no_groq(jpeg):
        raise AssertionError("test tried to call the real Groq API")

    monkeypatch.setattr("app.routers.identify.identify", no_groq)


@pytest.fixture
def client() -> TestClient:
    # Fresh empty tables for every test, so tests can't affect each other.
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    return TestClient(app)
