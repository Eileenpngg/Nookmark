from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.db import get_db
from app.enums import CURRENCY, Country, ProductType
from app.export import build_workbook
from app.fetch import fetch_details
from app.images import MAX_UPLOAD_BYTES, InvalidImage, prepare_image
from app.links import InvalidLink, parse_link
from app.matching import TOP
from app.models import Item, User
from app.routers.boards import get_board_or_404, touch
from app.safe_fetch import PhotoRefused, fetch_photo
from app.schemas import ItemCreate, ItemRead, ItemUpdate, MatchStep, PhotoLink
from app.vision import Identification

router = APIRouter(prefix="/items", tags=["items"])

DB = Annotated[Session, Depends(get_db)]


def get_item_or_404(item_id: int, user: User, db: Session) -> Item:
    # Someone else's item gets the same 404 as a missing one, so ids can't be probed.
    item = db.get(Item, item_id)
    if item is None or item.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Item not found")
    return item


@router.post("", status_code=status.HTTP_201_CREATED)
def create_item(body: ItemCreate, user: CurrentUser, db: DB) -> ItemRead:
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
        user_id=user.id,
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


@router.post("/screenshot", status_code=status.HTTP_201_CREATED)
def create_item_from_screenshot(
    db: DB,
    user: CurrentUser,
    image: Annotated[UploadFile, File(description="The screenshot that was identified")],
    country: Annotated[Country, Form()],
    identification: Annotated[str, Form(description="JSON returned by POST /identify")],
    source_url: Annotated[str | None, Form(max_length=2048)] = None,
    board_id: Annotated[int | None, Form()] = None,
    # From the shop's product page the user picked (read by the extension, never the AI).
    title: Annotated[str | None, Form()] = None,
    price: Annotated[str | None, Form()] = None,
    currency: Annotated[str | None, Form()] = None,
    shop_url: Annotated[str | None, Form()] = None,
    # How the user found this product: picked from Nookmark's top matches, or on their own.
    match_step: Annotated[MatchStep | None, Form()] = None,
    match_rank: Annotated[int | None, Form(ge=1, le=TOP)] = None,
) -> ItemRead:
    """Save a product: the screenshot it was identified from (kept private) and, normally, the
    shop product page the user chose for it. Optionally onto one of their boards."""
    if board_id is not None:
        get_board_or_404(board_id, user, db)
    if (match_step in ("ranked", "edited", "visual")) != (match_rank is not None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "match_rank goes with match_step 'ranked', 'edited' or 'visual', and only with them")
    sent = {k: v for k, v in {"title": title, "price": price, "currency": currency,
                              "shop_url": shop_url}.items() if v not in (None, "")}
    try:
        shop = ItemUpdate.model_validate(sent)  # same checks as editing an item
    except ValidationError as err:
        field = err.errors()[0]["loc"][0]
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Invalid {field}") from err
    try:
        details = Identification.model_validate_json(identification)
    except ValidationError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid identification") from err
    try:
        jpeg = prepare_image(image.file.read(MAX_UPLOAD_BYTES + 1))
    except InvalidImage as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err

    # Keep the page link only if it's a normal web address; note the platform if we know it.
    url = source_url if source_url and source_url.startswith(("https://", "http://")) else None
    platform = None
    if url:
        try:
            platform = parse_link(url).platform
        except InvalidLink:
            pass

    item = Item(
        user_id=user.id, board_id=board_id, url=url, platform=platform,
        item_name=details.item_name, product_type=details.product_type,
        colour=details.colour, material=details.material, style=details.style,
        brand=details.brand, search_phrase=details.search_phrases[0],
        country=country, currency=shop.currency or CURRENCY[country],
        title=shop.title, price=shop.price,
        shop_url=str(shop.shop_url) if shop.shop_url else None,
        image=jpeg, has_image=True,
        match_step=match_step, match_rank=match_rank,
    )
    db.add(item)
    touch(db, board_id)
    db.commit()
    db.refresh(item)
    return ItemRead.model_validate(item)


@router.get("")
def list_items(
    user: CurrentUser, db: DB, product_type: ProductType | None = None,
    board_id: int | None = None, unsorted: bool = False,
) -> list[ItemRead]:
    """Your items, newest first. Filters: product type, one board, or (unsorted) no board."""
    query = select(Item).where(Item.user_id == user.id).order_by(Item.created_at.desc(), Item.id.desc())
    if product_type is not None:
        query = query.where(Item.product_type == product_type)
    if board_id is not None:
        query = query.where(Item.board_id == get_board_or_404(board_id, user, db).id)
    elif unsorted:
        query = query.where(Item.board_id.is_(None))
    return [ItemRead.model_validate(i) for i in db.scalars(query)]


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/export", response_class=Response,
            responses={200: {"content": {XLSX: {}}, "description": "Excel file"}})
def export_items(user: CurrentUser, db: DB) -> Response:
    """Your items as an Excel file, grouped by product type, with totals per currency."""
    items = db.scalars(select(Item).where(Item.user_id == user.id).order_by(Item.id))
    filename = f"nookmark-{date.today().isoformat()}.xlsx"
    return Response(build_workbook(items), media_type=XLSX, headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Content-Type-Options": "nosniff",
    })


@router.get("/{item_id}")
def get_item(item_id: int, user: CurrentUser, db: DB) -> ItemRead:
    return ItemRead.model_validate(get_item_or_404(item_id, user, db))


@router.get("/{item_id}/image", response_class=Response)
def get_item_image(item_id: int, user: CurrentUser, db: DB) -> Response:
    """The cleaned screenshot (always a JPEG we re-encoded ourselves)."""
    return _jpeg(item_id, user, db, Item.image)


@router.get("/{item_id}/photo", response_class=Response)
def get_item_photo(item_id: int, user: CurrentUser, db: DB) -> Response:
    """The shop's product photo (re-encoded by us, never served straight from the shop)."""
    return _jpeg(item_id, user, db, Item.photo)


def _jpeg(item_id: int, user: User, db: Session, column) -> Response:
    data = db.scalar(select(column).where(Item.id == item_id, Item.user_id == user.id))
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Image not found")
    return Response(data, media_type="image/jpeg", headers={
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, max-age=3600",  # only this browser may keep a copy
    })


@router.post("/{item_id}/photo")
def set_item_photo(item_id: int, body: PhotoLink, user: CurrentUser, db: DB) -> ItemRead:
    """Download the product photo from the shop page's image link (shop image servers only)."""
    item = get_item_or_404(item_id, user, db)
    try:
        jpeg = fetch_photo(body.url)
    except PhotoRefused as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err
    item.photo, item.has_photo, item.photo_source_url = jpeg, True, body.url
    touch(db, item.board_id)
    db.commit()
    db.refresh(item)
    return ItemRead.model_validate(item)


@router.patch("/{item_id}")
def update_item(item_id: int, body: ItemUpdate, user: CurrentUser, db: DB) -> ItemRead:
    """Change only the fields that were sent (e.g. just the price)."""
    item = get_item_or_404(item_id, user, db)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("shop_url") is not None:
        changes["shop_url"] = str(changes["shop_url"])
    if changes.get("board_id") is not None:
        get_board_or_404(changes["board_id"], user, db)  # only onto your own boards
    old_board = item.board_id
    for field, value in changes.items():
        setattr(item, field, value)
    touch(db, old_board, item.board_id)
    db.commit()
    db.refresh(item)
    return ItemRead.model_validate(item)


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_item(item_id: int, user: CurrentUser, db: DB) -> Response:
    item = get_item_or_404(item_id, user, db)
    touch(db, item.board_id)
    db.delete(item)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
