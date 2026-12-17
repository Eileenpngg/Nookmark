import json
from datetime import datetime

import pytest

from app.safe_fetch import PhotoRefused
from tests.conftest import signed_in
from tests.test_safe_fetch import jpeg_bytes
from tests.test_save_screenshot import IDENTIFIED, png, save

PHOTO = "https://down-sg.img.susercontent.com/file/abc.jpg"


def new_board(client, name="My Dream Home", description=None):
    return client.post("/boards", json={"name": name, "description": description}).json()


def save_to(client, board_id):
    return client.post("/items/screenshot",
                       files={"image": ("s.png", png(), "image/png")},
                       data={"country": "SG", "identification": json.dumps(IDENTIFIED),
                             "board_id": str(board_id)}).json()


# --- Boards --------------------------------------------------------------------------------

def test_create_and_list_boards(client):
    created = client.post("/boards", json={"name": "  Kitchen Renovation ",
                                           "description": "Warm wood, open shelves"})
    assert created.status_code == 201
    board = created.json()
    assert board["name"] == "Kitchen Renovation"  # trimmed
    assert (board["item_count"], board["cover_item_ids"]) == (0, [])
    assert [b["name"] for b in client.get("/boards").json()] == ["Kitchen Renovation"]


@pytest.mark.parametrize("body", [{"name": ""}, {"name": "   "}, {"name": "x" * 81},
                                  {"name": "ok", "description": "x" * 301}, {}])
def test_board_input_is_checked(client, body):
    assert client.post("/boards", json=body).status_code == 422


def test_item_count_cover_and_last_updated(client, fake_shop):
    board = new_board(client)
    other = new_board(client, "Bedroom")
    first, second = save_to(client, board["id"]), save_to(client, board["id"])
    no_photo = save_to(client, board["id"])
    for item in (first, second):
        client.post(f"/items/{item['id']}/photo", json={"url": PHOTO})

    boards = {b["name"]: b for b in client.get("/boards").json()}
    mine = boards["My Dream Home"]
    assert mine["item_count"] == 3
    # Shop photos only, newest first. The item without one isn't shown with its screenshot.
    assert mine["cover_item_ids"] == [second["id"], first["id"]]
    assert no_photo["id"] not in mine["cover_item_ids"]
    assert boards["Bedroom"]["item_count"] == 0
    # Adding items made it the most recently updated board.
    assert datetime.fromisoformat(mine["updated_at"]) > datetime.fromisoformat(other["updated_at"])
    assert client.get("/boards").json()[0]["name"] == "My Dream Home"


def test_cover_shows_at_most_4(client, fake_shop):
    board = new_board(client)
    for _ in range(6):
        item = save_to(client, board["id"])
        client.post(f"/items/{item['id']}/photo", json={"url": PHOTO})
    assert len(client.get(f"/boards/{board['id']}").json()["cover_item_ids"]) == 4


def test_rename_and_clear_description(client):
    board = new_board(client, description="old")
    changed = client.patch(f"/boards/{board['id']}", json={"name": "Living Room", "description": ""})
    assert (changed.json()["name"], changed.json()["description"]) == ("Living Room", None)
    assert client.patch(f"/boards/{board['id']}", json={"name": None}).status_code == 422


def test_deleting_a_board_keeps_its_items(client):
    board = new_board(client)
    item = save_to(client, board["id"])
    assert client.delete(f"/boards/{board['id']}").status_code == 204
    assert client.get("/boards").json() == []
    assert client.get(f"/items/{item['id']}").json()["board_id"] is None


# --- Items and boards ----------------------------------------------------------------------

def test_items_of_one_board_and_unsorted(client):
    kitchen, bedroom = new_board(client, "Kitchen"), new_board(client, "Bedroom")
    a, b = save_to(client, kitchen["id"]), save_to(client, bedroom["id"])
    loose = save(client).json()

    assert [i["id"] for i in client.get(f"/items?board_id={kitchen['id']}").json()] == [a["id"]]
    assert [i["id"] for i in client.get("/items?unsorted=true").json()] == [loose["id"]]
    assert len(client.get("/items").json()) == 3
    assert b["board_id"] == bedroom["id"]


def test_move_an_item_between_boards(client):
    kitchen, bedroom = new_board(client, "Kitchen"), new_board(client, "Bedroom")
    item = save_to(client, kitchen["id"])
    moved = client.patch(f"/items/{item['id']}", json={"board_id": bedroom["id"]}).json()
    assert moved["board_id"] == bedroom["id"]
    counts = {b["name"]: b["item_count"] for b in client.get("/boards").json()}
    assert counts == {"Kitchen": 0, "Bedroom": 1}
    assert client.patch(f"/items/{item['id']}", json={"board_id": None}).json()["board_id"] is None


# --- Someone else's boards -----------------------------------------------------------------

