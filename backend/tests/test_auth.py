import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.pool import StaticPool

from app.auth import hash_token
from app.db import SessionLocal, create_tables
from app.models import Item, User
from app.users import UserError, create_user, main, replace_token
from tests.conftest import signed_in
from tests.test_save_screenshot import png, save

TIKTOK = "https://www.tiktok.com/@a/video/123"

# Every route except /health, with a request that would otherwise be valid enough to reach it.
PROTECTED = [
    ("GET", "/items"),
    ("POST", "/items"),
    ("POST", "/items/screenshot"),
    ("GET", "/items/export"),
    ("GET", "/items/1"),
    ("GET", "/items/1/image"),
    ("PATCH", "/items/1"),
    ("DELETE", "/items/1"),
    ("POST", "/identify"),
]


@pytest.mark.parametrize(("method", "path"), PROTECTED)
def test_every_route_needs_a_token(anon, method, path):
    response = anon.request(method, path)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("header", [
    "Bearer nm_wrong",                 # well formed, unknown
    "Bearer not-even-our-format",
    "Bearer nm_" + "a" * 500,          # too long: rejected before hashing or querying
    "Basic YWxpY2U6c2VjcmV0",          # another scheme
    "nm_nobearerword",
    "",
])
def test_bad_tokens_get_the_same_401(anon, header):
    response = anon.get("/items", headers={"Authorization": header})
    assert response.status_code == 401
    assert response.json() == {"detail": "Missing or invalid access token"}


def test_health_stays_open(anon):
    assert anon.get("/health").status_code == 200


def test_identify_never_processes_an_upload_without_a_token(anon, monkeypatch):
    # The paid model call and the image decoding never run for an unknown caller.
    monkeypatch.setattr("app.routers.identify.prepare_image",
                        lambda data: pytest.fail("upload was processed without a token"))
    response = anon.post("/identify", files={"image": ("s.png", png(), "image/png")},
                         data={"country": "SG"})
    assert response.status_code == 401


# --- Each user sees only their own items ---------------------------------------------------

@pytest.fixture
def bob_item(client):
    """Bob saves an item. Returns (alice's client, bob's client, bob's item id)."""
    bob = signed_in("bob")
    item_id = save(bob).json()["id"]
    return client, bob, item_id


def test_list_and_export_show_only_your_items(bob_item):
    alice, bob, _ = bob_item
    alice.post("/items", json={"url": TIKTOK})
    assert len(alice.get("/items").json()) == 1
    assert len(bob.get("/items").json()) == 1
    assert alice.get("/items?product_type=storage").json() == []  # bob's basket isn't there


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/items/{id}"),
    ("GET", "/items/{id}/image"),
    ("PATCH", "/items/{id}"),
    ("DELETE", "/items/{id}"),
])
def test_someone_elses_item_looks_missing(bob_item, method, path):
    alice, bob, item_id = bob_item
    kwargs = {"json": {"price": "1.00", "currency": "SGD"}} if method == "PATCH" else {}
    response = alice.request(method, path.format(id=item_id), **kwargs)
    assert response.status_code == 404  # same as an id that doesn't exist

    item = bob.get(f"/items/{item_id}").json()  # still there, unchanged
    assert item["price"] is None


def test_saved_items_belong_to_the_saver(client):
    item_id = save(client).json()["id"]
    with SessionLocal() as db:
        assert db.get(Item, item_id).user_id == db.scalar(select(User.id).where(User.name == "alice"))


# --- Tokens and the users command ----------------------------------------------------------

def test_only_the_token_hash_is_stored(anon):
    with SessionLocal() as db:
        user, token, _ = create_user(db, "carol")
        stored = db.execute(text("SELECT token_hash FROM users WHERE id = :id"), {"id": user.id})
        assert stored.scalar() == hash_token(token)
    assert token.startswith("nm_") and len(token) > 40
    assert token not in hash_token(token)


def test_new_token_stops_the_old_one(anon):
    with SessionLocal() as db:
        _, old, _ = create_user(db, "dave")
        new = replace_token(db, "dave")
    assert anon.get("/items", headers={"Authorization": f"Bearer {old}"}).status_code == 401
    assert anon.get("/items", headers={"Authorization": f"Bearer {new}"}).status_code == 200


def test_names_must_be_unique_and_sensible(anon):
    with SessionLocal() as db:
        create_user(db, "erin")
        with pytest.raises(UserError):
            create_user(db, "erin")
        with pytest.raises(UserError):
            create_user(db, "  ")


def test_claim_unowned_gives_old_items_to_the_new_user(anon):
    with SessionLocal() as db:
        db.add_all([Item(item_name="old lamp"), Item(item_name="old rug")])
        db.commit()
        _, token, claimed = create_user(db, "frank", claim_unowned=True)
    assert claimed == 2
    names = {i["item_name"] for i in
             anon.get("/items", headers={"Authorization": f"Bearer {token}"}).json()}
    assert names == {"old lamp", "old rug"}


def test_command_prints_the_token_once(anon, capsys):
    assert main(["create", "gina"]) == 0
    out = capsys.readouterr().out
    token = next(word for word in out.split() if word.startswith("nm_"))
    assert anon.get("/items", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert main(["create", "gina"]) == 1  # duplicate: error, no token


def test_older_database_gets_the_owner_column():
    # A database from before accounts: items table without user_id, and an item in it.
    old = create_engine("sqlite://", poolclass=StaticPool)
    with old.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY, item_name VARCHAR(200))"))
        conn.execute(text("INSERT INTO items (item_name) VALUES ('lamp')"))

    create_tables(old)
    create_tables(old)  # running again changes nothing

    columns = {c["name"] for c in inspect(old).get_columns("items")}
    assert "user_id" in columns
    assert "users" in inspect(old).get_table_names()
    with old.connect() as conn:
        assert conn.execute(text("SELECT item_name, user_id FROM items")).one() == ("lamp", None)
