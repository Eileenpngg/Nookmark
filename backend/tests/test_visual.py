import io
from datetime import timedelta

import httpx2
import pytest
from PIL import Image
from sqlalchemy import update

from app import matching, shopping, visual
from app.db import SessionLocal
from app.enums import Country
from app.models import ShoppingCache
from app.shopping import _serpapi_upload as real_upload
from tests.conftest import signed_in
from tests.test_matches import TAN, jpeg

GOOGLE = "https://encrypted-tbn0.gstatic.com/images?q=tbn:"


def lens(n, link=None, price=None, **extra):
    """One Google Lens visual match, shaped like SerpApi's (Dec 2026)."""
    found = {"position": n, "title": f"Mushroom lamp {n}", "link": link or f"https://shop{n}.example/lamp",
             "source": f"Shop {n}", "source_icon": "https://encrypted-tbn1.gstatic.com/favicon",
             "thumbnail": f"{GOOGLE}{n}", "thumbnail_width": 200, "thumbnail_height": 200,
             "image": f"https://shop{n}.example/lamp.jpg"}
    if price:
        found["price"] = price
    return {**found, **extra}


RESULTS = [lens(1, "https://shopee.sg/Mushroom-Lamp-i.1.2"),
           lens(2, "https://www.instagram.com/reel/abc/"),
           lens(3, price={"value": "SGD 98", "extracted_value": 98.0, "currency": "SGD"}),
           lens(4, price={"value": "$34*", "extracted_value": 34.0, "currency": "$"}),
           lens(5)]


class FakeSerpApi:
    def __init__(self, results=RESULTS):
        self.uploads, self.searches = [], []
        self.results, self.error, self.upload_body = results, None, {"image_id": "img-123"}

    def upload(self, jpeg_bytes, client=None):
        self.uploads.append(jpeg_bytes)
        if self.error:
            raise shopping.ShoppingError(self.error)
        return self.upload_body

    def search(self, params, client=None):
        self.searches.append(params)
        return {"visual_matches": self.results}


@pytest.fixture
def lens_api(monkeypatch):
    monkeypatch.setattr(matching, "limit", matching.PerUserLimit(100, 60))
    fake = FakeSerpApi()
    monkeypatch.setattr(shopping, "_serpapi_upload", fake.upload)
    monkeypatch.setattr(shopping, "_serpapi", fake.search)
    return fake


def look(client, country="SG", image=None):
    return client.post("/shopping/visual", files={"image": ("s.jpg", image or jpeg(TAN), "image/jpeg")},
                       data={"country": country})


# --- Searching -------------------------------------------------------------------------------

def test_returns_the_top_shops_in_lens_order(client, lens_api):
    response = look(client)
    assert response.status_code == 200
    body = response.json()
    assert [m["title"] for m in body["matches"]] == ["Mushroom lamp 1", "Mushroom lamp 3", "Mushroom lamp 4"]
    assert [m["rank"] for m in body["matches"]] == [1, 2, 3]
    assert body["found"] == 4 and body["left_out"] == 1  # the Instagram reel
    first = body["matches"][0]
    assert first["link"] == "https://shopee.sg/Mushroom-Lamp-i.1.2" and first["source"] == "Shop 1"
    assert first["image"] == GOOGLE + "1"


def test_searches_lens_with_the_uploaded_image_in_the_users_country(client, lens_api):
    look(client, country="MY")
    assert len(lens_api.uploads) == 1
    assert lens_api.searches == [{"engine": "google_lens", "image_id": "img-123", "type": "visual_matches",
                                  "country": "my", "hl": "en"}]


def test_uploads_the_cleaned_screenshot_not_the_original_file(client, lens_api):
    picture = Image.new("RGB", (50, 50), TAN)
    out = io.BytesIO()
    picture.save(out, format="PNG", exif=Image.Exif())
    look(client, image=out.getvalue())
    assert lens_api.uploads[0][:2] == b"\xff\xd8"  # re-encoded as JPEG by app.images


# --- Prices are never guessed ------------------------------------------------------------------

