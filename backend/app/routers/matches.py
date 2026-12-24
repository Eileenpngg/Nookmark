from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from pydantic import TypeAdapter, ValidationError

from app import matching
from app.auth import CurrentUser
from app.images import MAX_UPLOAD_BYTES, InvalidImage, prepare_image
from app.matching import MAX_CANDIDATES, MAX_DESCRIPTION, Candidate, MatchResult, TooManyRequests

router = APIRouter(tags=["matches"])

CANDIDATES = TypeAdapter(list[Candidate])


@router.post("/matches")
def rank_matches(
    user: CurrentUser,
    image: Annotated[UploadFile, File(description="The screenshot that was identified")],
    candidates: Annotated[str, Form(description=f"JSON list of up to {MAX_CANDIDATES} search results")],
    description: Annotated[str | None, Form(
        max_length=MAX_DESCRIPTION, description="What was identified, e.g. 'cream ceramic vase'")] = None,
) -> MatchResult:
    """The search results (read from a shop's search page) whose photo looks most like the
    screenshot, and like the description if one is sent, best first. Names, prices and links
    are returned exactly as they were sent."""
    try:
        results = CANDIDATES.validate_json(candidates)
    except ValidationError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid search results") from err
    if not results:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No search results to compare")
    if len(results) > MAX_CANDIDATES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            f"At most {MAX_CANDIDATES} search results at a time")
    try:
        jpeg = prepare_image(image.file.read(MAX_UPLOAD_BYTES + 1))
    except InvalidImage as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from err
    try:
        matching.limit.check(user.id)
    except TooManyRequests as err:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many comparisons. Wait a minute.",
                            headers={"Retry-After": str(err.retry_after)}) from err
    return matching.rank(jpeg, results, (description or "").strip() or None)
