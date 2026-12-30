import io
import json
import os
import threading

import numpy as np
import pytest
from PIL import Image

from app import matching
from app.images import open_jpeg
from app.safe_fetch import PhotoRefused
from tests.conftest import signed_in
from tests.test_save_screenshot import IDENTIFIED, png

TAN = (210, 180, 140)  # the screenshot's colour


def jpeg(colour) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (200, 200), colour).save(buf, format="JPEG", quality=95)
    return buf.getvalue()


class ColourEmbedder:
    """Stands in for the models: an image's 'embedding' is its average colour, and a text's
    is the colour it names."""

    def __init__(self):
        self.calls = 0
        self.texts = []

    def embed(self, jpegs):
        self.calls += 1
        rows = np.array([np.asarray(open_jpeg(j), dtype=np.float32).mean(axis=(0, 1)) for j in jpegs])
        return rows / np.linalg.norm(rows, axis=1, keepdims=True)

    def embed_text(self, text):
        self.texts.append(text)
        colour = next(c for name, c in COLOUR_WORDS.items() if name in text.split())
        vector = np.array(colour, dtype=np.float32)
        return vector / np.linalg.norm(vector)


COLOUR_WORDS = {"red": (220, 30, 30), "blue": (30, 40, 220), "green": (30, 200, 40), "tan": (210, 180, 140)}


# The shop's photos: photo link → colour.
PHOTOS = {
    "https://down-sg.img.susercontent.com/red": (220, 30, 30),
    "https://down-sg.img.susercontent.com/near-tan": (205, 172, 150),
    "https://down-sg.img.susercontent.com/blue": (30, 40, 220),
    "https://down-sg.img.susercontent.com/tan": TAN,
    "https://down-sg.img.susercontent.com/green": (30, 200, 40),
}


@pytest.fixture
def shop(monkeypatch):
    """Fresh model, cache and limit for each test, and a fake image server."""
    downloads = []

    def download(url):
        downloads.append(url)
        if url not in PHOTOS:
            raise PhotoRefused("The shop didn't send the photo")
        return jpeg(PHOTOS[url])

    embedder = ColourEmbedder()
    monkeypatch.setattr(matching, "embedder", embedder)
    monkeypatch.setattr(matching, "vectors", matching.VectorCache())
    monkeypatch.setattr(matching, "limit", matching.PerUserLimit(10, 60))
    monkeypatch.setattr(matching, "fetch_photo", download)
    return downloads, embedder


def result(name, image=None, **extra):
    return {"title": f"{name} basket", "url": f"https://shopee.sg/{name}-basket-i.1.{len(name)}",
            "image": image or f"https://down-sg.img.susercontent.com/{name}", **extra}


def rank(client, candidates, screenshot=None, description=None):
    data = {"candidates": json.dumps(candidates)}
    if description is not None:
        data["description"] = description
    return client.post("/matches", files={"image": ("s.jpg", screenshot or jpeg(TAN), "image/jpeg")},
                       data=data)


def test_ranks_results_by_photo_likeness(client, shop):
    response = rank(client, [result(n) for n in ("red", "near-tan", "blue", "tan", "green")])
    assert response.status_code == 200
    body = response.json()
    assert [m["title"] for m in body["matches"]] == ["tan basket", "near-tan basket", "red basket"]
    assert [m["rank"] for m in body["matches"]] == [1, 2, 3]
    scores = [m["score"] for m in body["matches"]]
    assert scores == sorted(scores, reverse=True) and scores[0] > 0.99
    assert body["compared"] == 5 and body["skipped"] == 0


def test_without_a_description_only_the_photo_counts(client, shop):
    _, embedder = shop
    match = rank(client, [result("red")]).json()["matches"][0]
    assert match["text_score"] is None and match["score"] == match["photo_score"]
    assert embedder.texts == []


PAGE = ["red", "near-tan", "blue", "tan", "green"]


def test_the_description_moves_the_described_item_up(client, shop, monkeypatch):
    # The screenshot is tan (the box also caught other things); the item is described as blue.
    monkeypatch.setattr(matching.settings, "match_text_weight", 2.0)
    body = rank(client, [result(n) for n in PAGE], description="blue basket").json()
    assert [m["title"] for m in body["matches"]][0] == "blue basket"
    for m in body["matches"]:
        assert m["score"] == pytest.approx(m["photo_score"] + 2 * m["text_score"], abs=1e-3)


def test_the_photo_still_counts_next_to_the_description(client, shop, monkeypatch):
    # A small text weight only breaks near-ties (tan vs near-tan, the bluer one); it doesn't
    # lift the blue photo, which looks nothing like the screenshot.
    monkeypatch.setattr(matching.settings, "match_text_weight", 0.05)
    titles = [m["title"] for m in rank(client, [result(n) for n in PAGE], description="blue basket").json()["matches"]]
    assert set(titles[:2]) == {"tan basket", "near-tan basket"} and "blue basket" not in titles