def test_a_price_is_kept_only_in_the_countrys_currency(client, lens_api):
    matches = look(client).json()["matches"]
    assert matches[0]["price"] is None  # Lens gave none
    assert matches[1]["price"] == "98.00" and matches[1]["currency"] == "SGD"
    assert matches[2]["price"] is None  # "$34": which dollar isn't known


def test_a_singapore_price_isnt_shown_as_ringgit(client, lens_api):
    matches = look(client, country="MY").json()["matches"]
    assert all(m["price"] is None for m in matches) and matches[0]["currency"] == "MYR"


# --- Results are checked -----------------------------------------------------------------------

@pytest.mark.parametrize("link", [
    "https://www.instagram.com/p/abc/", "https://instagram.com/reel/x", "https://m.youtube.com/watch?v=1",
    "https://youtu.be/abc", "https://www.tiktok.com/@a/video/1", "https://www.pinterest.com/pin/1/",
    "https://sg.pinterest.com/pin/1/", "https://www.pinterest.co.uk/pin/1/", "https://www.facebook.com/x",
    "https://old.reddit.com/r/x", "https://x.com/a/status/1", "https://www.xiaohongshu.com/explore/1",
])
def test_social_and_video_sites_are_left_out(link):
    matches, left_out = visual.parse_matches({"visual_matches": [lens(1, link), lens(2)]}, Country.SG)
    assert [m.title for m in matches] == ["Mushroom lamp 2"] and left_out == 1


@pytest.mark.parametrize("link", ["https://www.lazada.sg/products/x.html", "https://shopee.sg/x",
                                  "https://www.ikea.com/sg/en/p/x", "https://notinstagram.com/x",
                                  "https://youtube.com.shop.example/x"])
def test_shops_are_kept(link):
    matches, _ = visual.parse_matches({"visual_matches": [lens(1, link)]}, Country.SG)
    assert len(matches) == 1


@pytest.mark.parametrize("bad", [
    {"link": "http://shop.example/lamp"},  # not https
    {"link": "javascript:alert(1)"},
    {"link": "https://user:pass@shop.example/"},
    {"link": "https://shop.example/" + "x" * 3000},
    {"thumbnail": "https://evil.example/photo.jpg"},  # photo not on Google's image servers
    {"thumbnail": "https://www.gstatic.com/x"},
    {"title": ""},
    {"title": "x" * 301},
    {"source": None},
    {"price": {"extracted_value": -5, "currency": "SGD"}},
    {"price": {"extracted_value": "lots", "currency": "SGD"}},
])
def test_results_that_fail_a_check_are_left_out(bad):
    matches, left_out = visual.parse_matches({"visual_matches": [lens(1, **bad), lens(2), "junk"]}, Country.SG)
    assert [m.title for m in matches] == ["Mushroom lamp 2"] and left_out == 2


def test_no_results_is_not_an_error(client, lens_api):
    lens_api.results = []
    body = look(client).json()
    assert body == {"matches": [], "found": 0, "left_out": 0}


def test_a_failed_upload_says_so(client, lens_api):
    lens_api.error = "Shopping search failed. Use the shop links."
    response = look(client)
    assert response.status_code == 502 and response.json()["detail"] == lens_api.error
    assert lens_api.searches == []


def test_an_upload_without_an_image_id_fails_cleanly(client, lens_api):
    lens_api.upload_body = {"message": "ok"}
    assert look(client).status_code == 502
    assert lens_api.searches == []


# --- Cost: once per screenshot, and limits -------------------------------------------------------

def test_the_same_screenshot_again_is_free(client, lens_api):
    look(client)
    look(client)
    look(signed_in("bob"))
    assert len(lens_api.uploads) == 1 and len(lens_api.searches) == 1


def test_another_screenshot_or_country_is_another_search(client, lens_api):
    look(client)
    look(client, image=jpeg((30, 40, 220)))
    look(client, country="MY")
    assert len(lens_api.searches) == 3


def test_an_old_cached_search_is_done_again(client, lens_api):
    look(client)
    with SessionLocal() as db:
        db.execute(update(ShoppingCache).values(created_at=shopping.now() - timedelta(hours=25)))
        db.commit()
    look(client)
    assert len(lens_api.searches) == 2


