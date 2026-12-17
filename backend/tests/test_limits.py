import io
from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image

from app.config import settings
from app.vision import RateLimited, VisionError
from tests.conftest import signed_in
from tests.test_identify import FOUND

START = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)


def picture(n: int) -> bytes:
    """A different image for each n, so each one misses the cache. Colours far apart:
    close ones come out identical after the JPEG re-encode."""
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (n * 37 % 256, n * 91 % 256, n * 53 % 256)).save(buf, format="PNG")
    return buf.getvalue()


def post(client, n: int = 0):
    return client.post("/identify", files={"image": ("s.png", picture(n), "image/png")},
                       data={"country": "SG"})


@pytest.fixture
def clock(monkeypatch):
    """Controls the time the limits see. Move it with clock.now += timedelta(...)."""
    class Clock:
        now = START
    clock = Clock()
    monkeypatch.setattr("app.usage.now", lambda: clock.now)
    return clock


@pytest.fixture
def model(monkeypatch):
    """A fake vision model that counts how often it's really called."""
    calls = []

    def fake(jpeg):
        calls.append(jpeg)
        return FOUND
    monkeypatch.setattr("app.routers.identify.identify", fake)
    return calls


@pytest.fixture
def limits(monkeypatch):
    monkeypatch.setattr(settings, "identify_per_minute", 2)
    monkeypatch.setattr(settings, "identify_per_day", 4)
    monkeypatch.setattr(settings, "identify_all_users_per_day", 6)


# --- Cache -------------------------------------------------------------------------------

def test_same_screenshot_is_answered_from_cache_for_free(client, model, limits, clock):
    for _ in range(5):  # more than the per-minute limit
        assert post(client, 1).status_code == 200
    assert len(model) == 1


def test_cache_is_keyed_on_model_settings_too(client, model, monkeypatch):
    post(client, 1)
    monkeypatch.setattr(settings, "groq_model", "another/model")
    post(client, 1)
    assert len(model) == 2  # new model: asked again, not served the old answer


def test_failed_answers_are_not_cached(client, monkeypatch):
    def broken(jpeg):
        raise VisionError("bad output")
    monkeypatch.setattr("app.routers.identify.identify", broken)
    assert post(client, 1).status_code == 502
    monkeypatch.setattr("app.routers.identify.identify", lambda jpeg: FOUND)
    assert post(client, 1).status_code == 200


# --- Limits ------------------------------------------------------------------------------

def test_per_minute_limit(client, model, limits, clock):
    assert [post(client, n).status_code for n in range(3)] == [200, 200, 429]
    assert len(model) == 2  # the refused call never reached the model

    response = post(client, 3)
    assert response.json()["detail"] == "You can identify 2 items a minute. Wait a moment."
    assert 1 <= int(response.headers["Retry-After"]) <= 61

    clock.now += timedelta(seconds=61)
    assert post(client, 4).status_code == 200


def test_daily_limit_is_a_rolling_24_hours(client, model, limits, clock):
    for n in range(4):
        assert post(client, n).status_code == 200
        clock.now += timedelta(minutes=5)

    response = post(client, 10)
    assert response.status_code == 429
    assert "today's limit of 4" in response.json()["detail"]
    # Wait until the first call is 24 hours old: 24h minus the 20 minutes that have passed.
    assert int(response.headers["Retry-After"]) == pytest.approx(24 * 3600 - 20 * 60, abs=2)

    clock.now = START + timedelta(hours=24, seconds=1)
    assert post(client, 11).status_code == 200


def test_one_users_limit_doesnt_block_another(client, model, limits, clock):
    post(client, 0), post(client, 1)
    assert post(client, 2).status_code == 429
    assert post(signed_in("bob"), 3).status_code == 200


def test_cap_for_all_users_together(client, model, limits, clock):
    users = [client, signed_in("bob"), signed_in("carol"), signed_in("dave")]
    n = 0
    for user in users[:3]:
        for _ in range(2):
            assert post(user, n).status_code == 200
            n += 1
    response = post(users[3], n)  # dave hasn't used anything, but everyone together has
    assert response.status_code == 429
    assert response.json()["detail"] == "Nookmark has reached its daily limit. Try again later."


@pytest.mark.parametrize("error", [VisionError("bad output"), RateLimited(30)])
def test_failed_calls_give_their_place_back(client, limits, clock, monkeypatch, error):
    def failing(jpeg):
        raise error
    monkeypatch.setattr("app.routers.identify.identify", failing)
    for n in range(5):
        assert post(client, n).status_code in (502, 429)
    monkeypatch.setattr("app.routers.identify.identify", lambda jpeg: FOUND)
    assert post(client, 9).status_code == 200  # none of the failures were counted


def test_refused_calls_dont_use_up_the_allowance(client, model, limits, clock):
    post(client, 0), post(client, 1)
    for n in range(2, 10):
        assert post(client, n).status_code == 429  # hammering while limited
    clock.now += timedelta(seconds=61)
    assert post(client, 20).status_code == 200  # the refusals weren't recorded as calls
