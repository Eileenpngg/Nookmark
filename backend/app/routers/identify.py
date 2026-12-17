from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel

from app.auth import current_user
from app.images import MAX_UPLOAD_BYTES, InvalidImage, prepare_image
from app.search_links import Country, build_search_links
from app.vision import Identification, RateLimited, VisionError, identify

# Each call costs money (a vision model call), so only signed-in users may make one.
router = APIRouter(tags=["identify"], dependencies=[Depends(current_user)])


class SearchLink(BaseModel):
    shop: str
    url: str


class IdentifyResult(BaseModel):
    identification: Identification
    search_links: list[SearchLink]


@router.post("/identify")
def identify_item(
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

    try:
        result = identify(jpeg)
    except RateLimited as err:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, str(err),
            headers={"Retry-After": str(err.retry_after)},
        ) from err
    except VisionError as err:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(err)) from err

    return IdentifyResult(
        identification=result,
        search_links=build_search_links(result.search_phrases[0], country),
    )
