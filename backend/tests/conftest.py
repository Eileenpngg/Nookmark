import os

# Tests use an in-memory database, never the real file. Set before the app is imported.
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
# Environment variables win over .env, so tests never see the real Groq key.
os.environ["GROQ_API_KEY"] = "test-key"

import pytest  # noqa: E402
from argon2 import PasswordHasher  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app.auth as auth_module  # noqa: E402
from app.auth import create_account, start_session  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402

# Real settings use 64 MiB and several passes per hash, on purpose. Tests make many accounts,
# so they use cheap settings; the code path is the same.
auth_module.hasher = PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1)
PASSWORD = "correct horse battery"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Tests never fetch real pages. A test can override this to return fake details."""
    monkeypatch.setattr("app.routers.items.fetch_details", lambda link: None)

    def no_groq(jpeg):
        raise AssertionError("test tried to call the real Groq API")

    monkeypatch.setattr("app.routers.identify.identify", no_groq)

    def no_download(url):
        raise AssertionError("test tried to download a real photo")

    monkeypatch.setattr("app.matching.fetch_photo", no_download)

    def no_serpapi(params, client=None):
        raise AssertionError("test tried to call the real SerpApi")

    monkeypatch.setattr("app.shopping._serpapi", no_serpapi)

    def no_upload(jpeg, client=None):
        raise AssertionError("test tried to upload to the real SerpApi")

    monkeypatch.setattr("app.shopping._serpapi_upload", no_upload)


def signed_in(name: str) -> TestClient:
    """A client for a new account <name>@example.com, sending a session token (like the
    extension does) with every request."""
    with SessionLocal() as db:
        user = create_account(db, f"{name}@example.com", PASSWORD)
        token = start_session(db, user, "script")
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
