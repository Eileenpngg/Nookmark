import json

import httpx2

from app import fetch
from app.fetch import Details, fetch_details, parse_instagram, parse_tiktok
from app.links import parse_link

TIKTOK = parse_link("https://www.tiktok.com/@a/video/123")
INSTAGRAM = parse_link("https://www.instagram.com/reel/Abc123/")


def tiktok_page(desc="Green velvet sofa #home", cover="https://p16.tiktokcdn.com/c.jpg"):
    data = {"__DEFAULT_SCOPE__": {"webapp.video-detail": {"itemInfo": {"itemStruct": {
        "desc": desc, "video": {"cover": cover}}}}}}
    return (f'<html><script id="{fetch.TIKTOK_DATA_ID}" type="application/json">'
            f"{json.dumps(data)}</script></html>")


INSTAGRAM_PAGE = """<html><head>
<meta property="og:title" content="Jo on Instagram: &quot;Small flat, big ideas&quot;" />
<meta property="og:image" content="https://scontent.cdninstagram.com/x.jpg" />
</head></html>"""


def client_returning(response: httpx2.Response) -> httpx2.Client:
    return httpx2.Client(transport=httpx2.MockTransport(lambda request: response))


def test_parse_tiktok_reads_caption_and_cover():
    assert parse_tiktok(tiktok_page()) == Details(
        "Green velvet sofa #home", "https://p16.tiktokcdn.com/c.jpg")


def test_parse_instagram_reads_quoted_caption_and_image():
    assert parse_instagram(INSTAGRAM_PAGE) == Details(
        "Small flat, big ideas", "https://scontent.cdninstagram.com/x.jpg")


def test_parsers_return_none_when_page_has_no_details():
    assert parse_tiktok("<html><title>TikTok</title></html>") is None
    assert parse_tiktok(f'<script id="{fetch.TIKTOK_DATA_ID}">not json</script>') is None
    assert parse_instagram("<html><title>Instagram</title></html>") is None


def test_fetch_details_end_to_end_with_fake_network():
    client = client_returning(httpx2.Response(200, text=tiktok_page()))

    assert fetch_details(TIKTOK, client).caption == "Green velvet sofa #home"


def test_redirects_are_not_followed():
    redirect = httpx2.Response(302, headers={"location": "http://169.254.169.254/"})

    assert fetch_details(INSTAGRAM, client_returning(redirect)) is None


def test_error_status_gives_none():
    assert fetch_details(TIKTOK, client_returning(httpx2.Response(500))) is None


def test_oversized_page_is_abandoned(monkeypatch):
    monkeypatch.setattr(fetch, "MAX_BYTES", 100)
    client = client_returning(httpx2.Response(200, text=tiktok_page() + " " * 200))

    assert fetch_details(TIKTOK, client) is None


def test_network_error_gives_none():
    def fail(request):
        raise httpx2.ConnectError("no route")

    client = httpx2.Client(transport=httpx2.MockTransport(fail))

    assert fetch_details(TIKTOK, client) is None


def test_api_uses_fetched_caption_and_thumbnail(client, monkeypatch):
    found = Details("Rattan lamp " * 40, "https://p16.tiktokcdn.com/c.jpg")
    monkeypatch.setattr("app.routers.items.fetch_details", lambda link: found)

    item = client.post("/items", json={"url": TIKTOK.url}).json()

    assert item["title"] == found.caption[:300]
    assert item["thumbnail_url"] == "https://p16.tiktokcdn.com/c.jpg"


def test_api_typed_title_wins_and_bad_thumbnail_dropped(client, monkeypatch):
    found = Details("caption", "javascript:alert(1)")
    monkeypatch.setattr("app.routers.items.fetch_details", lambda link: found)

    item = client.post("/items", json={"url": TIKTOK.url, "title": "My note"}).json()

    assert item["title"] == "My note"
    assert item["thumbnail_url"] is None
