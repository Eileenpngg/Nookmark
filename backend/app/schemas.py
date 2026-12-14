"""Request and response shapes. The API only accepts and returns these, never raw DB rows."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, HttpUrl

from app.enums import Country, ProductType

Price = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]


def _https_only(url: HttpUrl) -> HttpUrl:
    if url.scheme != "https":
        raise ValueError("link must start with https://")
    return url


ShopUrl = Annotated[HttpUrl, Field(max_length=2048), AfterValidator(_https_only)]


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
    has_image: bool
    created_at: datetime
