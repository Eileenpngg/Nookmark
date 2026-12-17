from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import Engine, create_engine, inspect, text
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


def create_tables(bind: Engine = engine) -> None:
    """Create missing tables, and add columns that older databases don't have yet.

    create_all never changes a table that exists, so columns added later are added here.
    Swap for Alembic migrations before moving to PostgreSQL.
    """
    Base.metadata.create_all(bind)
    columns = {c["name"] for c in inspect(bind).get_columns("items")}
    if "user_id" not in columns:
        with bind.begin() as conn:
            conn.execute(text("ALTER TABLE items ADD COLUMN user_id INTEGER REFERENCES users (id)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_items_user_id ON items (user_id)"))


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one DB session per request, always closed."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
