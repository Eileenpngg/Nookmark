import pytest

from app.links import InvalidLink, parse_link


@pytest.mark.parametrize(
    ("pasted", "platform", "saved"),
    [
        ("https://www.tiktok.com/@home.ideas/video/7312345678901234567",
         "tiktok", "https://www.tiktok.com/@home.ideas/video/7312345678901234567"),
        # tracking parameters and mobile host are cleaned up
        ("https://m.tiktok.com/@a_b/video/123?is_from_webapp=1&sender_device=pc",
         "tiktok", "https://www.tiktok.com/@a_b/video/123"),
        ("https://www.tiktok.com/@a/photo/456", "tiktok", "https://www.tiktok.com/@a/photo/456"),
        ("https://www.instagram.com/reel/C1a-B2c_D3/?igsh=xyz",
         "instagram", "https://www.instagram.com/reel/C1a-B2c_D3/"),
        ("https://instagram.com/reels/Abc123", "instagram", "https://www.instagram.com/reel/Abc123/"),
        ("https://www.instagram.com/p/Abc123/", "instagram", "https://www.instagram.com/p/Abc123/"),
    ],
)
def test_allowed_links_are_cleaned(pasted, platform, saved):
    link = parse_link(pasted)

    assert (link.platform, link.url) == (platform, saved)


@pytest.mark.parametrize(
    "pasted",
    [
        "http://www.tiktok.com/@a/video/1",  # not https
        "https://example.com/@a/video/1",  # other site
        "https://tiktok.com.evil.com/@a/video/1",  # lookalike: real host is evil.com
        "https://eviltiktok.com/@a/video/1",  # lookalike suffix
        "https://www.tiktok.com@evil.com/@a/video/1",  # userinfo trick: host is evil.com
        "https://www.tiktok.com:8080/@a/video/1",  # unusual port
        "https://vm.tiktok.com/ZMabc123/",  # short link: would need redirects
        "https://www.tiktok.com/@a",  # profile, not a video
        "https://www.instagram.com/someone/",  # profile, not a reel
        "https://127.0.0.1/@a/video/1",  # internal address
        "https://169.254.169.254/latest/meta-data/",  # cloud metadata address
    ],
)
def test_other_links_are_rejected(pasted):
    with pytest.raises(InvalidLink):
        parse_link(pasted)


def test_api_rejects_disallowed_link_with_reason(client):
    response = client.post("/items", json={"url": "https://example.com/video/1"})

    assert response.status_code == 422
    assert response.json()["detail"] == "Only TikTok and Instagram links are supported"


def test_api_saves_platform_and_clean_url(client):
    pasted = "https://www.tiktok.com/@a/video/123?lang=en"

    item = client.post("/items", json={"url": pasted}).json()

    assert item["platform"] == "tiktok"
    assert item["url"] == "https://www.tiktok.com/@a/video/123"
