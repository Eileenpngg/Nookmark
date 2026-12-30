"""Request and response shapes. The API only accepts and returns these, never raw DB rows."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, HttpUrl, StringConstraints

from app.enums import Country, ProductType

# How a saved product was found (see Item.match_step).
# "ranked" = a text-search match, "edited" = one found with search words the user changed,
# "visual" = a visual-search (Google Lens) match, "manual".
MatchStep = Literal["ranked", "edited", "visual", "manual"]

Price = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]


def _https_only(url: HttpUrl) -> HttpUrl:
    if url.scheme != "https":
        raise ValueError("link must start with https://")
    return url


ShopUrl = Annotated[HttpUrl, Field(max_length=2048), AfterValidator(_https_only)]


BoardName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
BoardDescription = Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=300)]


class BoardCreate(BaseModel):
    name: BoardName
    description: BoardDescription = None


class BoardUpdate(BaseModel):
    """Only the fields sent are changed. An empty description clears it."""

    name: BoardName | None = None
    description: BoardDescription = None


class BoardRead(BaseModel):
    id: int
    name: str
    description: str | None
    item_count: int
    # Up to 4 items with a shop photo, for the board's cover collage, newest first.
    cover_item_ids: list[int]
    created_at: datetime
    updated_at: datetime


class PhotoLink(BaseModel):
    url: Annotated[str, Field(max_length=2048)]


class ItemCreate(BaseModel):
    url: Annotated[HttpUrl, Field(max_length=2048)]
    # Optional: the user can type a title if details can't be fetched.
    title: Annotated[str | None, Field(max_length=300)] = None


class ItemUpdate(BaseModel):
    """Every field optional: only the fields sent are changed."""

    title: Annotated[str | None, Field(max_length=300)] = None
    item_name: Annotated[str | None, Field(max_length=200)] = None
    product_type: ProductType | None = None
    brand: Annotated[str | None, Field(max_length=60)] = None
    price: Price | None = None
    # ISO code like "SGD". Usually set by country, but a shop page may use another (e.g. USD).
    currency: Annotated[str | None, Field(pattern=r"^[A-Z]{3}$")] = None
    shop_url: ShopUrl | None = None
    board_id: int | None = None  # move to another board (yours), or null for no board


class ItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    url: str | None
    platform: str | None
    title: str | None
    thumbnail_url: str | None
    item_name: str | None
    product_type: ProductType | None
    colour: str | None
    material: str | None
    style: str | None
    brand: str | None
    search_phrase: str | None
    country: Country | None
    currency: str | None
    price: Decimal | None
    shop_url: str | None
    has_image: bool  # the screenshot (private)
    has_photo: bool  # the shop's product photo
    board_id: int | None
    match_step: MatchStep | None
    match_rank: int | None
    created_at: datetime
