"""The accuracy tools: label loading, scoring, caching and rate-limit waits. No real API calls."""

import csv
import io

import httpx2
import pytest
from PIL import Image

from accuracy.collect import collect
from accuracy.prompts import CURRENT, PROMPTS
from accuracy.run import run, settings_hash
from accuracy.score import BadLabel, brand_result, load_cases, parse_must_words, phrase_matches, score
from app import vision
from app.vision import Identification, RateLimited

HEADER = "image,country,true_type,must_words,true_brand,exact_url,notes\n"


def answer(**changes) -> Identification:
    return Identification(**{
        "found": True, "item_name": "Seagrass Basket", "product_type": "storage",
        "colour": "natural", "material": "seagrass", "style": "boho", "brand": None,
        "search_phrases": ["woven seagrass storage baskets with handles", "seagrass basket"],
        **changes,
    })


def write_cases(tmp_path, rows: str):
    path = tmp_path / "cases.csv"
    path.write_text(HEADER + rows, encoding="utf-8")
    return path


def jpeg_file(path):
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), "tan").save(buf, "JPEG")
    path.write_bytes(buf.getvalue())


@pytest.mark.parametrize("phrase, spec, expected", [
    ("woven seagrass storage baskets", "basket; seagrass|rattan", True),   # plural accepted
    ("rattan basket", "basket; seagrass|rattan", True),                    # an alternative
    ("seagrass bag", "basket; seagrass|rattan", False),                    # required word missing
    ("basketball hoop", "basket", False),                                  # whole words only
    ("Floor Lamp, arc", "floor lamp|standing lamp", True),                 # multi-word, any case
])
def test_phrase_matches(phrase, spec, expected):
    assert phrase_matches(phrase, parse_must_words(spec)) is expected


@pytest.mark.parametrize("true_brand, predicted, expected", [
    ("", "IKEA", None),           # brand not scored for this row
    ("none", None, "correct"),    # no brand visible, model said null
    ("none", "IKEA", "invented"), # no brand visible, model named one anyway
    ("IKEA", "ikea", "correct"),
    ("De'Longhi", "DeLonghi", "correct"),  # punctuation and spaces don't count
    ("Panasonic", "nanocare", "wrong"),     # a product line isn't the brand
    ("IKEA", None, "missed"),
    ("IKEA", "HAY", "wrong"),
])
def test_brand_result(true_brand, predicted, expected):
    assert brand_result(true_brand, predicted) == expected


def test_load_cases_skips_unlabelled_rows(tmp_path):
    path = write_cases(tmp_path, "a.jpg,SG,storage,basket,,,\nb.jpg,SG,,,,,\n")

    cases, skipped = load_cases(path)

    assert [c.image for c in cases] == ["a.jpg"] and skipped == 1


@pytest.mark.parametrize("row, message", [
    ("a.jpg,SG,spaceship,basket,,,\n", "unknown true_type"),
    ("a.jpg,UK,storage,basket,,,\n", "country"),
    ("a.jpg,SG,storage,,,,\n", "must_words"),
])
def test_load_cases_rejects_bad_labels(tmp_path, row, message):
    with pytest.raises(BadLabel, match=message):
        load_cases(write_cases(tmp_path, row))


def test_run_scores_and_caches(tmp_path):
    jpeg_file(tmp_path / "a.jpg")
    cases, _ = load_cases(write_cases(
        tmp_path, "a.jpg,SG,storage,basket; seagrass,none,,\nnope.jpg,SG,storage,basket,,,\n"))
    calls = []

    def fake_identify(jpeg):
        calls.append(jpeg)
        return answer(brand="IKEA")

    rows, summary = run(cases, tmp_path, tmp_path / "cache", fake_identify, sleep=lambda s: None)

    assert summary["answered"] == 1 and summary["errors"] == 1  # nope.jpg doesn't exist
    assert summary["type_accuracy_pct"] == 100.0 and summary["phrase1_hit_pct"] == 100.0
    assert summary["brand_invented"] == 1
    assert rows[0]["phrase1"] == "woven seagrass storage baskets with handles"

    run(cases, tmp_path, tmp_path / "cache", fake_identify, sleep=lambda s: None)
    assert len(calls) == 1  # second run used the cache


