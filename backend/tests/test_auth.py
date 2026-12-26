from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.pool import StaticPool

from app.auth import COOKIE, hash_token
from app.db import SessionLocal, create_tables
from app.main import app
from app.models import AuthSession, Item, User
from app.users import main
from tests.conftest import PASSWORD, signed_in
from tests.test_save_screenshot import png, save

TIKTOK = "https://www.tiktok.com/@a/video/123"
WEB = "http://localhost:5180"  # the web app's address (CORS_ORIGINS)


@pytest.fixture
def web(anon):
    """A browser on the web app: HTTPS (the cookie is Secure), sends the web app's Origin."""
    return TestClient(app, base_url="https://testserver", headers={"Origin": WEB})


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)
    clock = Clock()
    monkeypatch.setattr("app.auth.now", lambda: clock.now)
    return clock


def signup(http, email="eileen@example.com", password=PASSWORD, **extra):
    return http.post("/auth/signup", json={"email": email, "password": password, **extra})


def login(http, email="eileen@example.com", password=PASSWORD, **extra):
    return http.post("/auth/login", json={"email": email, "password": password, **extra})


# --- Sign up -------------------------------------------------------------------------------

def test_signup_signs_you_in_with_a_safe_cookie(web):
    response = signup(web, email="  Eileen@Example.com ")
    assert response.status_code == 201
    assert response.json() == {"email": "eileen@example.com", "token": None}

    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}=nm_")
    for part in ["HttpOnly", "Secure", "SameSite=lax", "Path=/", "Max-Age=2592000"]:
        assert part in cookie
    assert web.get("/auth/me").json()["email"] == "eileen@example.com"


def test_without_remember_me_the_cookie_ends_with_the_browser(web):
    cookie = signup(web, remember=False).headers["set-cookie"]
    assert "Max-Age" not in cookie and "expires" not in cookie.lower()


def test_password_is_stored_as_an_argon2id_hash(web):
    signup(web)
    with SessionLocal() as db:
        stored = db.scalar(select(User.password_hash))
    assert stored.startswith("$argon2id$")
    assert PASSWORD not in stored


@pytest.mark.parametrize(("email", "password", "code", "detail"), [
    ("EILEEN@example.com", PASSWORD, 409, "An account with this email already exists"),
    ("not-an-email", PASSWORD, 422, "Enter a valid email address"),
    ("a@b.co", "short", 422, "Password must be 8 to 128 characters"),
    ("a@b.co", "x" * 129, 422, "Password must be 8 to 128 characters"),
])
def test_signup_checks(web, email, password, code, detail):
    signup(web)
    response = signup(web, email=email, password=password)
    assert (response.status_code, response.json()["detail"]) == (code, detail)


# --- Log in --------------------------------------------------------------------------------

def test_login_with_any_capitalisation(web, anon):
    signup(anon)
    response = login(web, email="EILEEN@example.com")
    assert response.status_code == 200
    assert COOKIE in response.headers["set-cookie"]


def test_wrong_email_and_wrong_password_look_the_same(anon):
    signup(anon)
    wrong_password = login(anon, password="wrong password")
    no_account = login(anon, email="nobody@example.com")
    assert wrong_password.status_code == no_account.status_code == 401
    assert wrong_password.json() == no_account.json() == {"detail": "Wrong email or password"}


def test_extension_gets_a_token_instead_of_a_cookie(anon):
    signup(anon)
    response = anon.post("/auth/login", json={"email": "eileen@example.com", "password": PASSWORD,
                                              "client": "extension"},
                         headers={"Origin": "chrome-extension://abcdefghijklmnop"})
    assert "set-cookie" not in response.headers
    token = response.json()["token"]
    me = anon.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["email"] == "eileen@example.com"


def test_guessing_is_stopped_after_5_wrong_passwords(anon, clock):
    signup(anon)
    for _ in range(5):
        assert login(anon, password="guess guess").status_code == 401
    blocked = login(anon)  # even the right password, for now
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"] == "900"

    clock.now += timedelta(minutes=16)
    assert login(anon).status_code == 200


def test_one_address_trying_many_emails_is_stopped(anon):
    for n in range(20):
        login(anon, email=f"user{n}@example.com")
    assert login(anon, email="someone-new@example.com").status_code == 429


# --- Sessions ------------------------------------------------------------------------------

def test_logout_ends_the_session_on_the_server(web):
    token = signup(web).cookies[COOKIE]
    response = web.post("/auth/logout")
    assert response.status_code == 204
    assert 'nookmark_session=""' in response.headers["set-cookie"]  # cookie cleared
    # The old token is dead even if someone kept a copy.
    stolen = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    assert stolen.get("/auth/me").status_code == 401


