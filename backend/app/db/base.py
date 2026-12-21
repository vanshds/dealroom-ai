"""Declarative base for all ORM models.

Kept minimal and dependency-free (no model imports here) to avoid a
circular import: model modules import `Base` from this module, so this
module cannot import them back. Alembic's env.py instead imports
`app.models` (see app/models/__init__.py) to register every model's table
against `Base.metadata` before autogenerate runs.
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
