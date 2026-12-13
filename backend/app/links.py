"""Decide whether a pasted link is allowed, and which platform it is from.

Only exact hosts and known path shapes pass. Everything else is rejected, including
short links (vm.tiktok.com): resolving them means following redirects to wherever
they point, which is an SSRF risk.
"""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

TIKTOK_HOSTS = {"tiktok.com", "www.tiktok.com", "m.tiktok.com"}
INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com"}

TIKTOK_PATH = re.compile(r"^/(@[\w.-]+)/(video|photo)/(\d+)/?$")
INSTAGRAM_PATH = re.compile(r"^/(reel|reels|p)/([\w-]+)/?$")


class InvalidLink(ValueError):
    """The link is not one we accept. The message is safe to show the user."""


@dataclass(frozen=True)
class ParsedLink:
    platform: str  # "tiktok" or "instagram"
    url: str  # canonical form: no query string, no tracking parameters


def parse_link(raw: str) -> ParsedLink:
    parts = urlsplit(raw.strip())
    host = (parts.hostname or "").lower()

    if parts.scheme != "https":
        raise InvalidLink("Link must start with https://")
    if parts.username or parts.password or parts.port not in (None, 443):
        raise InvalidLink("Link must not contain a username, password or port")

    if host in TIKTOK_HOSTS:
        if match := TIKTOK_PATH.match(parts.path):
            user, kind, video_id = match.groups()
            return ParsedLink("tiktok", f"https://www.tiktok.com/{user}/{kind}/{video_id}")
        raise InvalidLink("Paste a TikTok video link, like tiktok.com/@user/video/123")

    if host in INSTAGRAM_HOSTS:
        if match := INSTAGRAM_PATH.match(parts.path):
            kind, code = match.groups()
            kind = "reel" if kind == "reels" else kind
            return ParsedLink("instagram", f"https://www.instagram.com/{kind}/{code}/")
        raise InvalidLink("Paste an Instagram reel or post link, like instagram.com/reel/abc")

    if host.endswith(("vm.tiktok.com", "vt.tiktok.com")):
        raise InvalidLink("Short links aren't supported: open it and copy the full TikTok link")
    raise InvalidLink("Only TikTok and Instagram links are supported")
