"""Request and response shapes. The API only accepts and returns these, never raw DB rows."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

from app.models import Category

Price = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]


class ItemCreate(BaseModel):
    url: Annotated[HttpUrl, Field(max_length=2048)]
    # Optional: the user can type a title if details can't be fetched.
    title: Annotated[str | None, Field(max_length=300)] = None


class ItemUpdate(BaseModel):
    """Every field optional: only the fields sent are changed."""

    title: Annotated[str | None, Field(max_length=300)] = None
    category: Category | None = None
    item_name: Annotated[str | None, Field(max_length=200)] = None
    price: Price | None = None


class ItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    url: str
    platform: str | None
    title: str | None
    thumbnail_url: str | None
    category: Category | None
    item_name: str | None
    price: Decimal | None
    created_at: datetime
