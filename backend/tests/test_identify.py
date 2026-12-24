import io

from PIL import Image

from app.search_links import Country, build_search_links
from app.vision import Identification, RateLimited, VisionError

FOUND = Identification(
    found=True, item_name="rattan floor lamp", product_type="lighting", colour="natural",
    material="rattan", style="boho", brand=None, search_phrases=["rattan floor lamp"],
)


def png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (200, 200), "white").save(buf, format="PNG")
    return buf.getvalue()


def post(client, data=None, country="MY"):
    return client.post(
        "/identify",
        files={"image": ("shot.png", data or png(), "image/png")},
        data={"country": country},
    )


def test_identify_returns_details_and_country_links(client, monkeypatch):
    monkeypatch.setattr("app.routers.identify.identify", lambda jpeg: FOUND)

    body = post(client, country="SG").json()

    assert body["identification"]["item_name"] == "rattan floor lamp"
    urls = [link["url"] for link in body["search_links"]]
    assert "https://shopee.sg/search?keyword=rattan%20floor%20lamp" in urls


def test_shop_searches_use_the_item_name_not_the_detailed_phrase(client, monkeypatch):
    vase = FOUND.model_copy(update={"item_name": "Ceramic Vase",
                                    "search_phrases": ["cream ceramic vase with handles"]})
    monkeypatch.setattr("app.routers.identify.identify", lambda jpeg: vase)

    urls = [link["url"] for link in post(client, country="SG").json()["search_links"]]

    assert "https://shopee.sg/search?keyword=Ceramic%20Vase" in urls
    assert not any("handles" in url for url in urls)


def test_identify_rejects_unknown_country(client):
    assert post(client, country="US").status_code == 422


def test_identify_rejects_non_image(client):
    response = post(client, data=b"not an image")

    assert response.status_code == 422
    assert "readable image" in response.json()["detail"]


def test_identify_passes_on_rate_limit(client, monkeypatch):
    def limited(jpeg):
        raise RateLimited(20)

    monkeypatch.setattr("app.routers.identify.identify", limited)

    response = post(client)

    assert response.status_code == 429
    assert response.headers["retry-after"] == "20"


def test_identify_model_failure_is_502(client, monkeypatch):
    def broken(jpeg):
        raise VisionError("nope")

    monkeypatch.setattr("app.routers.identify.identify", broken)

    assert post(client).status_code == 502


def test_search_links_per_country():
    my = {link["shop"]: link["url"] for link in build_search_links("oak table", Country.MY)}

    assert my == {
        "Shopee": "https://shopee.com.my/search?keyword=oak%20table",
        "Lazada": "https://www.lazada.com.my/catalog/?q=oak%20table",
        "IKEA": "https://www.ikea.com/my/en/search/?q=oak%20table",
    }