def test_sessions_expire(anon, clock):
    signup(anon)
    token = login(anon, client="extension").json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    clock.now += timedelta(days=29)
    assert anon.get("/auth/me", headers=headers).status_code == 200
    clock.now += timedelta(days=2)
    assert anon.get("/auth/me", headers=headers).status_code == 401


def test_only_the_session_token_hash_is_stored(anon):
    signup(anon)
    token = login(anon, client="extension").json()["token"]
    with SessionLocal() as db:
        hashes = db.scalars(select(AuthSession.token_hash)).all()
    assert hash_token(token) in hashes
    assert token not in hashes


# --- Requests from other websites (CSRF) ----------------------------------------------------

def test_cookie_changes_must_come_from_the_web_app(web):
    signup(web)
    item_id = web.post("/items", json={"url": TIKTOK}).json()["id"]

    evil = web.patch(f"/items/{item_id}", json={"title": "x"}, headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403
    no_origin = web.delete(f"/items/{item_id}", headers={"Origin": ""})
    assert no_origin.status_code == 403
    assert web.patch(f"/items/{item_id}", json={"title": "ok"}).status_code == 200


def test_token_requests_dont_need_an_origin(client):
    # A token isn't sent automatically by the browser, so another site can't use it.
    item_id = client.post("/items", json={"url": TIKTOK}).json()["id"]
    response = client.patch(f"/items/{item_id}", json={"title": "x"},
                            headers={"Origin": "https://evil.example"})
    assert response.status_code == 200


@pytest.mark.parametrize("path", ["/auth/login", "/auth/signup"])
def test_other_sites_cant_sign_you_in(anon, path):
    response = anon.post(path, json={"email": "a@b.co", "password": PASSWORD},
                         headers={"Origin": "https://evil.example"})
    assert response.status_code == 403


def test_cors_allows_the_web_app_with_cookies_only(anon):
    def preflight(origin):
        return anon.options("/items", headers={
            "Origin": origin, "Access-Control-Request-Method": "PATCH"})
    ok = preflight(WEB)
    assert ok.headers["access-control-allow-origin"] == WEB
    assert ok.headers["access-control-allow-credentials"] == "true"
    assert "access-control-allow-origin" not in preflight("https://evil.example").headers


# --- Every route needs a session, and you only see your own items -----------------------------

PROTECTED = [
    ("GET", "/auth/me"), ("POST", "/auth/logout"),
    ("GET", "/items"), ("POST", "/items"), ("POST", "/items/screenshot"),
    ("GET", "/items/export"), ("GET", "/items/1"), ("GET", "/items/1/image"),
    ("PATCH", "/items/1"), ("DELETE", "/items/1"), ("POST", "/identify"),
    ("GET", "/items/1/photo"), ("POST", "/items/1/photo"),
    ("GET", "/boards"), ("POST", "/boards"), ("GET", "/boards/1"),
    ("PATCH", "/boards/1"), ("DELETE", "/boards/1"), ("POST", "/matches"),
    ("POST", "/shopping/matches"), ("POST", "/shopping/link"), ("POST", "/shopping/visual"),
]


@pytest.mark.parametrize(("method", "path"), PROTECTED)
def test_every_route_needs_a_session(anon, method, path):
    response = anon.request(method, path)
    assert response.status_code == 401
    assert response.json() == {"detail": "Please log in"}


@pytest.mark.parametrize("header", [
    "Bearer nm_wrong", "Bearer not-even-our-format", "Bearer nm_" + "a" * 500,
    "Basic YWxpY2U6c2VjcmV0", "",
])
def test_bad_tokens_get_the_same_401(anon, header):
    assert anon.get("/items", headers={"Authorization": header}).status_code == 401


def test_health_stays_open(anon):
    assert anon.get("/health").status_code == 200


def test_identify_never_processes_an_upload_without_a_session(anon, monkeypatch):
    monkeypatch.setattr("app.routers.identify.prepare_image",
                        lambda data: pytest.fail("upload was processed without a session"))
    response = anon.post("/identify", files={"image": ("s.png", png(), "image/png")},
                         data={"country": "SG"})
    assert response.status_code == 401


@pytest.fixture
def bob_item(client):
    """Bob saves an item. Returns (alice's client, bob's client, bob's item id)."""
    bob = signed_in("bob")
    return client, bob, save(bob).json()["id"]


def test_list_and_export_show_only_your_items(bob_item):
    alice, bob, _ = bob_item
    alice.post("/items", json={"url": TIKTOK})
    assert len(alice.get("/items").json()) == 1
    assert len(bob.get("/items").json()) == 1
    assert alice.get("/items?product_type=storage").json() == []


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/items/{id}"), ("GET", "/items/{id}/image"),
    ("PATCH", "/items/{id}"), ("DELETE", "/items/{id}"),
])
def test_someone_elses_item_looks_missing(bob_item, method, path):
    alice, bob, item_id = bob_item
    kwargs = {"json": {"price": "1.00", "currency": "SGD"}} if method == "PATCH" else {}
    assert alice.request(method, path.format(id=item_id), **kwargs).status_code == 404
    assert bob.get(f"/items/{item_id}").json()["price"] is None


