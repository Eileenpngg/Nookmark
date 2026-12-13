from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.fetch import fetch_details
from app.links import InvalidLink, parse_link
from app.models import Category, Item
from app.schemas import ItemCreate, ItemRead, ItemUpdate

router = APIRouter(prefix="/items", tags=["items"])

DB = Annotated[Session, Depends(get_db)]


def get_item_or_404(item_id: int, db: Session) -> Item:
    item = db.get(Item, item_id)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Item not found")
    return item


@router.post("", status_code=status.HTTP_201_CREATED)
def create_item(body: ItemCreate, db: DB) -> ItemRead:
    """Save a pasted TikTok or Instagram link. Anything else is rejected with 422."""
    try:
        link = parse_link(str(body.url))
    except InvalidLink as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err

    # Best effort: if the page can't be read, the item is still saved.
    details = fetch_details(link)
    caption = details.caption if details else None
    thumbnail = details.thumbnail_url if details else None
    if thumbnail and (not thumbnail.startswith("https://") or len(thumbnail) > 2048):
        thumbnail = None

    item = Item(
        url=link.url,
        platform=link.platform,
        # A title the user typed wins over the fetched caption.
        title=body.title or (caption[:300] if caption else None),
        thumbnail_url=thumbnail,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return ItemRead.model_validate(item)


@router.get("")
def list_items(db: DB, category: Category | None = None) -> list[ItemRead]:
    """All items, newest first. Optional filter by category."""
    query = select(Item).order_by(Item.created_at.desc(), Item.id.desc())
    if category is not None:
        query = query.where(Item.category == category)
    return [ItemRead.model_validate(i) for i in db.scalars(query)]


@router.get("/export", status_code=status.HTTP_501_NOT_IMPLEMENTED)
def export_items() -> None:
    """Excel export, grouped by category with totals. Not built yet."""
    raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "Excel export not built yet")


@router.get("/{item_id}")
def get_item(item_id: int, db: DB) -> ItemRead:
    return ItemRead.model_validate(get_item_or_404(item_id, db))


@router.patch("/{item_id}")
def update_item(item_id: int, body: ItemUpdate, db: DB) -> ItemRead:
    """Change only the fields that were sent (e.g. just the price)."""
    item = get_item_or_404(item_id, db)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(item, field, value)
    db.commit()
    db.refresh(item)
    return ItemRead.model_validate(item)


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_item(item_id: int, db: DB) -> Response:
    db.delete(get_item_or_404(item_id, db))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