def test_daily_visual_limit_per_user(client, lens_api, monkeypatch):
    monkeypatch.setattr(visual.settings, "visual_per_day", 1)
    assert look(client).status_code == 200
    response = look(client, image=jpeg((30, 40, 220)))
    assert response.status_code == 429 and "1 visual searches" in response.json()["detail"]
    assert int(response.headers["Retry-After"]) > 0
    assert look(client).status_code == 200  # cached: still fine
    assert look(signed_in("bob"), image=jpeg((30, 40, 220))).status_code == 200


def test_daily_visual_limit_for_everyone(client, lens_api, monkeypatch):
    monkeypatch.setattr(visual.settings, "visual_all_users_per_day", 1)
    assert look(client).status_code == 200
    assert look(signed_in("bob"), image=jpeg((30, 40, 220))).status_code == 429


def test_visual_searches_count_towards_the_shopping_limit(client, lens_api, monkeypatch):
    monkeypatch.setattr(shopping.settings, "shopping_per_day", 1)
    assert look(client).status_code == 200
    response = look(client, image=jpeg((30, 40, 220)))
    assert response.status_code == 429 and "shopping searches" in response.json()["detail"]
    # The refused one didn't use up a visual search either.
    monkeypatch.setattr(shopping.settings, "shopping_per_day", 10)
    monkeypatch.setattr(visual.settings, "visual_per_day", 2)
    assert look(client, image=jpeg((30, 40, 220))).status_code == 200


def test_a_failed_search_doesnt_count(client, lens_api, monkeypatch):
    monkeypatch.setattr(visual.settings, "visual_per_day", 1)
    monkeypatch.setattr(shopping.settings, "shopping_per_day", 1)
    lens_api.error = "Shopping search didn't answer. Try again."
    assert look(client).status_code == 502
    lens_api.error = None
    assert look(client).status_code == 200


# --- The upload ------------------------------------------------------------------------------------

def test_a_large_screenshot_is_shrunk_under_serpapis_limit():
    noisy = Image.effect_noise((1280, 1280), 100).convert("RGB")
    out = io.BytesIO()
    noisy.save(out, format="JPEG", quality=95)
    assert out.tell() > visual.MAX_UPLOAD
    small = visual.small_jpeg(out.getvalue())
    assert len(small) <= visual.MAX_UPLOAD and small[:2] == b"\xff\xd8"


def test_a_small_screenshot_is_sent_as_it_is():
    picture = jpeg(TAN)
    assert visual.small_jpeg(picture) is picture


def test_the_upload_goes_to_serpapi_with_the_key_in_the_body_not_the_url(monkeypatch):
    monkeypatch.setattr(shopping.settings, "serpapi_key", shopping.settings.serpapi_key.__class__("sk-test"))
    seen = []
    client = httpx2.Client(transport=httpx2.MockTransport(
        lambda r: seen.append(r) or httpx2.Response(200, json={"image_id": "img-1"})))
    assert real_upload(b"\xff\xd8jpeg", client) == {"image_id": "img-1"}
    request = seen[0]
    assert request.method == "POST" and request.url.host == "serpapi.com" and request.url.path == "/image"
    assert "sk-test" not in str(request.url)
    body = request.read()
    assert b'name="api_key"' in body and b"sk-test" in body and b'name="image"' in body


def test_upload_network_errors_never_show_the_key(monkeypatch):
    monkeypatch.setattr(shopping.settings, "serpapi_key", shopping.settings.serpapi_key.__class__("sk-secret-123"))

    def fail(request):
        raise httpx2.ConnectError(f"couldn't connect to {request.url}", request=request)

    with pytest.raises(shopping.ShoppingError) as caught:
        real_upload(b"x", httpx2.Client(transport=httpx2.MockTransport(fail)))
    assert "sk-secret-123" not in str(caught.value) and caught.value.__cause__ is None


def test_without_a_key_nothing_is_uploaded(monkeypatch):
    monkeypatch.setattr(shopping.settings, "serpapi_key", shopping.settings.serpapi_key.__class__(""))
    sent = []
    client = httpx2.Client(transport=httpx2.MockTransport(lambda r: sent.append(r) or httpx2.Response(200, json={})))
    with pytest.raises(shopping.ShoppingError, match="isn't set up"):
        real_upload(b"x", client)
    assert sent == []
