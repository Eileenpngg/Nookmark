from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import models  # noqa: F401  (registers tables on Base before create_all)
from app.config import settings
from app.db import Base, engine, get_db
from app.routers import identify, items


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Create missing tables on startup. Swap for Alembic migrations before PostgreSQL.
    Base.metadata.create_all(engine)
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
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(items.router)
app.include_router(identify.router)


@app.get("/health", tags=["system"])
def health(db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
    """Liveness check that also confirms the database answers."""
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}