def test_text_weight_zero_ignores_the_description(client, shop, monkeypatch):
    _, embedder = shop
    monkeypatch.setattr(matching.settings, "match_text_weight", 0.0)
    body = rank(client, [result(n) for n in PAGE], description="blue basket").json()
    assert body["matches"][0]["title"] == "tan basket" and body["matches"][0]["text_score"] is None
    assert embedder.texts == []


def test_a_model_without_a_text_pair_ranks_by_photo(client, shop, monkeypatch):
    _, embedder = shop
    monkeypatch.setattr(embedder, "embed_text", lambda text: None)
    body = rank(client, [result(n) for n in PAGE], description="blue basket").json()
    assert body["matches"][0]["title"] == "tan basket" and body["matches"][0]["text_score"] is None


def test_the_description_is_sent_to_the_model_as_a_prompt_and_cached(client, shop):
    _, embedder = shop
    page = [result(n) for n in PAGE]
    rank(client, page, description="  blue Blue basket ")
    rank(client, page, description="blue basket")
    assert embedder.texts == ["a photo of a blue basket"]


@pytest.mark.parametrize("description", ["", "   "])
def test_a_blank_description_counts_as_none(client, shop, description):
    match = rank(client, [result("red")], description=description).json()["matches"][0]
    assert match["text_score"] is None


def test_a_too_long_description_is_refused(client, shop):
    response = rank(client, [result("red")], description="blue " * 50)
    assert response.status_code == 422


def test_clip_prompt_drops_repeated_words():
    assert matching.clip_prompt("cream ceramic Ceramic Vase") == "a photo of a cream ceramic Vase"


def test_shop_details_come_back_exactly_as_sent(client, shop):
    sent = result("tan", price="12.90", currency="SGD")
    match = rank(client, [sent]).json()["matches"][0]
    assert {k: match[k] for k in sent} == sent


def test_results_without_a_downloadable_photo_are_skipped(client, shop):
    body = rank(client, [result("tan"), result("gone"), result("red")]).json()
    assert [m["title"] for m in body["matches"]] == ["tan basket", "red basket"]
    assert body["compared"] == 2 and body["skipped"] == 1


def test_no_photo_downloads_at_all_gives_no_matches(client, shop):
    body = rank(client, [result("gone"), result("missing")]).json()
    assert body == {"matches": [], "compared": 0, "skipped": 2}


def test_ties_keep_the_shops_order(client, shop):
    same = "https://down-sg.img.susercontent.com/tan"
    body = rank(client, [result("b", image=same), result("a", image=same), result("c", image=same)]).json()
    assert [m["title"] for m in body["matches"]] == ["b basket", "a basket", "c basket"]


def test_a_photo_link_used_twice_is_downloaded_once(client, shop):
    downloads, _ = shop
    same = "https://down-sg.img.susercontent.com/tan"
    rank(client, [result("one", image=same), result("two", image=same)])
    assert downloads == [same]


def test_ranking_the_same_page_again_downloads_nothing(client, shop):
    downloads, embedder = shop
    page = [result(n) for n in ("red", "tan", "blue")]
    first = rank(client, page).json()
    count, calls = len(downloads), embedder.calls
    assert rank(client, page).json() == first
    assert len(downloads) == count and embedder.calls == calls


def test_a_slow_image_server_cant_hold_up_the_answer(client, shop, monkeypatch):
    release = threading.Event()

    def download(url):
        if url.endswith("/slow"):
            release.wait(5)  # much longer than the deadline below
        return jpeg(TAN)

    monkeypatch.setattr(matching, "fetch_photo", download)
    monkeypatch.setattr(matching, "DOWNLOAD_SECONDS", 0.3)
    try:
        body = rank(client, [result("slow"), result("tan")]).json()
    finally:
        release.set()
    assert [m["title"] for m in body["matches"]] == ["tan basket"]
    assert body["skipped"] == 1


@pytest.mark.parametrize("bad", [
    {"url": "https://evil.example/basket"},  # product link must be on the shop's site
    {"url": "https://shopee.sg.evil.example/x"},
    {"url": "http://shopee.sg/x"},
    {"url": "javascript:alert(1)//shopee.sg"},
    {"url": "https://user:pw@shopee.sg/x"},
    {"image": "http://down-sg.img.susercontent.com/tan"},
    {"image": "file:///etc/passwd"},
    {"title": ""},
    {"title": "x" * 301},
    {"price": "-1"},
    {"price": "1.999"},
    {"currency": "dollars"},
    {"url": "https://shopee.sg/" + "x" * 2100},
])
def test_search_results_are_checked(client, shop, bad):
    downloads, _ = shop
    response = rank(client, [{**result("tan"), **bad}])
    assert response.status_code == 422
    assert downloads == []


@pytest.mark.parametrize("candidates", ["not json", "{}", "[]", json.dumps([result("tan")] * 31)])
def test_the_list_itself_is_checked(client, shop, candidates):
    response = client.post("/matches", files={"image": ("s.jpg", jpeg(TAN), "image/jpeg")},
                           data={"candidates": candidates})
    assert response.status_code == 422


