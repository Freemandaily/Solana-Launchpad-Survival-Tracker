"""SQLAlchemy engine / session setup.

Primary target: PostgreSQL (Supabase). For local dev without Postgres, set
DATABASE_URL=sqlite:///./survival.db in .env — SQLAlchemy uses the built-in
sqlite3 driver.
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

from .config import DATABASE_URL

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """Yield a SQLAlchemy session (use as a context manager or dependency)."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def create_all():
    """Create all tables defined on Base.metadata."""
    Base.metadata.create_all(bind=engine)


def ensure_schema():
    """Add columns that predate a running database (lightweight migration).

    create_all() only creates missing tables, never missing columns, so an
    already-populated database needs these ADD COLUMN statements.
    """
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    if "pools" not in inspector.get_table_names():
        return
    cols = {c["name"] for c in inspector.get_columns("pools")}
    statements = []
    if "h24_transactions_1d" not in cols:
        statements.append("ALTER TABLE pools ADD COLUMN h24_transactions_1d INTEGER")
    for col in ("price_change_1h", "price_change_2h", "price_change_6h", "price_change_24h"):
        if col not in cols:
            statements.append(f"ALTER TABLE pools ADD COLUMN {col} DOUBLE PRECISION")
    with engine.begin() as conn:
        for stmt in statements:
            try:
                conn.execute(text(stmt))
            except Exception:
                pass