@pytest.fixture
def bobs_board(client):
    bob = signed_in("bob")
    return client, new_board(bob, "Bob's board")


@pytest.mark.parametrize(("method", "path", "body"), [
    ("GET", "/boards/{id}", None),
    ("PATCH", "/boards/{id}", {"name": "mine now"}),
    ("DELETE", "/boards/{id}", None),
    ("GET", "/items?board_id={id}", None),
])
def test_someone_elses_board_looks_missing(bobs_board, method, path, body):
    alice, board = bobs_board
    response = alice.request(method, path.format(id=board["id"]), json=body)
    assert response.status_code == 404
    assert response.json()["detail"] == "Board not found"


def test_cant_save_or_move_onto_someone_elses_board(bobs_board):
    alice, board = bobs_board
    assert save_to(alice, board["id"]) == {"detail": "Board not found"}
    item = save(alice).json()
    assert alice.patch(f"/items/{item['id']}", json={"board_id": board["id"]}).status_code == 404
    assert alice.get("/boards").json() == []  # bob's board isn't listed for alice


# --- Product photos ------------------------------------------------------------------------

@pytest.fixture
def fake_shop(monkeypatch):
    """The safe downloader, replaced: records the link and returns a JPEG."""
    links = []

    def fetch(url):
        links.append(url)
        if "bad" in url:
            raise PhotoRefused("Photos can only come from Shopee, Lazada or IKEA (not bad.example)")
        return jpeg_bytes((200, 200))
    monkeypatch.setattr("app.routers.items.fetch_photo", fetch)
    return links


def test_set_and_serve_the_product_photo(client, fake_shop):
    board = new_board(client)
    item = save_to(client, board["id"])
    assert item["has_photo"] is False

    updated = client.post(f"/items/{item['id']}/photo", json={"url": PHOTO})
    assert updated.status_code == 200
    assert updated.json()["has_photo"] is True
    assert fake_shop == [PHOTO]

    photo = client.get(f"/items/{item['id']}/photo")
    assert photo.headers["content-type"] == "image/jpeg"
    assert photo.headers["x-content-type-options"] == "nosniff"
    assert "private" in photo.headers["cache-control"]
    assert photo.content[:2] == b"\xff\xd8"
    # The screenshot is still kept, separately.
    assert client.get(f"/items/{item['id']}/image").status_code == 200


def test_refused_photo_link_says_why(client, fake_shop):
    item = save(client).json()
    response = client.post(f"/items/{item['id']}/photo", json={"url": "https://bad.example/x.jpg"})
    assert response.status_code == 422
    assert "not bad.example" in response.json()["detail"]
    assert client.get(f"/items/{item['id']}/photo").status_code == 404


def test_cant_set_a_photo_on_someone_elses_item(client, fake_shop):
    bob = signed_in("bob")
    item = save(bob).json()
    assert client.post(f"/items/{item['id']}/photo", json={"url": PHOTO}).status_code == 404
    assert fake_shop == []  # nothing was downloaded for them
    assert client.get(f"/items/{item['id']}/photo").status_code == 404



# --- Saving from the shop's product page -----------------------------------------------------

def save_product(client, **shop):
    return client.post("/items/screenshot", files={"image": ("s.png", png(), "image/png")},
                       data={"country": "MY", "identification": json.dumps(IDENTIFIED), **shop})


def test_save_with_the_product_page_details(client):
    board = new_board(client)
    item = save_product(client, board_id=str(board["id"]), title="FLÅDIS basket, sedge",
                        price="14.9", currency="SGD",
                        shop_url="https://www.ikea.com/sg/en/p/fladis-basket-sedge-00317411/")
    assert item.status_code == 201
    body = item.json()
    assert (body["title"], body["price"], body["currency"]) == ("FLÅDIS basket, sedge", "14.90", "SGD")
    assert body["shop_url"] == "https://www.ikea.com/sg/en/p/fladis-basket-sedge-00317411/"
    assert body["item_name"] == "seagrass storage basket"  # what the screenshot was identified as
    assert body["board_id"] == board["id"]
    assert body["has_image"] is True and body["has_photo"] is False  # photo comes separately


def test_currency_defaults_to_the_country(client):
    assert save_product(client).json()["currency"] == "MYR"


@pytest.mark.parametrize(("shop", "detail"), [
    ({"shop_url": "http://shop.example/p"}, "Invalid shop_url"),
    ({"shop_url": "javascript:alert(1)"}, "Invalid shop_url"),
    ({"price": "-1"}, "Invalid price"),
    ({"price": "cheap"}, "Invalid price"),
    ({"currency": "dollars"}, "Invalid currency"),
    ({"title": "x" * 301}, "Invalid title"),
])
def test_product_page_details_are_checked(client, shop, detail):
    response = save_product(client, **shop)
    assert (response.status_code, response.json()["detail"]) == (422, detail)
    assert client.get("/items").json() == []  # nothing half-saved
