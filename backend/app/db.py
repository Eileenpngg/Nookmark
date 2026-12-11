from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings

url = make_url(settings.database_url)
engine_args: dict = {}
if url.get_backend_name() == "sqlite":
    # FastAPI may use a session from a different thread than the one that made it.
    engine_args["connect_args"] = {"check_same_thread": False}
    if url.database in (None, "", ":memory:"):
        # In-memory DB (tests): every connection would get its own empty DB,
        # so share one connection.
        engine_args["poolclass"] = StaticPool
    else:
        Path(url.database).parent.mkdir(parents=True, exist_ok=True)

engine = create_engine(url, **engine_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    """Parent class for all database models (added in later phases)."""


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one DB session per request, always closed."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
