"""Google Shopping results for an identified item, through SerpApi (a paid wrapper; the key
stays on this server).

- One search per item name and country, cached for SHOPPING_CACHE_HOURS. A cached search is
  free and doesn't count towards any limit.
- Results come back with Google's product page, not the shop's. The shop's own link costs one
  more search, so it's only looked up when the user opens a match (and then cached).
- Every result is checked before use: names, prices and links are what Google listed, never
  made up, and photos must be on Google's image servers (they're downloaded for ranking).
- Limits per user and for everyone per 24 hours, counted the same way as identify calls
  (app.usage): reserve first, give the place back if SerpApi didn't charge.
- Errors never include the request address: it holds the API key.

Checked against real responses (Dec 2026): gl=sg with location "Singapore" and
google.com.sg brings up Singapore shops; prices are converted to the country's currency, and
a listing in another currency carries `alternative_price` (e.g. "US$350").
"""

import hashlib
import json
import logging
import re
import unicodedata
from datetime import timedelta
from decimal import Decimal
from typing import Annotated
from urllib.parse import urlsplit

import httpx2
from pydantic import AfterValidator, BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.config import settings
from app.enums import Country
from app.matching import Scored
from app.models import ShoppingCache, ShoppingCall, ShoppingLink, User
from app.safe_fetch import MAX_URL_LENGTH, host_allowed
from app.usage import DAY, LimitReached, _aware, check_limit, now, release_call

logger = logging.getLogger(__name__)

SERPAPI_URL = "https://serpapi.com/search"
SERPAPI_IMAGE_URL = "https://serpapi.com/image"  # upload for a Google Lens search (app.visual)
TIMEOUT_SECONDS = 30
GOOGLE_PHOTO_HOSTS = tuple(f"encrypted-tbn{n}.gstatic.com" for n in range(4))
WHERE = {
    Country.SG: {"gl": "sg", "location": "Singapore", "google_domain": "google.com.sg"},
    Country.MY: {"gl": "my", "location": "Malaysia", "google_domain": "google.com.my"},
}


class ShoppingError(Exception):
    """SerpApi couldn't answer. The message is safe to show the user."""