# --- The account command -------------------------------------------------------------------

def test_claim_unowned(anon, capsys):
    signup(anon)
    with SessionLocal() as db:
        db.add_all([Item(item_name="old lamp"), Item(item_name="old rug")])
        db.commit()
    assert main(["claim-unowned", "eileen@example.com"]) == 0
    assert "2 item(s)" in capsys.readouterr().out
    token = login(anon, client="extension").json()["token"]
    items = anon.get("/items", headers={"Authorization": f"Bearer {token}"}).json()
    assert {i["item_name"] for i in items} == {"old lamp", "old rug"}


def test_reset_password_signs_out_everywhere(anon):
    signup(anon)
    old_token = login(anon, client="extension").json()["token"]
    answers = iter(["a brand new password"] * 2)
    assert main(["reset-password", "eileen@example.com"], ask=lambda _: next(answers)) == 0

    assert anon.get("/auth/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 401
    assert login(anon).status_code == 401
    assert login(anon, password="a brand new password").status_code == 200


def test_reset_password_needs_matching_passwords(anon):
    signup(anon)
    answers = iter(["first password", "second password"])
    assert main(["reset-password", "eileen@example.com"], ask=lambda _: next(answers)) == 1
    assert login(anon).status_code == 200  # unchanged


def test_script_token(anon, capsys):
    signup(anon)
    assert main(["script-token", "eileen@example.com"]) == 0
    token = next(w for w in capsys.readouterr().out.split() if w.startswith("nm_"))
    assert anon.get("/items", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert main(["script-token", "nobody@example.com"]) == 1


# --- Older databases -------------------------------------------------------------------------

def test_database_from_before_accounts_gets_the_owner_column():
    old = create_engine("sqlite://", poolclass=StaticPool)
    with old.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY, item_name VARCHAR(200))"))
        conn.execute(text("INSERT INTO items (item_name) VALUES ('lamp')"))
    create_tables(old)
    create_tables(old)  # running again changes nothing
    assert "user_id" in {c["name"] for c in inspect(old).get_columns("items")}
    with old.connect() as conn:
        assert conn.execute(text("SELECT item_name, user_id FROM items")).one() == ("lamp", None)


def test_database_from_the_access_token_version_is_upgraded():
    old = create_engine("sqlite://", poolclass=StaticPool)
    with old.begin() as conn:
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, name VARCHAR(60), "
                          "token_hash VARCHAR(64), created_at DATETIME)"))
        conn.execute(text("INSERT INTO users (name, token_hash) VALUES ('eileen', 'abc')"))
        conn.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY, item_name VARCHAR(200), "
                          "user_id INTEGER REFERENCES users (id))"))
        conn.execute(text("INSERT INTO items (item_name, user_id) VALUES ('lamp', 1)"))
    create_tables(old)

    columns = {c["name"] for c in inspect(old).get_columns("users")}
    assert {"email", "password_hash"} <= columns and "token_hash" not in columns
    with old.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM users")).scalar() == 0
        # The item is kept, waiting for claim-unowned.
        assert conn.execute(text("SELECT item_name, user_id FROM items")).one() == ("lamp", None)


@pytest.mark.parametrize(("answer", "left"), [("y", 0), ("n", 2), ("", 2)])
def test_delete_unowned_asks_first(client, capsys, answer, left):
    mine = save(client).json()
    with SessionLocal() as db:
        db.add_all([Item(item_name="old lamp"), Item(item_name="old rug")])
        db.commit()
    assert main(["delete-unowned"], confirm=lambda _: answer) == 0
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Item).where(Item.user_id.is_(None))) == left
        assert db.get(Item, mine["id"]) is not None  # owned items are never touched