def test_screenshot_must_be_an_image(client, shop):
    response = rank(client, [result("tan")], screenshot=b"not an image")
    assert response.status_code == 422


def test_rankings_per_user_are_limited(client, shop, monkeypatch):
    monkeypatch.setattr(matching, "limit", matching.PerUserLimit(2, 60))
    assert rank(client, [result("tan")]).status_code == 200
    assert rank(client, [result("tan")]).status_code == 200
    response = rank(client, [result("tan")])
    assert response.status_code == 429
    assert 1 <= int(response.headers["Retry-After"]) <= 61
    # Someone else isn't affected.
    assert rank(signed_in("bob"), [result("tan")]).status_code == 200


def test_the_limit_frees_up_after_the_window():
    now = [1000.0]
    limit = matching.PerUserLimit(1, 60, clock=lambda: now[0])
    limit.check(1)
    with pytest.raises(matching.TooManyRequests):
        limit.check(1)
    now[0] += 60
    limit.check(1)


def test_the_cache_drops_the_oldest_first():
    cache = matching.VectorCache(size=2)
    cache.put("a", np.ones(2))
    cache.put("b", np.ones(2))
    cache.get("a")  # used recently: kept
    cache.put("c", np.ones(2))
    assert cache.get("b") is None and cache.get("a") is not None


# ---------- Saving records how the product was found ----------

def save(client, **fields):
    return client.post("/items/screenshot", files={"image": ("s.png", png(), "image/png")},
                       data={"country": "SG", "identification": json.dumps(IDENTIFIED), **fields})


def test_save_records_a_ranked_pick(client):
    item = save(client, match_step="ranked", match_rank="2").json()
    assert (item["match_step"], item["match_rank"]) == ("ranked", 2)


def test_save_records_a_pick_from_edited_search_words(client):
    item = save(client, match_step="edited", match_rank="1").json()
    assert (item["match_step"], item["match_rank"]) == ("edited", 1)


def test_save_records_a_visual_pick(client):
    item = save(client, match_step="visual", match_rank="1").json()
    assert (item["match_step"], item["match_rank"]) == ("visual", 1)


def test_save_records_a_manual_find(client):
    item = save(client, match_step="manual").json()
    assert (item["match_step"], item["match_rank"]) == ("manual", None)
    assert save(client).json()["match_step"] is None  # older extension: not recorded


@pytest.mark.parametrize("fields", [
    {"match_step": "ranked"},  # which one?
    {"match_step": "manual", "match_rank": "1"},
    {"match_rank": "1"},
    {"match_step": "ranked", "match_rank": "0"},
    {"match_step": "ranked", "match_rank": "4"},  # only the top 3 are shown
    {"match_step": "edited"},
    {"match_step": "visual"},
    {"match_step": "visual", "match_rank": "4"},
    {"match_step": "guessed"},
])
def test_match_step_is_checked(client, fields):
    assert save(client, **fields).status_code == 422


# ---------- The real model (slow: downloads ~340 MB the first time) ----------

@pytest.mark.skipif(not os.environ.get("RUN_MODEL_TESTS"), reason="set RUN_MODEL_TESTS=1 to run")
def test_real_model_puts_the_same_photo_first():
    base = Image.new("RGB", (300, 300), TAN)
    base.paste((90, 60, 30), (60, 60, 240, 240))  # a brown square on tan
    other = Image.new("RGB", (300, 300), (30, 40, 220))
    other.paste((240, 240, 240), (0, 150, 300, 300))
    photos = {}
    for name, img in {"same": base, "other": other}.items():
        buf = io.BytesIO()
        img.save(buf, format="JPEG")
        photos[f"https://down-sg.img.susercontent.com/{name}"] = buf.getvalue()

    real = matching.FastEmbedder(matching.settings.match_model, matching.settings.model_cache_dir)
    shot = io.BytesIO()
    base.crop((20, 20, 280, 280)).save(shot, format="JPEG")  # a slightly tighter box
    old = matching.embedder
    matching.embedder = real
    try:
        body = matching.rank(shot.getvalue(),
                             [matching.Candidate(**result(n)) for n in ("other", "same")],
                             download=photos.__getitem__)
    finally:
        matching.embedder = old
    assert [m.title for m in body.matches] == ["same basket", "other basket"]


@pytest.mark.skipif(not os.environ.get("RUN_MODEL_TESTS"), reason="set RUN_MODEL_TESTS=1 to run")
def test_real_text_model_lines_up_with_the_photos():
    real = matching.FastEmbedder(matching.settings.match_model, matching.settings.model_cache_dir)
    photos = real.embed([jpeg((220, 30, 30)), jpeg((30, 40, 220))])  # red, blue
    blue = real.embed_text(matching.clip_prompt("plain blue square"))
    assert blue is not None and photos[1] @ blue > photos[0] @ blue
