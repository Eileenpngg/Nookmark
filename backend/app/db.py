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
    tables = inspect(bind).get_table_names()
    if "users" in tables and "token_hash" in {c["name"] for c in inspect(bind).get_columns("users")}:
        # Accounts from the access-token version (name + one token, no password). They can't
        # be turned into email + password accounts, so they are removed. Their items are kept
        # but unowned: `python -m app.users claim-unowned you@example.com` takes them back.
        with bind.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS identify_calls"))
            conn.execute(text("DROP TABLE users"))
            if "items" in tables:
                conn.execute(text("UPDATE items SET user_id = NULL"))
    Base.metadata.create_all(bind)
    columns = {c["name"] for c in inspect(bind).get_columns("items")}
    with bind.begin() as conn:
        for name, definition in ITEM_COLUMNS_ADDED_LATER:
            if name not in columns:
                conn.execute(text(f"ALTER TABLE items ADD COLUMN {name} {definition}"))
        for name in ("user_id", "board_id"):
            conn.execute(text(f"CREATE INDEX IF NOT EXISTS ix_items_{name} ON items ({name})"))


# Columns added to items after the first version, oldest first. Fixed strings, not user input.
ITEM_COLUMNS_ADDED_LATER = [
    ("user_id", "INTEGER REFERENCES users (id)"),
    ("board_id", "INTEGER REFERENCES boards (id)"),
    ("photo", "BLOB"),
    ("has_photo", "BOOLEAN NOT NULL DEFAULT 0"),
    ("photo_source_url", "VARCHAR(2048)"),
    ("match_step", "VARCHAR(10)"),
    ("match_rank", "INTEGER"),
]


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one DB session per request, always closed."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
