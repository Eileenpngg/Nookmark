"""Download a shop's product photo without letting the URL point the server anywhere else (SSRF).

The URL comes from the user's browser (the extension reads it from the product page), so
it's treated as untrusted. Each of these is checked, and checked again on every redirect:
- https only, port 443, no user:password@ in the URL.
- The host must be one of the shops' image servers (PHOTO_HOSTS). This is the main defence:
  the server can't be sent to localhost, the cloud metadata address, or any other site.
- Every address the host name resolves to must be a public internet address. This catches
  an allowed name that points somewhere private (misconfigured or hijacked DNS).
- At most 3 redirects, each one re-checked as above.
- 10-second timeout and a 5 MB cap, read in pieces, so a huge or slow reply can't tie up
  the server. Only image content types.
- The bytes then go through images.prepare_image: pixel cap, real format check, re-encoded
  to a fresh JPEG, so nothing hidden in the file is kept.

Known gap: the address is checked, then the HTTP client resolves the name again to connect.
Someone who controls one of the allowed shops' DNS could switch addresses in between
(DNS rebinding). The allow-list makes that a very small risk.
"""

import ipaddress
import socket
from collections.abc import Callable
from urllib.parse import urljoin, urlsplit

import httpx2

from app.images import MAX_UPLOAD_BYTES, InvalidImage, prepare_image

# The shops' image servers. A refused photo says which host it came from, so add it here if
# a shop uses another one.
#   Lazada  laz-img-sg.alicdn.com (product data) and img.lazcdn.com (share image):
#           both seen on a real Lazada SG product page, Dec 2026. Also sg-live-01.slatic.net.
#   IKEA    www.ikea.com/sg/en/images/products/... (seen on a real IKEA SG page, Dec 2026)
#   Google  encrypted-tbn0..3.gstatic.com (Google Shopping thumbnails, Dec 2026)
#   Shopee  down-sg.img.susercontent.com, down-my.img.susercontent.com (NOT yet confirmed)
PHOTO_HOSTS = (
    "susercontent.com", "lazcdn.com", "slatic.net", "ikea.com",
    # Exact names only: alicdn.com as a whole is Alibaba's entire content network.
    "laz-img-sg.alicdn.com", "laz-img-my.alicdn.com",
    # Google Shopping's product photos (app.shopping), seen Dec 2026. Exact names only:
    # gstatic.com as a whole serves much more than shopping photos.
    "encrypted-tbn0.gstatic.com", "encrypted-tbn1.gstatic.com",
    "encrypted-tbn2.gstatic.com", "encrypted-tbn3.gstatic.com",
)
MAX_REDIRECTS = 3
TIMEOUT_SECONDS = 10
MAX_URL_LENGTH = 2048
# image/jpg and image/pjpeg aren't official names, but servers send them: Lazada's image
# server labels JPEGs image/jpg (seen Dec 2026). The label is only a first filter; the real
# check is prepare_image decoding the file as JPEG, PNG or WebP.
IMAGE_TYPES = ("image/jpeg", "image/jpg", "image/pjpeg", "image/png", "image/webp")
# Ask for formats we can read; without this some CDNs send AVIF.
ACCEPT = "image/webp,image/jpeg,image/png;q=0.9"
USER_AGENT = "Mozilla/5.0 (compatible; NookmarkBot/0.1)"

Resolver = Callable[[str], list[str]]


class PhotoRefused(ValueError):
    """The photo can't be fetched. The message is safe to show the user."""


def resolve(host: str) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError as err:
        raise PhotoRefused("Couldn't reach the shop's image server") from err
    return [info[4][0] for info in infos]


def host_allowed(host: str) -> bool:
    return any(host == allowed or host.endswith("." + allowed) for allowed in PHOTO_HOSTS)


def check_url(url: str, resolver: Resolver) -> None:
    if len(url) > MAX_URL_LENGTH:
        raise PhotoRefused("Photo link is too long")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as err:
        raise PhotoRefused("Not a valid photo link") from err
    host = (parts.hostname or "").rstrip(".").lower()
    if parts.scheme != "https" or port not in (None, 443) or parts.username or parts.password:
        raise PhotoRefused("Photo link must be a plain https:// link")
    if not host_allowed(host):
        raise PhotoRefused(f"Photos can only come from Shopee, Lazada or IKEA (not {host[:80]})")
    addresses = resolver(host)
    if not addresses:
        raise PhotoRefused("Couldn't reach the shop's image server")
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])  # drop an IPv6 zone like %eth0
        if not ip.is_global or ip.is_multicast:
            raise PhotoRefused("The shop's image server has a private address")


def _read_capped(response: httpx2.Response) -> bytes:
    declared = response.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_UPLOAD_BYTES:
        raise PhotoRefused("Photo is too large")
    body = bytearray()
    for chunk in response.iter_bytes():
        body += chunk
        if len(body) > MAX_UPLOAD_BYTES:
            raise PhotoRefused("Photo is too large")
    return bytes(body)


def fetch_photo(url: str, client: httpx2.Client | None = None,
                resolver: Resolver = resolve) -> bytes:
    """Download and clean a product photo. Returns a JPEG made by us, or raises PhotoRefused."""
    own_client = client is None
    client = client or httpx2.Client(
        timeout=TIMEOUT_SECONDS, follow_redirects=False,  # redirects are followed by hand
        headers={"User-Agent": USER_AGENT, "Accept": ACCEPT},
    )
    try:
        for _ in range(MAX_REDIRECTS + 1):
            check_url(url, resolver)
            try:
                with client.stream("GET", url) as response:
                    if response.is_redirect:
                        url = urljoin(url, response.headers.get("location", ""))
                        continue
                    if response.status_code != 200:
                        raise PhotoRefused("The shop didn't send the photo")
                    content_type = response.headers.get("content-type", "").split(";")[0].strip()
                    if content_type not in IMAGE_TYPES:
                        raise PhotoRefused("That link isn't a photo")
                    data = _read_capped(response)
            except httpx2.HTTPError as err:
                raise PhotoRefused("Couldn't download the photo") from err
            try:
                return prepare_image(data)
            except InvalidImage as err:
                raise PhotoRefused(str(err)) from err
        raise PhotoRefused("Too many redirects")
    finally:
        if own_client:
            client.close()
