"""Visual search: products that look like the screenshot, from Google Lens through SerpApi.

For items words describe badly (a knobbly vase, an odd table base), where the text search
(app.shopping) comes back with the wrong things.

- The screenshot (the user's boxed crop, re-encoded by app.images, so no metadata) is
  uploaded to SerpApi's Image API, then searched with Google Lens in the user's country.
  SerpApi says the uploaded image's id expires after 10 minutes.
- One search per screenshot and country, cached like the text search: the same screenshot
  never pays twice, so it runs at most once per item.
- Its own daily caps (it costs 1-2 searches), and it also counts towards the shopping caps.
- Every result is checked: plain https links, photos on Google's image servers, and social
  and video sites left out (a reel or a pin of the item is not somewhere to buy it).
- Lens shows a price for only some results. One is kept only when it's in the country's own
  currency; otherwise there's no price (never a guessed one). Saving still reads the price
  from the shop's own page.

Checked against a real response (Dec 2026, Singapore): 60 visual matches, each with title,
link, source and a Google thumbnail; 2 had a price, both {"currency": "SGD"}; 4 were
Instagram or YouTube.
"""

import hashlib
import io
import json
import logging
from decimal import Decimal
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app import shopping
from app.config import settings
from app.enums import CURRENCY, Country
from app.images import open_jpeg
from app.models import ShoppingCache, User, VisualCall
from app.safe_fetch import MAX_URL_LENGTH
from app.shopping import ShoppingError, _google_photo, _https
from app.usage import DAY, LimitReached, check_limit, now, release_call

logger = logging.getLogger(__name__)

MAX_UPLOAD = 480_000  # SerpApi's Image API takes up to 500 KB
# Sites where the item is shown, not sold. A host matches if it is one of these or under one.
NOT_SHOPS = ("instagram.com", "youtube.com", "youtu.be", "tiktok.com", "facebook.com", "fb.com",
             "reddit.com", "x.com", "twitter.com", "threads.net", "threads.com", "xiaohongshu.com",
             "lemon8-app.com", "tumblr.com", "flickr.com")
COUNTRY_CODE = {Country.SG: "sg", Country.MY: "my"}


def is_shop_link(url: str) -> bool:
    host = (urlsplit(url).hostname or "").rstrip(".").lower()
    if not host:
        return False
    if "pinterest" in host.split("."):  # pinterest.com, sg.pinterest.com, pinterest.co.uk...
        return False
    return not any(host == site or host.endswith("." + site) for site in NOT_SHOPS)


def _shop_link(url: str) -> str:
    _https(url)
    if not is_shop_link(url):
        raise ValueError("not a shop")
    return url


class VisualMatch(BaseModel):
    """One Google Lens result, as Google listed it."""

    title: str = Field(min_length=1, max_length=300)
    source: str = Field(min_length=1, max_length=120)  # the site's name
    link: Annotated[str, Field(max_length=MAX_URL_LENGTH), AfterValidator(_shop_link)]
    image: Annotated[str, Field(max_length=MAX_URL_LENGTH), AfterValidator(_google_photo)]
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)  # in the country's currency


def parse_matches(body: dict, country: Country) -> tuple[list[VisualMatch], int]:
    """The usable results in Lens's order, and how many were left out (failed a check or not
    a shop)."""
    matches, left_out = [], 0
    for item in body.get("visual_matches") or []:
        if not isinstance(item, dict):
            left_out += 1
            continue
        price = item.get("price")
        try:
            amount = None
            if isinstance(price, dict) and price.get("currency") == CURRENCY[country]:
                value = price.get("extracted_value")
                amount = None if value is None else round(Decimal(str(value)), 2)
            matches.append(VisualMatch(title=item.get("title") or "", source=item.get("source") or "",
                                       link=item.get("link") or "", image=item.get("thumbnail") or "",
                                       price=amount))
        except (ValidationError, ArithmeticError, TypeError, ValueError):
            left_out += 1
    return matches, left_out


def small_jpeg(jpeg: bytes) -> bytes:
    """The screenshot as a JPEG under SerpApi's upload limit (most already are)."""
    if len(jpeg) <= MAX_UPLOAD:
        return jpeg
    image = open_jpeg(jpeg)
    for side, quality in ((1024, 80), (800, 75), (640, 70), (480, 60)):
        copy = image.copy()
        copy.thumbnail((side, side))
        out = io.BytesIO()
        copy.save(out, format="JPEG", quality=quality)
        if out.tell() <= MAX_UPLOAD:
            return out.getvalue()
    raise ShoppingError("The screenshot is too large for visual search")


def cache_key(jpeg: bytes, country: Country) -> str:
    return f"lens:{country.value}:{hashlib.sha256(jpeg).hexdigest()}"


def cached_matches(db: Session, jpeg: bytes, country: Country) -> tuple[list[VisualMatch], int] | None:
    row = db.get(ShoppingCache, cache_key(jpeg, country))
    if not shopping.fresh(row):
        return None
    saved = json.loads(row.results)
    return [VisualMatch.model_validate(m) for m in saved["matches"]], saved["left_out"]


def _reserve(db: Session, user: User) -> list:
    """Record the visual search and its shopping search, or raise LimitReached (and record
    neither)."""
    call = VisualCall(user_id=user.id, created_at=now())
    db.add(call)
    db.commit()
    try:
        check_limit(db, user.id, DAY, settings.visual_per_day,
                    f"You've reached today's limit of {settings.visual_per_day} visual searches.",
                    model=VisualCall)
        check_limit(db, None, DAY, settings.visual_all_users_per_day,
                    "Nookmark has reached its daily visual search limit. Use the shop links.",
                    model=VisualCall)
        return [call, shopping.reserve(db, user)]
    except LimitReached:
        release_call(db, call)
        raise


def search(db: Session, user: User, jpeg: bytes, country: Country) -> tuple[list[VisualMatch], int]:
    """Lens results for the screenshot in the user's country: from the cache, or a paid search.
    Returns the usable matches and how many results were left out."""
    cached = cached_matches(db, jpeg, country)
    if cached is not None:
        return cached
    upload = small_jpeg(jpeg)
    calls = _reserve(db, user)
    try:
        uploaded = shopping._serpapi_upload(upload)
        image_id = uploaded.get("image_id")
        if not isinstance(image_id, str) or not 0 < len(image_id) <= 200:
            raise ShoppingError("Visual search failed. Use the shop links.")
        body = shopping._serpapi({"engine": "google_lens", "image_id": image_id, "type": "visual_matches",
                                  "country": COUNTRY_CODE[country], "hl": "en"})
    except ShoppingError:
        for call in calls:
            release_call(db, call)  # not charged
        raise
    matches, left_out = parse_matches(body, country)
    if left_out:
        logger.info("Left out %d Google Lens results (failed a check or not a shop)", left_out)
    db.merge(ShoppingCache(key=cache_key(jpeg, country), created_at=now(), results=json.dumps(
        {"matches": [m.model_dump(mode="json") for m in matches], "left_out": left_out})))
    db.commit()
    return matches, left_out
