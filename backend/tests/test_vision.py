import json

import httpx2
import pytest

from app.vision import Identification, RateLimited, VisionError, identify

GOOD = {
    "found": True, "item_name": "green velvet sofa", "product_type": "seating",
    "colour": "green", "material": "velvet", "style": "mid-century", "brand": None,
    "search_phrases": ["green velvet sofa gold legs", "green velvet sofa"],
}


def groq_reply(content: str, status: int = 200) -> httpx2.Response:
    return httpx2.Response(status, json={"choices": [{"message": {"content": content}}]})


def fake_groq(*responses: httpx2.Response):
    """A fake Groq that returns these responses in order and records requests."""
    queue, calls = list(responses), []

    def handler(request):
        calls.append(json.loads(request.content))
        return queue.pop(0)

    return httpx2.Client(transport=httpx2.MockTransport(handler)), calls


def test_valid_reply_is_parsed():
    client, calls = fake_groq(groq_reply(json.dumps(GOOD)))

    result = identify(b"jpeg", client)

    assert result == Identification(**GOOD)
    body = calls[0]
    assert body["response_format"]["json_schema"]["strict"] is True
    assert body["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_bad_output_is_retried_once():
    client, calls = fake_groq(groq_reply("sorry, I can't do JSON"), groq_reply(json.dumps(GOOD)))

    assert identify(b"jpeg", client).item_name == "green velvet sofa"
    assert len(calls) == 2


def test_wrong_shape_is_retried_then_fails():
    wrong = json.dumps({**GOOD, "product_type": "spaceship"})
    client, calls = fake_groq(groq_reply(wrong), groq_reply(wrong))

    with pytest.raises(VisionError):
        identify(b"jpeg", client)
    assert len(calls) == 2


def test_rate_limit_is_not_retried_and_reports_wait():
    limited = httpx2.Response(429, headers={"retry-after": "20"}, json={"error": {}})
    client, calls = fake_groq(limited)

    with pytest.raises(RateLimited) as err:
        identify(b"jpeg", client)
    assert err.value.retry_after == 20
    assert len(calls) == 1


def test_auth_error_is_not_retried():
    client, calls = fake_groq(httpx2.Response(401, json={"error": {}}))

    with pytest.raises(VisionError):
        identify(b"jpeg", client)
    assert len(calls) == 1


def test_server_error_is_retried():
    client, calls = fake_groq(httpx2.Response(503), groq_reply(json.dumps(GOOD)))

    assert identify(b"jpeg", client).found is True
    assert len(calls) == 2


def test_search_phrases_are_cleaned_of_url_tricks():
    sneaky = {**GOOD, "search_phrases": ["sofa?x=1&y=<script>", "lamp"]}

    result = Identification(**sneaky)

    assert result.search_phrases[0] == "sofa x 1&y script"
