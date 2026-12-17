from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import (
    AuthError, CurrentSession, CurrentUser, check_origin, clear_session_cookie, create_account,
    log_in, set_session_cookie, start_session,
)
from app.db import get_db

router = APIRouter(prefix="/auth", tags=["auth"])

DB = Annotated[Session, Depends(get_db)]


class Credentials(BaseModel):
    # Lengths are checked properly in app.auth; these caps just stop huge bodies.
    email: str = Field(max_length=320)
    password: str = Field(max_length=1000)
    remember: bool = True  # web only: stay signed in after the browser closes


class LogIn(Credentials):
    # The web app gets a cookie. The extension gets a token in the reply to send itself.
    client: Literal["web", "extension"] = "web"


class Account(BaseModel):
    email: str
    token: str | None = None  # only for client="extension"


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/signup", status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(check_origin)])
def sign_up(body: Credentials, response: Response, db: DB) -> Account:
    """Create an account and sign in (web app)."""
    try:
        user = create_account(db, body.email, body.password)
    except AuthError as err:
        code = (status.HTTP_409_CONFLICT if "already exists" in str(err)
                else status.HTTP_422_UNPROCESSABLE_CONTENT)
        raise HTTPException(code, str(err)) from err
    token = start_session(db, user, "web" if body.remember else "web-short")
    set_session_cookie(response, token, body.remember)
    return Account(email=user.email)


@router.post("/login", dependencies=[Depends(check_origin)])
def login(body: LogIn, request: Request, response: Response, db: DB) -> Account:
    """Sign in. Wrong email and wrong password get the same 401."""
    user = log_in(db, body.email, body.password, client_ip(request))
    if body.client == "extension":
        return Account(email=user.email, token=start_session(db, user, "extension"))
    token = start_session(db, user, "web" if body.remember else "web-short")
    set_session_cookie(response, token, body.remember)
    return Account(email=user.email)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(session: CurrentSession, db: DB) -> Response:
    """End this session on the server (the token stops working), and clear the cookie."""
    db.delete(session)
    db.commit()
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_session_cookie(response)
    return response


@router.get("/me")
def me(user: CurrentUser) -> Account:
    """Who is signed in. The web app calls this on load."""
    return Account(email=user.email)
