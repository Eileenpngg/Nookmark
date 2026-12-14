TIKTOK = "https://www.tiktok.com/@someone/video/123"


def add(client, url=TIKTOK, **extra):
    response = client.post("/items", json={"url": url, **extra})
    assert response.status_code == 201
    return response.json()


def test_create_item_saves_link_and_optional_title(client):
    item = add(client, title="Oak sideboard")

    assert item["id"] > 0
    assert item["url"] == TIKTOK
    assert item["title"] == "Oak sideboard"
    assert item["product_type"] is None
    assert item["price"] is None


def test_create_item_rejects_non_url(client):
    response = client.post("/items", json={"url": "not a link"})

    assert response.status_code == 422


def test_list_items_newest_first(client):
    first = add(client, title="first")
    second = add(client, title="second")

    ids = [i["id"] for i in client.get("/items").json()]

    assert ids == [second["id"], first["id"]]


def test_list_items_filters_by_product_type(client):
    sofa = add(client)
    add(client)
    client.patch(f"/items/{sofa['id']}", json={"product_type": "seating"})

    items = client.get("/items", params={"product_type": "seating"}).json()

    assert [i["id"] for i in items] == [sofa["id"]]


def test_get_item_and_404(client):
    item = add(client)

    assert client.get(f"/items/{item['id']}").json()["id"] == item["id"]
    assert client.get("/items/999").status_code == 404


def test_patch_changes_only_sent_fields(client):
    item = add(client, title="Lamp")

    updated = client.patch(f"/items/{item['id']}", json={"price": "49.90"}).json()

    assert updated["price"] == "49.90"
    assert updated["title"] == "Lamp"


def test_patch_rejects_bad_price_type_and_shop_link(client):
    item = add(client)
    url = f"/items/{item['id']}"

    assert client.patch(url, json={"price": "-1"}).status_code == 422
    assert client.patch(url, json={"product_type": "spaceship"}).status_code == 422
    assert client.patch(url, json={"shop_url": "http://shop.example/x"}).status_code == 422
    assert client.patch(url, json={"shop_url": "javascript:alert(1)"}).status_code == 422


def test_patch_attaches_shop_listing(client):
    item = add(client)
    listing = {"title": "FLÅDIS basket", "price": "14.90", "currency": "SGD",
               "shop_url": "https://www.ikea.com/sg/en/p/fladis-basket-sedge-40322174/"}

    updated = client.patch(f"/items/{item['id']}", json=listing).json()

    assert {k: updated[k] for k in listing} == listing


def test_patch_rejects_bad_currency(client):
    item = add(client)

    for bad in ("sgd", "S$", "DOLLARS"):
        assert client.patch(f"/items/{item['id']}", json={"currency": bad}).status_code == 422


def test_delete_item(client):
    item = add(client)

    assert client.delete(f"/items/{item['id']}").status_code == 204
    assert client.get(f"/items/{item['id']}").status_code == 404
    assert client.delete(f"/items/{item['id']}").status_code == 404


def test_export_is_not_built_yet(client):
    assert client.get("/items/export").status_code == 501
