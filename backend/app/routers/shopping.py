from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, StringConstraints
from sqlalchemy.orm import Session

from app import matching, shopping, visual
from app.auth import CurrentUser
from app.config import settings
from app.db import get_db
from app.enums import CURRENCY, Country
from app.images import MAX_UPLOAD_BYTES, InvalidImage, prepare_image
from app.matching import MAX_DESCRIPTION, TOP, TooManyRequests
from app.routers.identify import too_many
from app.usage import LimitReached

router = APIRouter(prefix="/shopping", tags=["shopping"])

Name = Annotated[str, StringConstraints(min_length=1, max_length=60)]
Query = Annotated[str, Form(min_length=2, max_length=100, description="What to search for")]


class ShoppingMatch(BaseModel):
    product_id: str
    title: str
    source: str  # the shop's name, as Google lists it
    price: Decimal | None  # the lowest one listed; this and the shop fields are shops[0]'s
    price_varies: bool  # that shop lists it at several prices (sizes or options)
    currency: str  # the country's: Google converts prices
    original_price: str | None  # set when the shop lists it in another currency, e.g. "US$350"
    local: bool  # listed in the country's own currency
    image: str
    shops: list[shopping.Shop]  # every shop listing this product, cheapest first
    rank: int
    score: float
    photo_score: float
    text_score: float | None


class ShoppingResult(BaseModel):
    matches: list[ShoppingMatch]
    found: int  # results Google returned (that passed our checks)
    local: int  # of those, listed in the country's own currency
    compared: int  # different products whose photo was compared
    skipped: int
    weak: bool  # no match looks much like the screenshot (VISUAL_AUTO_BELOW): try the photo search


class VisualResultMatch(BaseModel):
    title: str
    source: str  # the site's name, as Google lists it
    link: str  # the site's own page
    image: str
    price: Decimal | None  # only when Google lists it in the country's currency
    currency: str
    rank: int


class VisualResult(BaseModel):
    matches: list[VisualResultMatch]
    found: int  # usable results (shops, passed our checks)
    left_out: int  # failed a check, or not a shop (social and video sites)


class ShopLink(BaseModel):
    url: str


def _shopping_error(err: shopping.ShoppingError) -> HTTPException:
    return HTTPException(status.HTTP_502_BAD_GATEWAY, str(err))


@router.post("/matches")
def shopping_matches(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    image: Annotated[UploadFile, File(description="The screenshot that was identified")],
    query: Query,
    country: Annotated[Country, Form()],
    description: Annotated[str | None, Form(max_length=MAX_DESCRIPTION)] = None,
    names: Annotated[list[Name] | None, Form(max_length=10, description="The brand, or words the user "
                                             "added: products with them in the title come first")] = None,
    local_only: Annotated[bool, Form(description="Only shops listing in the country's currency")] = False,
) -> ShoppingResult:
    """Search Google Shopping for the item (one paid search, or the cached one) and return the
    TOP products that look most like the screenshot and the description, those of the right
    brand first, each with the shops that list it. Names, shops and prices are Google's listing; nothing is made up."""
    try:
        jpeg = prepare_image(image.file.read(MAX_UPLOAD_BYTES + 1))
    except InvalidImage as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err
    try:
        matching.limit.check(user.id)
    except TooManyRequests as err:
        raise too_many("Too many comparisons. Wait a minute.", err.retry_after) from err
    try:
        products = shopping.search(db, user, query.strip(), country)
    except LimitReached as err:
        raise too_many(err.message, err.retry_after) from err
    except shopping.ShoppingError as err:
        raise _shopping_error(err) from err

    pool = [p for p in products if p.local] if local_only else products
    groups = shopping.group_products(pool)  # one slot per product, however many shops list it
    scored = matching.best(jpeg, [g[0].image for g in groups], (description or "").strip() or None)
    scored = shopping.named_first(scored, [g[0].title for g in groups], names or [])
    matches = []
    for n, s in enumerate(scored[:TOP], start=1):
        product, shops = groups[s.index][0], shopping.shops_for(groups[s.index])
        matches.append(ShoppingMatch(**shops[0].model_dump(), shops=shops, title=product.title,
                                     image=product.image, currency=CURRENCY[country], rank=n,
                                     **s.model_dump(exclude={"index"})))
    return ShoppingResult(matches=matches, found=len(products), local=sum(p.local for p in products),
                          compared=len(scored), skipped=len(groups) - len(scored),
                          weak=bool(matches) and max(m.photo_score for m in matches) < settings.visual_auto_below)


@router.post("/link")
def shopping_link(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    query: Query,
    country: Annotated[Country, Form()],
    product_id: Annotated[str, Form(pattern=r"^\d{1,30}$")],
    source: Annotated[str | None, Form(max_length=120, description="The shop's name, as listed")] = None,
) -> ShopLink:
    """The shop's own page for a result of a recent search (Google lists its own page; the
    shop's costs one more paid search, so it's looked up only when the user opens it)."""
    try:
        url = shopping.shop_link(db, user, query.strip(), country, product_id, source)
    except KeyError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That result has expired. Select the item again.") from err
    except LimitReached as err:
        raise too_many(err.message, err.retry_after) from err
    except shopping.ShoppingError as err:
        raise _shopping_error(err) from err
    if url is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Google doesn't list a shop link for this one")
    return ShopLink(url=url)



@router.post("/visual")
def visual_matches(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    image: Annotated[UploadFile, File(description="The screenshot that was identified")],
    country: Annotated[Country, Form()],
) -> VisualResult:
    """Search Google Lens with the screenshot itself (a paid search, once per screenshot; then
    cached) and return the TOP shops it finds, in Lens's order. Sends the screenshot to
    SerpApi and Google. Names, links and prices are Google's listing; nothing is made up."""
    try:
        jpeg = prepare_image(image.file.read(MAX_UPLOAD_BYTES + 1))
    except InvalidImage as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err
    try:
        matching.limit.check(user.id)
    except TooManyRequests as err:
        raise too_many("Too many comparisons. Wait a minute.", err.retry_after) from err
    try:
        found, left_out = visual.search(db, user, jpeg, country)
    except LimitReached as err:
        raise too_many(err.message, err.retry_after) from err
    except shopping.ShoppingError as err:
        raise _shopping_error(err) from err
    matches = [VisualResultMatch(**m.model_dump(), currency=CURRENCY[country], rank=n)
               for n, m in enumerate(found[:TOP], start=1)]
    return VisualResult(matches=matches, found=len(found), left_out=left_out)