def _https(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("must be a plain https:// link")
    return url


def _is_google_photo(host: str) -> bool:
    return host.rstrip(".").lower() in GOOGLE_PHOTO_HOSTS and host_allowed(host)


def _google_photo(url: str) -> str:
    _https(url)
    if not _is_google_photo(urlsplit(url).hostname or ""):
        raise ValueError("photo must be on Google's image servers")
    return url


class Product(BaseModel):
    """One Google Shopping result, as Google listed it."""

    product_id: str = Field(pattern=re.compile(r"^\d{1,30}$"))
    title: str = Field(min_length=1, max_length=300)
    source: str = Field(min_length=1, max_length=120)  # the shop's name
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    original_price: str | None = Field(default=None, max_length=40)  # e.g. "US$350": listed in another currency
    image: Annotated[str, Field(max_length=MAX_URL_LENGTH), AfterValidator(_google_photo)]
    token: str = Field(min_length=1, max_length=4096)  # for looking up the shop link; never sent to the browser

    @property
    def local(self) -> bool:
        """Listed in the country's own currency: a good sign it's a local shop."""
        return self.original_price is None


def _serpapi(params: dict, client: httpx2.Client | None = None) -> dict:
    """One SerpApi search. Tests replace this (and _serpapi_upload) so nothing real is sent."""
    return _send(lambda c, key: c.get(SERPAPI_URL, params={**params, "api_key": key}), client)


def _serpapi_upload(jpeg: bytes, client: httpx2.Client | None = None) -> dict:
    """Upload an image to SerpApi's Image API, for a Google Lens search by image_id. The key
    goes in the form body, not the URL."""
    return _send(lambda c, key: c.post(SERPAPI_IMAGE_URL, data={"api_key": key},
                                       files={"image": ("screenshot.jpg", jpeg, "image/jpeg")}), client)


def _send(request, client: httpx2.Client | None) -> dict:
    if not settings.serpapi_key.get_secret_value():
        raise ShoppingError("Shopping search isn't set up (no SERPAPI_KEY)")
    own_client = client is None
    client = client or httpx2.Client(timeout=TIMEOUT_SECONDS)
    try:
        response = request(client, settings.serpapi_key.get_secret_value())
        body = response.json()
    except (httpx2.HTTPError, ValueError):
        # Not str(err): it can contain the URL, and the URL contains the key.
        raise ShoppingError("Shopping search didn't answer. Try again.") from None
    finally:
        if own_client:
            client.close()
    if not isinstance(body, dict):
        raise ShoppingError("Shopping search sent something unexpected")
    error = body.get("error")
    if isinstance(error, str):
        if "hasn't returned any results" in error:
            return {}  # SerpApi reports "no results" as an error
        logger.warning("SerpApi error (status %s): %s", response.status_code, error[:200])
        if "run out of searches" in error or response.status_code == 429:
            raise ShoppingError("Nookmark's shopping searches are used up for now. Use the shop links.")
        raise ShoppingError("Shopping search failed. Use the shop links.")
    if response.status_code != 200:
        raise ShoppingError("Shopping search failed. Use the shop links.")
    return body


def parse_products(body: dict) -> list[Product]:
    """The usable results, in Google's order. Results that fail a check are left out."""
    products, bad = [], 0
    for item in body.get("shopping_results") or []:
        if not isinstance(item, dict):
            bad += 1
            continue
        alternative = item.get("alternative_price")
        try:
            price = item.get("extracted_price")
            products.append(Product(
                product_id=str(item.get("product_id", "")),
                title=item.get("title") or "",
                source=item.get("source") or "",
                price=None if price is None else round(Decimal(str(price)), 2),
                original_price=alternative.get("price") if isinstance(alternative, dict) else None,
                image=item.get("thumbnail") or "",
                token=item.get("immersive_product_page_token") or "",
            ))
        except (ValidationError, ArithmeticError, TypeError, ValueError):
            bad += 1
    if bad:
        logger.info("Left out %d Google Shopping results that failed checks", bad)
    return products


class Shop(BaseModel):
    """One shop's cheapest listing of a product."""

    product_id: str
    source: str
    price: Decimal | None
    price_varies: bool  # it lists the product at several prices (sizes or options)
    original_price: str | None
    local: bool


def group_products(products: list[Product]) -> list[list[Product]]:
    """Listings of the same product together, in the order each product first appears. The same
    product means the same title and the same photo: a title alone can cover different things
    (three paintings all called "Black / White Abstract Painting")."""
    groups: dict[tuple[str, str], list[Product]] = {}
    for p in products:
        groups.setdefault((" ".join(p.title.casefold().split()), p.image), []).append(p)
    return list(groups.values())


def _words(text: str) -> list[str]:
    """Lower-case words without accents or apostrophes: "De'Longhi Café" -> delonghi, cafe."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.findall(r"[^\W_]+", re.sub(r"['\u2019]", "", plain.casefold()))


def names_in(title: str, names: list[str]) -> int:
    """How many of `names` the title has, as whole words however they're split ("De Longhi" is
    DeLonghi, but "Ninja" isn't in "Ninjago")."""
    words = _words(title)
    wanted = {"".join(_words(name)) for name in names} - {""}
    longest = max(map(len, wanted), default=0)
    found = set()
    for i in range(len(words)):
        joined = ""
        for word in words[i:]:
            joined += word
            if len(joined) > longest:
                break
            if joined in wanted:
                found.add(joined)
    return len(found)


def named_first(scored: list[Scored], titles: list[str], names: list[str]) -> list[Scored]:
    """Products whose title has the brand (or the words the user typed) before the others; in
    each part the order stays by looks. CLIP can't read a brand: without this, a search with
    27 Simplus coffee makers in it showed none. No title has it: the order doesn't change."""
    return sorted(scored, key=lambda s: -names_in(titles[s.index], names))


def shops_for(group: list[Product]) -> list[Shop]:
    """The shops selling one product, cheapest first (no price last)."""
    by_source: dict[str, list[Product]] = {}
    for p in group:
        by_source.setdefault(p.source, []).append(p)

    def price(p: Product | Shop) -> tuple[bool, Decimal]:
        return p.price is None, p.price or Decimal(0)

    shops = []
    for listings in by_source.values():
        cheapest = min(listings, key=price)
        shops.append(Shop(product_id=cheapest.product_id, source=cheapest.source, price=cheapest.price,
                          price_varies=len({p.price for p in listings if p.price is not None}) > 1,
                          original_price=cheapest.original_price, local=cheapest.local))
    return sorted(shops, key=price)


def reserve(db: Session, user: User) -> ShoppingCall:
    call = ShoppingCall(user_id=user.id, created_at=now())
    db.add(call)
    db.commit()
    try:
        check_limit(db, user.id, DAY, settings.shopping_per_day,
                    f"You've reached today's limit of {settings.shopping_per_day} shopping searches.",
                    model=ShoppingCall)
        check_limit(db, None, DAY, settings.shopping_all_users_per_day,
                    "Nookmark has reached its daily shopping search limit. Use the shop links.",
                    model=ShoppingCall)
    except LimitReached:
        release_call(db, call)
        raise
    return call


def cache_key(query: str, country: Country) -> str:
    return f"{country.value}:{' '.join(query.lower().split())}"[:300]


def fresh(row) -> bool:
    return row is not None and _aware(row.created_at) > now() - timedelta(hours=settings.shopping_cache_hours)


def cached_products(db: Session, query: str, country: Country) -> list[Product] | None:
    row = db.get(ShoppingCache, cache_key(query, country))
    if not fresh(row):
        return None
    return [Product.model_validate(p) for p in json.loads(row.results)]


def search(db: Session, user: User, query: str, country: Country,
           client: httpx2.Client | None = None) -> list[Product]:
    """Google Shopping results for `query` in the user's country: from the cache, or one paid search."""
    cached = cached_products(db, query, country)
    if cached is not None:
        return cached
    call = reserve(db, user)
    try:
        body = _serpapi({"engine": "google_shopping", "q": query, "hl": "en", **WHERE[country]}, client)
    except ShoppingError:
        release_call(db, call)  # not charged
        raise
    products = parse_products(body)
    db.merge(ShoppingCache(key=cache_key(query, country), created_at=now(),
                           results=json.dumps([p.model_dump(mode="json") for p in products])))
    db.commit()
    return products


def shop_link(db: Session, user: User, query: str, country: Country, product_id: str,
              source: str | None = None, client: httpx2.Client | None = None) -> str | None:
    """The shop's own page for a product from a cached search, or None if there isn't one.
    Several shops can share a product_id, so `source` says which shop's page is wanted.
    Raises KeyError if that product wasn't in a (still cached) search."""
    key = f"{country.value}:{product_id}"
    if source is not None:
        key += ":" + hashlib.sha256(source.encode()).hexdigest()[:16]
    row = db.get(ShoppingLink, key)
    if row is not None:
        return row.url
    product = next((p for p in cached_products(db, query, country) or []
                    if p.product_id == product_id and source in (None, p.source)), None)
    if product is None:
        raise KeyError(product_id)
    call = reserve(db, user)
    try:
        body = _serpapi({"engine": "google_immersive_product", "page_token": product.token}, client)
    except ShoppingError:
        release_call(db, call)
        raise
    url = pick_store_link(body, product.source)
    if url:
        db.merge(ShoppingLink(key=key, url=url, created_at=now()))
        db.commit()
    return url


def pick_store_link(body: dict, source: str) -> str | None:
    """The link of the shop the result came from (same name), else the first shop's."""
    stores = (body.get("product_results") or {}).get("stores") or []
    links = []
    for store in stores:
        if not isinstance(store, dict) or not isinstance(store.get("link"), str):
            continue
        link = store["link"]
        try:
            _https(link)
        except ValueError:
            continue
        if len(link) > MAX_URL_LENGTH:
            continue
        if store.get("name") == source:
            return link
        links.append(link)
    return links[0] if links else None
