"""The consistency tool: comparing several runs of the accuracy test. No real API calls."""

from pathlib import Path

from accuracy.consistency import cache_for, compare
from accuracy.run import run
from accuracy.score import load_cases
from app.vision import VisionError
from tests.test_accuracy import answer, jpeg_file, write_cases


def row(image="a.jpg", **changes) -> dict:
    return {"image": image, "type": "seating", "brand": "", "item_name": "sofa", "phrase1": "cream sofa",
            "type_ok": True, "name_ok": True, "phrase1_ok": True, "any_phrase_ok": True,
            "brand_result": "correct", "error": "", **changes}


def test_same_answers_every_time():
    rows, summary = compare([[row()], [row(item_name="Sofa")], [row()]])  # capitals don't count
    assert summary["same_every_time"] == {"type": 1, "brand": 1, "item_name": 1, "phrase1": 1}
    assert summary["right"]["phrase1"] == {"always": 1, "sometimes": 0, "never": 0}
    assert rows[0]["brand"] == "none | none | none"


def test_a_changed_answer_can_still_be_right_every_time():
    _, summary = compare([[row()], [row(phrase1="cream fabric sofa")]])
    assert summary["same_every_time"]["phrase1"] == 0
    assert summary["right"]["phrase1"]["always"] == 1


def test_always_sometimes_never_right():
    def one_run(b_ok):
        return [row("a.jpg"), row("b.jpg", phrase1_ok=b_ok), row("c.jpg", phrase1_ok=False)]
    _, summary = compare([one_run(True), one_run(False), one_run(True)])
    assert summary["right"]["phrase1"] == {"always": 1, "sometimes": 1, "never": 1}


def test_an_invented_brand_in_one_run_is_counted():
    _, summary = compare([[row()], [row(brand="IKEA", brand_result="invented")]])
    assert summary["same_every_time"]["brand"] == 0
    assert summary["right"]["brand"] == {"always": 0, "sometimes": 1, "never": 0}


def test_a_screenshot_with_a_missing_answer_is_left_out():
    failed = {"image": "a.jpg", "error": "still rate limited"}
    rows, summary = compare([[row(), row("b.jpg")], [failed, row("b.jpg")]])
    assert [r["image"] for r in rows] == ["b.jpg"]
    assert (summary["screenshots"], summary["incomplete"]) == (1, 1)


def test_every_run_asks_the_model_again_but_only_once(tmp_path: Path):
    jpeg_file(tmp_path / "a.jpg")
    cases, _ = load_cases(write_cases(tmp_path, "a.jpg,MY,storage,basket,none,,\n"))
    names = ["one", "two", "three"]

    def model(jpeg):
        if not names:
            raise VisionError("asked again")
        return answer(item_name=names.pop(0))

    def all_runs():
        return [run(cases, tmp_path, cache_for(n, tmp_path / "cache"), model)[0] for n in (1, 2, 3)]

    rows, _ = compare(all_runs())
    assert rows[0]["item_name"] == "one | two | three"
    assert compare(all_runs())[0] == rows  # second time: all from the caches
