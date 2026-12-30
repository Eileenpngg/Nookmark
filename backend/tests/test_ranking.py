"""The top-3 test tool, with a stand-in search, photos and image model. No real calls."""

import io

import numpy as np
import pytest
from PIL import Image

from accuracy.ranking import mark, query_for, run, summarise
from accuracy.run import run as accuracy_run
from accuracy.score import load_cases
from app import matching
from app.images import open_jpeg
from app.shopping import Product
from tests.test_accuracy import answer, write_cases

COLOURS = {"red": (200, 0, 0), "green": (0, 200, 0), "blue": (0, 0, 200)}


def photo(colour: str) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), COLOURS[colour]).save(buf, "JPEG")
    return buf.getvalue()


class ColourModel:
    """Photos are alike if their colours are; a description names a colour."""

    def embed(self, jpegs):
        return matching._unit([np.array(open_jpeg(j).resize((1, 1)).getpixel((0, 0))) + 1.0 for j in jpegs])

    def embed_text(self, text):
        return matching._unit([np.array(next((v for k, v in COLOURS.items() if k in text), (1, 1, 1))) + 1.0])[0]


def result(n: int, title: str, colour: str) -> dict:
    return {"product_id": str(n), "title": title, "source": "Shop", "extracted_price": 10,
            "thumbnail": f"https://encrypted-tbn0.gstatic.com/{n}-{colour}", "immersive_product_page_token": "t"}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """One case: a red basket. Google lists three wrong things first, then the right one."""
    monkeypatch.setattr(matching, "embedder", ColourModel())
    monkeypatch.setattr(matching, "vectors", matching.VectorCache())
    (tmp_path / "a.jpg").write_bytes(photo("red"))
    cases, _ = load_cases(write_cases(tmp_path, "a.jpg,SG,storage,basket; seagrass,none,,\n"))
    accuracy_run(cases, tmp_path, tmp_path / "cache", lambda jpeg: answer(colour="red"))  # saves the answer
    searches = []

    def search(params):
        searches.append(params)
        return {"shopping_results": [
            result(1, "Blue vase", "blue"), result(2, "Green basket", "green"), result(3, "Blue lamp", "blue"),
            result(4, "Seagrass basket", "red")]}

    downloads = []

    def download(url):
        downloads.append(url)
        return photo(url.rsplit("-", 1)[1])

    return cases, tmp_path, search, download, searches, downloads


def test_the_ranking_is_compared_with_googles_order(setup):
    cases, folder, search, download, searches, _ = setup
    rows = run(cases, folder, folder / "cache", search, download)
    summary = summarise(rows)
    assert summary["google"]["any_right_in_top_3"] == 0  # the right one is 4th
    assert summary["nookmark"]["any_right_in_top_3"] == summary["nookmark"]["first_right"] == 1
    assert summary["nookmark_vs_google"] == {"better": 1, "same": 0, "worse": 0}
    assert summary["possible"] == 1
    # The same search the app makes, with the detailed phrase.
    assert searches[0]["q"] == "woven seagrass storage baskets with handles" and searches[0]["gl"] == "sg"


@pytest.mark.parametrize("changes, query", [
    ({"brand": "CASABREWS", "colour": "cream", "item_name": "espresso machine"}, "CASABREWS cream espresso machine"),
    ({"brand": "Smeg", "colour": "cream", "item_name": "Cream smeg kettle"}, "Smeg cream kettle"),  # each word once
    ({"brand": None}, "woven seagrass storage baskets with handles"),  # the model's best phrase
    ({"brand": " "}, "woven seagrass storage baskets with handles"),
])
def test_a_brand_makes_the_search_brand_colour_and_name(changes, query):
    assert query_for(answer(**changes)) == query


def test_a_product_listed_twice_takes_one_slot_in_our_order_only(setup):
    cases, folder, _, download, _, _ = setup

    def search(params):
        twice = [result(1, "Red basket", "red"), result(1, "Red basket", "red")]
        return {"shopping_results": [*twice, result(2, "Seagrass basket", "green"), result(3, "Lamp", "blue")]}

    [row] = run(cases, folder, folder / "cache", search, download)
    assert row["google"]["repeats"] and not row["nookmark"]["repeats"]
    assert sorted(row["nookmark"]["titles"]) == ["Lamp", "Red basket", "Seagrass basket"]


def test_a_second_run_searches_and_downloads_nothing(setup, monkeypatch):
    cases, folder, search, download, searches, downloads = setup
    first = run(cases, folder, folder / "cache", search, download)
    counts = len(searches), len(downloads)
    monkeypatch.setattr(matching, "vectors", matching.VectorCache())  # as in a new process
    assert run(cases, folder, folder / "cache", search, download) == first
    assert (len(searches), len(downloads)) == counts == (1, 4)


def test_a_screenshot_with_no_saved_answer_costs_no_search(setup):
    cases, folder, search, download, searches, _ = setup
    [row] = run(cases, folder, folder / "empty-cache", search, download)
    assert "run accuracy.run first" in row["error"] and searches == []
    assert summarise([row])["errors"] == 1


def test_mark_needs_every_word_for_right_and_the_noun_for_kind(setup):
    products = [Product(product_id="1", title=t, source="s", token="t",
                        image="https://encrypted-tbn0.gstatic.com/x")
                for t in ("Plastic basket", "Seagrass baskets", "Vase", "Seagrass basket")]
    marks = mark(setup[0][0], products)
    assert (marks["first_right"], marks["any_right"], marks["right"], marks["kind"]) == (False, True, 1, 2)
    assert marks["shown"] == 3
    assert mark(setup[0][0], [])["any_right"] is False
