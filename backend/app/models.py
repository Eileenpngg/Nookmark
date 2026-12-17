from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, LargeBinary, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.enums import Country, ProductType


def _now() -> datetime:
    return datetime.now(UTC)


class User(Base):
    """Someone who can use the API. They prove who they are with a secret access token."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    # Only a hash of the token is stored, so a copy of the database can't be used to log in.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Item(Base):
    """One saved item: what it is, where it was seen, and (once chosen) where to buy it."""

    __tablename__ = "items"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Whose item it is. Empty only for items saved before accounts existed (see app.users).
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)

    # Where the item was seen (the reel's page). Optional.
    url: Mapped[str | None] = mapped_column(String(2048))
    platform: Mapped[str | None] = mapped_column(String(20))
    title: Mapped[str | None] = mapped_column(String(300))
    thumbnail_url: Mapped[str | None] = mapped_column(String(2048))

    # What it is (from the vision model, editable by the user).
    item_name: Mapped[str | None] = mapped_column(String(200))
    product_type: Mapped[ProductType | None] = mapped_column(Enum(ProductType, native_enum=False))
    colour: Mapped[str | None] = mapped_column(String(80))
    material: Mapped[str | None] = mapped_column(String(80))
    style: Mapped[str | None] = mapped_column(String(80))
    brand: Mapped[str | None] = mapped_column(String(60))
    search_phrase: Mapped[str | None] = mapped_column(String(80))

    # Where to buy it. Price and link come from a real shop listing or the user, never the AI.
    country: Mapped[Country | None] = mapped_column(Enum(Country, native_enum=False))
    currency: Mapped[str | None] = mapped_column(String(3))
    # Numeric, not float: money must not pick up rounding errors.
    price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    shop_url: Mapped[str | None] = mapped_column(String(2048))

    # The cleaned screenshot. Deferred: only loaded when asked for, so lists stay fast.
    image: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    has_image: Mapped[bool] = mapped_column(Boolean, default=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class IdentifyCall(Base):
    """One paid vision model call, used to enforce the limits in app.usage."""

    __tablename__ = "identify_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class IdentifyCache(Base):
    """A model answer, keyed by screenshot hash + model settings, so a repeat costs nothing."""

    __tablename__ = "identify_cache"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    result: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
