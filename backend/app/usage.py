"""Keep the vision model bill under control.

- Cache: the same screenshot with the same model settings is answered from the database.
  Cached answers are free, so they don't count towards any limit.
- Limits per user: a few calls a minute, and a cap per rolling 24 hours.
- A cap for everyone together per 24 hours, so many users (or many stolen tokens) can't run
  up the bill either.
- Reserve, then count: a call is recorded *before* the limits are checked, and taken back if
  it's over. Two requests arriving at the same moment can at worst both be refused; they can
  never both slip past the limit.
- A call that fails at the model gives its place back, because it wasn't charged.
"""

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import IdentifyCache, IdentifyCall, User
from app.vision import Identification, settings_hash

MINUTE = timedelta(minutes=1)
DAY = timedelta(hours=24)


def now() -> datetime:
    return datetime.now(UTC)


@dataclass
class LimitReached(Exception):
    message: str
    retry_after: int  # seconds


# --- Cache -------------------------------------------------------------------------------

def cache_key(jpeg: bytes) -> str:
    return hashlib.sha256(jpeg).hexdigest()[:48] + "-" + settings_hash()


def cached_answer(db: Session, key: str) -> Identification | None:
    row = db.get(IdentifyCache, key)
    return Identification.model_validate_json(row.result) if row else None


def store_answer(db: Session, key: str, answer: Identification) -> None:
    db.merge(IdentifyCache(key=key, result=answer.model_dump_json()))
    db.commit()


# --- Limits ------------------------------------------------------------------------------

def _aware(moment: datetime) -> datetime:
    # SQLite gives datetimes back without a time zone; they were stored as UTC.
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def check_limit(db: Session, user_id: int | None, window: timedelta, limit: int, message: str,
                model=IdentifyCall) -> None:
    """Raise LimitReached if `model` (a table of calls with user_id and created_at) has more
    than `limit` rows in the last `window`, for one user or (user_id None) for everyone."""
    since = now() - window
    query = select(func.count(), func.min(model.created_at)).where(model.created_at > since)
    if user_id is not None:
        query = query.where(model.user_id == user_id)
    count, oldest = db.execute(query).one()
    if count > limit:  # > not >=: the count includes the call being reserved
        wait = (_aware(oldest) + window - now()).total_seconds()
        raise LimitReached(message, max(1, int(wait) + 1))


def reserve_call(db: Session, user: User) -> IdentifyCall:
    """Record a model call, or raise LimitReached (and record nothing) if it's over a limit."""
    call = IdentifyCall(user_id=user.id, created_at=now())
    db.add(call)
    db.commit()
    try:
        check_limit(db, user.id, MINUTE, settings.identify_per_minute,
               f"You can identify {settings.identify_per_minute} items a minute. Wait a moment.")
        check_limit(db, user.id, DAY, settings.identify_per_day,
               f"You've reached today's limit of {settings.identify_per_day} identifications.")
        check_limit(db, None, DAY, settings.identify_all_users_per_day,
               "Nookmark has reached its daily limit. Try again later.")
    except LimitReached:
        release_call(db, call)
        raise
    return call


def release_call(db: Session, call: IdentifyCall) -> None:
    """Give the place back: the call didn't happen or wasn't charged."""
    db.delete(call)
    db.commit()
