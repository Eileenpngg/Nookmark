"""Fetch a public TikTok/Instagram page (no login) and read its caption and preview image.

Safety rules, because the server is fetching pages on a user's behalf:
- Only URLs that already passed links.parse_link, which rebuilds them on a fixed host.
- No redirects followed: a redirect could point anywhere, including internal addresses.
- Short timeout and a size cap, so one slow or huge page can't tie up the server.
Any failure returns None. The user can still type a title.
"""

import json
from dataclasses import dataclass
from html.parser import HTMLParser

import httpx2

from app.links import ParsedLink

TIMEOUT_SECONDS = 8
MAX_BYTES = 3_000_000
USER_AGENT = "Mozilla/5.0 (compatible; NookmarkBot/0.1)"
TIKTOK_DATA_ID = "__UNIVERSAL_DATA_FOR_REHYDRATION__"


@dataclass(frozen=True)
class Details:
    caption: str | None
    thumbnail_url: str | None


class _PageParser(HTMLParser):
    """Collects <meta property/name content> tags and TikTok's embedded data script."""

    def __init__(self) -> None:
        super().__init__()
        self.meta: dict[str, str] = {}
        self.tiktok_json = ""
        self._in_tiktok_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "meta" and a.get("content"):
            key = a.get("property") or a.get("name")
            if key:
                self.meta.setdefault(key, a["content"])
        self._in_tiktok_script = tag == "script" and a.get("id") == TIKTOK_DATA_ID

    def handle_data(self, data: str) -> None:
        if self._in_tiktok_script:
            self.tiktok_json += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._in_tiktok_script = False


def parse_tiktok(html: str) -> Details | None:
    parser = _PageParser()
    parser.feed(html)
    try:
        scope = json.loads(parser.tiktok_json)["__DEFAULT_SCOPE__"]
        item = scope["webapp.video-detail"]["itemInfo"]["itemStruct"]
    except (ValueError, KeyError, TypeError):
        return None
    caption = (item.get("desc") or "").strip() or None
    cover = (item.get("video") or {}).get("cover") or None
    return Details(caption, cover) if caption or cover else None


def parse_instagram(html: str) -> Details | None:
    parser = _PageParser()
    parser.feed(html)
    # og:title looks like: 'Name on Instagram: "the caption"'
    title = parser.meta.get("og:title", "")
    _, sep, quoted = title.partition(' on Instagram: "')
    caption = quoted.removesuffix('"').strip() if sep else title.strip()
    image = parser.meta.get("og:image") or None
    return Details(caption or None, image) if caption or image else None


def download(url: str, client: httpx2.Client) -> str | None:
    """GET a page with no redirects and a size cap. None on any problem."""
    try:
        with client.stream("GET", url) as response:
            if response.status_code != 200:
                return None
            body = b""
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    return None
            return body.decode("utf-8", errors="replace")
    except httpx2.HTTPError:
        return None


def fetch_details(link: ParsedLink, client: httpx2.Client | None = None) -> Details | None:
    own_client = client is None
    client = client or httpx2.Client(
        timeout=TIMEOUT_SECONDS, follow_redirects=False, headers={"User-Agent": USER_AGENT}
    )
    try:
        html = download(link.url, client)
    finally:
        if own_client:
            client.close()
    if html is None:
        return None
    return parse_tiktok(html) if link.platform == "tiktok" else parse_instagram(html)
