import os

# Tests use an in-memory database, never the real file. Set before the app is imported.
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
# Environment variables win over .env, so tests never see the real Groq key.
os.environ["GROQ_API_KEY"] = "test-key"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.users import create_user  # noqa: E402


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Tests never fetch real pages. A test can override this to return fake details."""
    monkeypatch.setattr("app.routers.items.fetch_details", lambda link: None)

    def no_groq(jpeg):
        raise AssertionError("test tried to call the real Groq API")

    monkeypatch.setattr("app.routers.identify.identify", no_groq)


def signed_in(name: str) -> TestClient:
    """A client that sends a new user's token with every request."""
    with SessionLocal() as db:
        _, token, _ = create_user(db, name)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


@pytest.fixture
def anon() -> TestClient:
    """A client with no token. Also gives every test fresh empty tables."""
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    return TestClient(app)


@pytest.fixture
def client(anon) -> TestClient:
    """Signed in as the user 'alice'."""
    return signed_in("alice")