@pytest.mark.parametrize(("name", "ok"), [
    ("seagrass basket", True), ("Woven Baskets", True),  # the noun, any case, plural
    ("Seagrass Storage", False),  # doesn't say what it is: the first group is "basket"
])
def test_name_must_say_what_the_product_is(tmp_path, name, ok):
    case = load_cases(write_cases(tmp_path, "a.jpg,SG,storage,basket; seagrass,,,\n"))[0][0]
    assert score(case, answer(item_name=name))["name_ok"] is ok


def test_name_length_is_reported_not_judged(tmp_path):
    jpeg_file(tmp_path / "a.jpg")
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), "navy").save(buf, "JPEG")  # a different image: not answered from the cache
    (tmp_path / "b.jpg").write_bytes(buf.getvalue())
    cases, _ = load_cases(write_cases(tmp_path, "a.jpg,SG,storage,basket,,,\nb.jpg,SG,storage,basket,,,\n"))
    names = iter(["basket", "IKEA Branäs Rattan Storage Basket With Lid"])
    rows, summary = run(cases, tmp_path, tmp_path / "cache", lambda jpeg: answer(item_name=next(names)),
                        sleep=lambda s: None)
    assert summary["name_hit_pct"] == 100.0 and summary["name_words_avg"] == 4.0  # (1 + 7) / 2
    assert [r["name_words"] for r in rows] == [1, 7]


# The fingerprint each version's real run recorded (accuracy/runs/*.json). If these match,
# the prompts in accuracy/prompts.py are exactly the ones that were run.
@pytest.mark.parametrize(("version", "recorded"), [
    ("v1", "8458157f5b4e"),  # 2026-12-16-baseline-strict
    ("v2", "7c91d25bae4a"),  # 2026-12-22-plain-names
    ("v3", "6b54d896c2b9"),  # 2026-12-24-plain-names-detailed-phrases
    ("v4", "198c67e08b2a"),  # 2026-12-28-v4-brand-on-product
    ("v5", "1e24143e0a46"),  # 2026-12-30-v5-end-with-product
])
def test_prompt_versions_are_the_ones_that_were_run(version, recorded, monkeypatch):
    monkeypatch.setattr(vision.settings, "groq_model", "qwen/qwen3.8-27b")
    monkeypatch.setattr(vision, "SYSTEM_PROMPT", PROMPTS[version])
    assert settings_hash() == recorded


def test_the_app_uses_the_current_prompt():
    assert PROMPTS[CURRENT] == vision.SYSTEM_PROMPT


def test_cache_is_ignored_when_the_prompt_changes(tmp_path, monkeypatch):
    before = settings_hash()
    monkeypatch.setattr("app.vision.SYSTEM_PROMPT", "a different prompt")
    assert settings_hash() != before


def test_run_waits_when_rate_limited(tmp_path):
    jpeg_file(tmp_path / "a.jpg")
    cases, _ = load_cases(write_cases(tmp_path, "a.jpg,MY,storage,basket,,,\n"))
    replies = [RateLimited(20), answer()]
    waits = []

    def fake_identify(jpeg):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    _, summary = run(cases, tmp_path, tmp_path / "cache", fake_identify, sleep=waits.append)

    assert waits == [21] and summary["answered"] == 1


def test_collect_copies_screenshots_without_copying_model_answers(tmp_path):
    items = [
        {"id": 1, "has_image": True, "country": "SG", "shop_url": "https://www.ikea.com/sg/x",
         "product_type": "storage", "item_name": "Seagrass Basket"},
        {"id": 2, "has_image": False, "country": None, "shop_url": None,
         "product_type": None, "item_name": None},  # saved from a reel link: no screenshot
    ]

    def handler(request):
        if request.url.path == "/items":
            return httpx2.Response(200, json=items)
        return httpx2.Response(200, content=b"jpeg-bytes")

    client = httpx2.Client(transport=httpx2.MockTransport(handler))
    cases = tmp_path / "cases.csv"

    assert collect("http://api", tmp_path / "images", cases, client) == 1
    assert collect("http://api", tmp_path / "images", cases, client) == 0  # already there

    rows = list(csv.DictReader(cases.open()))
    assert rows == [{"image": "item-1.jpg", "country": "SG", "true_type": "", "must_words": "",
                     "true_brand": "", "exact_url": "https://www.ikea.com/sg/x", "notes": ""}]
    assert (tmp_path / "images" / "item-1.jpg").read_bytes() == b"jpeg-bytes"
