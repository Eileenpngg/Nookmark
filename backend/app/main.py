from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import matching, model_calls, models  # noqa: F401  (registers tables on Base before create_all)
from app.config import settings
from app.db import create_tables, get_db
from app.routers import auth, boards, identify, items, matches, shopping


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    create_tables()
    model_calls.start_logging()
    matching.warm_up()
    yield


app = FastAPI(
    title="Nookmark API",
    description="Save dream-home reels, categorise them, export to Excel.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,  # the web app's session cookie
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(auth.router)
app.include_router(boards.router)
app.include_router(items.router)
app.include_router(identify.router)
app.include_router(matches.router)
app.include_router(shopping.router)


@app.get("/health", tags=["system"])
def health(db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
    """Liveness check that also confirms the database answers."""
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}
