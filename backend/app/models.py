from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, LargeBinary, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.enums import Country, ProductType


def _now() -> datetime:
    return datetime.now(UTC)


class User(Base):
    """An account. Signs in with email and password (see app.auth)."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)  # stored lower-case
    # Argon2id hash. Empty for accounts that will sign in another way (e.g. Google, later).
    password_hash: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuthSession(Base):
    """One signed-in browser, extension or script. Logging out deletes the row."""

    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    # Only a hash of the session token is stored, so a copy of the database can't be used
    # to sign in.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    client: Mapped[str] = mapped_column(String(20))  # web, extension or script
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LoginFailure(Base):
    """A wrong password, kept for a while to slow down guessing (see app.auth)."""

    __tablename__ = "login_failures"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), index=True)
    ip: Mapped[str] = mapped_column(String(45), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class Board(Base):
    """A vision board: a named collection of items, e.g. "Kitchen Renovation"."""

    __tablename__ = "boards"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    # Changes when the board or any item on it changes ("last updated" on the board card).
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Item(Base):
    """One saved item: what it is, where it was seen, and (once chosen) where to buy it."""

    __tablename__ = "items"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Whose item it is. Empty only for items saved before accounts existed (see app.users).
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    # Which board it's on. Empty = not on a board yet.
    board_id: Mapped[int | None] = mapped_column(ForeignKey("boards.id"), index=True)

    # Where the item was seen (the reel's page). Optional.
    url: Mapped[str | None] = mapped_column(String(2048))
    platform: Mapped[str | None] = mapped_column(String(20))
    title: Mapped[str | None] = mapped_column(String(300))
    # Only on items saved by the first version, from a pasted link. Nothing writes it now.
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

    # The cleaned screenshot. Private: used to identify the item and for accuracy tests.
    # Deferred: only loaded when asked for, so lists stay fast.
    image: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    has_image: Mapped[bool] = mapped_column(Boolean, default=False)
    # The shop's product photo, shown on boards. Downloaded safely (app.safe_fetch) and
    # re-encoded by us, never linked straight from the shop.
    photo: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    has_photo: Mapped[bool] = mapped_column(Boolean, default=False)
    photo_source_url: Mapped[str | None] = mapped_column(String(2048))

    # How the product was found, for accuracy stats: "ranked" = picked from Nookmark's top
    # text-search matches, "edited" = the same but with search words the user changed (so not a
    # hit for the model), "visual" = from its visual-search (Google Lens) matches (match_rank
    # says which, 1 = best), "manual" = the user found it themselves.
    match_step: Mapped[str | None] = mapped_column(String(10))
    match_rank: Mapped[int | None]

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


class ShoppingCall(Base):
    """One paid SerpApi search (results or a shop link), for the limits in app.shopping."""

    __tablename__ = "shopping_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class VisualCall(Base):
    """One visual search (Google Lens by screenshot), for its own daily caps in app.visual.
    Each one is also a ShoppingCall, since it uses the same SerpApi searches."""

    __tablename__ = "visual_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class ShoppingCache(Base):
    """Google Shopping results for one search (country + query), so a repeat costs nothing."""

    __tablename__ = "shopping_cache"

    key: Mapped[str] = mapped_column(String(300), primary_key=True)
    results: Mapped[str] = mapped_column(Text)  # JSON list of app.shopping.Product
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ShoppingLink(Base):
    """A product's own shop link, looked up once (it costs a search) and then reused."""

    __tablename__ = "shopping_links"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)  # country:product_id[:hash of the shop's name]
    url: Mapped[str] = mapped_column(String(2048))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
