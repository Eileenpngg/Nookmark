import io
import json

from PIL import Image
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Item, User

IDENTIFIED = {
    "found": True, "item_name": "seagrass storage basket", "product_type": "storage",
    "colour": "natural", "material": "seagrass", "style": "boho", "brand": None,
    "search_phrases": ["woven seagrass storage basket with handles", "seagrass basket"],
}


def png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (300, 200), "tan").save(buf, format="PNG")
    return buf.getvalue()


def save(client, identification=None, country="SG", source_url=None, image=None):
    data = {"country": country, "identification": json.dumps(identification or IDENTIFIED)}
    if source_url:
        data["source_url"] = source_url
    return client.post(
        "/items/screenshot", files={"image": ("s.jpg", image or png(), "image/jpeg")}, data=data,
    )


def test_save_stores_details_country_and_currency(client):
    item = save(client, source_url="https://www.tiktok.com/@a/video/123").json()

    assert item["item_name"] == "seagrass storage basket"
    assert item["product_type"] == "storage"
    assert item["search_phrase"] == "woven seagrass storage basket with handles"
    assert (item["country"], item["currency"]) == ("SG", "SGD")
    assert item["platform"] == "tiktok"
    assert item["has_image"] is True
    assert item["price"] is None  # never filled in by the AI


def test_saved_image_is_served_as_clean_jpeg(client):
    item = save(client).json()

    response = client.get(f"/items/{item['id']}/image")

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert Image.open(io.BytesIO(response.content)).format == "JPEG"


def test_list_does_not_include_image_bytes(client):
    save(client)

    assert "image" not in client.get("/items").json()[0]


def test_save_ignores_non_web_source_url(client):
    item = save(client, source_url="javascript:alert(1)").json()

    assert item["url"] is None


def test_save_rejects_bad_identification(client):
    bad = {**IDENTIFIED, "product_type": "spaceship"}

    assert save(client, identification=bad).status_code == 422


def test_save_rejects_non_image(client):
    assert save(client, image=b"nope").status_code == 422


def test_image_404_for_item_without_a_screenshot(client):
    # The first version saved pasted links, so old items may have no screenshot.
    with SessionLocal() as db:
        item = Item(user_id=db.scalars(select(User.id)).one(), url="https://www.tiktok.com/@a/video/1")
        db.add(item)
        db.commit()
        item_id = item.id

    assert client.get(f"/items/{item_id}").status_code == 200
    assert client.get(f"/items/{item_id}/image").status_code == 404
