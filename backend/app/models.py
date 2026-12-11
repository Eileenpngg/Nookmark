from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import DateTime, Enum, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Category(StrEnum):
    furniture = "furniture"
    layout = "layout"
    decor = "decor"


class Item(Base):
    """One saved reel link and what we know about it."""

    __tablename__ = "items"

    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(String(2048))
    # Filled in by later steps (platform detection, oEmbed fetch, LLM).
    platform: Mapped[str | None] = mapped_column(String(20))
    title: Mapped[str | None] = mapped_column(String(300))
    thumbnail_url: Mapped[str | None] = mapped_column(String(2048))
    category: Mapped[Category | None] = mapped_column(Enum(Category, native_enum=False))
    item_name: Mapped[str | None] = mapped_column(String(200))
    # Numeric, not float: money must not pick up rounding errors.
    price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
