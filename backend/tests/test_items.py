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
    assert item["category"] is None
    assert item["price"] is None


def test_create_item_rejects_non_url(client):
    response = client.post("/items", json={"url": "not a link"})

    assert response.status_code == 422


def test_list_items_newest_first(client):
    first = add(client, title="first")
    second = add(client, title="second")

    ids = [i["id"] for i in client.get("/items").json()]

    assert ids == [second["id"], first["id"]]


def test_list_items_filters_by_category(client):
    sofa = add(client)
    add(client)
    client.patch(f"/items/{sofa['id']}", json={"category": "furniture"})

    items = client.get("/items", params={"category": "furniture"}).json()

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


def test_patch_rejects_negative_price_and_unknown_category(client):
    item = add(client)

    assert client.patch(f"/items/{item['id']}", json={"price": "-1"}).status_code == 422
    assert client.patch(f"/items/{item['id']}", json={"category": "garden"}).status_code == 422


def test_delete_item(client):
    item = add(client)

    assert client.delete(f"/items/{item['id']}").status_code == 204
    assert client.get(f"/items/{item['id']}").status_code == 404
    assert client.delete(f"/items/{item['id']}").status_code == 404


def test_export_is_not_built_yet(client):
    assert client.get("/items/export").status_code == 501
