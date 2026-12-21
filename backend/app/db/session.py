"""SQLAlchemy engine and session factory.

This module owns the connection to PostgreSQL. Nothing outside app/db should
construct an Engine or Session directly - route handlers and services obtain
a session through the `get_db` dependency in app/api/deps.py instead, so the
persistence layer stays swappable and testable in isolation.
"""

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

settings = get_settings()

engine = create_engine(settings.database_url, pool_pre_ping=True, future=True)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
