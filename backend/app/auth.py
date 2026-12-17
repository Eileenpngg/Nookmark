"""Accounts, passwords and sessions.

How you prove who you are:
- Web app: an HttpOnly cookie set at log-in. Page scripts can't read it, so a script that
  got into the page couldn't steal it.
- Extension and scripts: `Authorization: Bearer <token>`, a token returned by log-in.
Both are session tokens: 32 random bytes, stored only as a SHA-256 hash, deleted at log-out.

Passwords are stored as Argon2id hashes: slow and memory-hungry on purpose, because people
pick guessable passwords. (Session tokens are random, so a fast hash is enough for them.)

Defences:
- Wrong email and wrong password give the same answer, in about the same time.
- Guessing is slowed: too many wrong passwords for an email or from one address -> 429.
- Cross-site requests: a request that is signed in by cookie and changes something must come
  from the web app's own address (Origin header), so another site can't act for you.
"""

import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import AuthSession, LoginFailure, User

COOKIE = "nookmark_session"
TOKEN_PREFIX = "nm_"  # makes a leaked token easy to recognise (e.g. by secret scanners)
MAX_TOKEN_LENGTH = 100
SESSION_DAYS = {"web": 30, "web-short": 1, "extension": 30, "script": 30}

PASSWORD_MIN, PASSWORD_MAX = 8, 128
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Wrong passwords allowed per window before log-in is refused for a while.
FAILURE_WINDOW = timedelta(minutes=15)
MAX_FAILURES_PER_EMAIL_AND_IP = 5
MAX_FAILURES_PER_IP = 20  # one address trying many emails
MAX_FAILURES_PER_EMAIL = 20  # many addresses trying one email

hasher = PasswordHasher()  # Argon2id, RFC 9106 recommended settings
# Checked against when the email doesn't exist, so that case takes as long as a wrong password.
DUMMY_HASH = hasher.hash("not-a-real-password")

bearer = HTTPBearer(auto_error=False)  # we send our own 401


class AuthError(ValueError):
    """Bad sign-up or log-in input. The message is safe to show."""


def now() -> datetime:
    return datetime.now(UTC)


def _aware(moment: datetime) -> datetime:
    # SQLite gives datetimes back without a time zone; they were stored as UTC.
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


# --- Passwords and emails ------------------------------------------------------------------

def normalise_email(email: str) -> str:
    email = email.strip().lower()
    if len(email) > 254 or not EMAIL_RE.match(email):
        raise AuthError("Enter a valid email address")
    return email


def check_password_rules(password: str) -> None:
    # Length only, no "one symbol and one digit" rules (NIST SP 800-63B): long beats clever.
    if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise AuthError(f"Password must be {PASSWORD_MIN} to {PASSWORD_MAX} characters")


def hash_password(password: str) -> str:
    return hasher.hash(password)


def password_matches(user: User | None, password: str) -> bool:
    stored = user.password_hash if user and user.password_hash else DUMMY_HASH
    try:
        hasher.verify(stored, password)
    except (VerificationError, InvalidHashError):
        return False
    return user is not None and user.password_hash is not None


def create_account(db: Session, email: str, password: str) -> User:
    email = normalise_email(email)
    check_password_rules(password)
    if db.scalar(select(User).where(User.email == email)):
        raise AuthError("An account with this email already exists")
    user = User(email=email, password_hash=hash_password(password))
    db.add(user)
    db.commit()
    return user


# --- Guessing limits -----------------------------------------------------------------------

def check_not_locked(db: Session, email: str, ip: str) -> None:
    since = now() - FAILURE_WINDOW
    recent = select(func.count()).select_from(LoginFailure).where(LoginFailure.created_at > since)
    counts = [
        (db.scalar(recent.where(LoginFailure.email == email, LoginFailure.ip == ip)),
         MAX_FAILURES_PER_EMAIL_AND_IP),
        (db.scalar(recent.where(LoginFailure.ip == ip)), MAX_FAILURES_PER_IP),
        (db.scalar(recent.where(LoginFailure.email == email)), MAX_FAILURES_PER_EMAIL),
    ]
    if any(count >= limit for count, limit in counts):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many wrong passwords. Try again in 15 minutes.",
            headers={"Retry-After": str(int(FAILURE_WINDOW.total_seconds()))},
        )


def record_failure(db: Session, email: str, ip: str) -> None:
    db.add(LoginFailure(email=email, ip=ip, created_at=now()))
    db.execute(delete(LoginFailure).where(LoginFailure.created_at < now() - timedelta(days=1)))
    db.commit()


def log_in(db: Session, email: str, password: str, ip: str) -> User:
    """Check the password, with guessing limits. Raises 401 or 429."""
    try:
        email = normalise_email(email)
    except AuthError:
        email = email.strip().lower()[:254]  # still counted and checked like any other
    check_not_locked(db, email, ip)
    user = db.scalar(select(User).where(User.email == email))
    if not password_matches(user, password[:PASSWORD_MAX]):
        record_failure(db, email, ip)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    if hasher.check_needs_rehash(user.password_hash):  # settings got stronger since
        user.password_hash = hash_password(password)
        db.commit()
    return user


# --- Sessions ------------------------------------------------------------------------------

def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db: Session, user: User, client: str) -> str:
    """Create a session and return its token. Only the hash is stored."""
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    kind = "web" if client == "web-short" else client
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id,
                                         AuthSession.expires_at < now()))
    db.add(AuthSession(user_id=user.id, token_hash=hash_token(token), client=kind,
                       created_at=now(), expires_at=now() + timedelta(days=SESSION_DAYS[client])))
    db.commit()
    return token


def set_session_cookie(response: Response, token: str, remember: bool) -> None:
    response.set_cookie(
        COOKIE, token,
        # Without max_age the browser forgets the cookie when it closes.
        max_age=SESSION_DAYS["web"] * 86400 if remember else None,
        httponly=True,  # page scripts can't read it
        secure=settings.cookie_secure,  # HTTPS only (browsers treat localhost as secure)
        samesite="lax",  # not sent with requests started by other sites
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/", httponly=True, secure=settings.cookie_secure,
                           samesite="lax")


UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def check_origin(request: Request) -> None:
    """Refuse requests sent by other websites in the user's browser (CSRF)."""
    origin = request.headers.get("origin")
    # The extension logs in from chrome-extension://<its id>. (Any extension with access to
    # the API could call it anyway, so allowing these adds no risk.)
    if origin is None or origin.startswith("chrome-extension://"):
        return
    if origin not in settings.cors_origin_list:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Request from an unknown site")


def current_session(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Annotated[Session, Depends(get_db)],
) -> AuthSession:
    if credentials:
        token = credentials.credentials
    else:
        token = request.cookies.get(COOKIE, "")
        # Cookies are sent automatically, so a cookie-signed change must come from our site.
        if token and request.method in UNSAFE_METHODS:
            if request.headers.get("origin") not in settings.cors_origin_list:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "Request from an unknown site")

    session = None
    if token.startswith(TOKEN_PREFIX) and len(token) <= MAX_TOKEN_LENGTH:
        session = db.scalar(select(AuthSession).where(AuthSession.token_hash == hash_token(token)))
    if session is None or _aware(session.expires_at) <= now():
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Please log in",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return session


CurrentSession = Annotated[AuthSession, Depends(current_session)]


def current_user(session: CurrentSession, db: Annotated[Session, Depends(get_db)]) -> User:
    return db.get(User, session.user_id)


CurrentUser = Annotated[User, Depends(current_user)]
