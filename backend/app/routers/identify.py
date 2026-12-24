from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.db import get_db
from app.images import MAX_UPLOAD_BYTES, InvalidImage, prepare_image
from app.search_links import Country, build_search_links
from app.usage import LimitReached, cache_key, cached_answer, release_call, reserve_call, store_answer
from app.vision import Identification, RateLimited, VisionError, identify

router = APIRouter(tags=["identify"])


class SearchLink(BaseModel):
    shop: str
    url: str


class IdentifyResult(BaseModel):
    identification: Identification
    search_links: list[SearchLink]


def too_many(message: str, retry_after: int) -> HTTPException:
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, message,
                         headers={"Retry-After": str(retry_after)})


@router.post("/identify")
def identify_item(
    user: CurrentUser,  # each model call costs money: signed-in users only
    db: Annotated[Session, Depends(get_db)],
    image: Annotated[UploadFile, File(description="Screenshot: PNG, JPEG or WebP, max 5 MB")],
    country: Annotated[Country, Form()],
) -> IdentifyResult:
    """Identify the product in a screenshot and return shop search links for it."""
    # Read at most one byte past the limit, so a huge upload can't fill memory.
    data = image.file.read(MAX_UPLOAD_BYTES + 1)
    try:
        jpeg = prepare_image(data)
    except InvalidImage as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err

    key = cache_key(jpeg)
    result = cached_answer(db, key)
    if result is None:
        try:
            call = reserve_call(db, user)
        except LimitReached as err:
            raise too_many(err.message, err.retry_after) from err
        try:
            result = identify(jpeg)
        except RateLimited as err:
            release_call(db, call)
            raise too_many(str(err), err.retry_after) from err
        except VisionError as err:
            release_call(db, call)
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(err)) from err
        store_answer(db, key, result)

    return IdentifyResult(
        identification=result,
        # The shop searches use the item's name ("ceramic vase"), not the detailed first phrase
        # ("cream ceramic vase with handles"): extra words make shops match the wrong thing
        # (handles → pails; IKEA SG had 1 result, a basket). Search broadly, then the photo
        # ranking picks the close ones. Seen Dec 2026.
        search_links=build_search_links(result.item_name, country),
    )
