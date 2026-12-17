"""Access tokens: every API call except /health must send `Authorization: Bearer <token>`.

- Tokens are 32 random bytes (256 bits), so they can't be guessed.
- Only a SHA-256 hash is stored. A slow hash (bcrypt) is for short human passwords that can be
  guessed; a 256-bit random token can't be, so a fast hash is enough and keeps every request quick.
- A missing, wrong or badly formed token always gets the same 401, so the reply gives nothing away.
"""

import hashlib
import secrets
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User

TOKEN_PREFIX = "nm_"  # makes a leaked token easy to recognise (e.g. by secret scanners)
MAX_TOKEN_LENGTH = 100

# auto_error=False: we send our own 401 instead of FastAPI's default reply.
bearer = HTTPBearer(auto_error=False)


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    token = credentials.credentials if credentials else ""
    user = None
    if token.startswith(TOKEN_PREFIX) and len(token) <= MAX_TOKEN_LENGTH:
        user = db.scalar(select(User).where(User.token_hash == hash_token(token)))
    if user is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Missing or invalid access token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUser = Annotated[User, Depends(current_user)]
