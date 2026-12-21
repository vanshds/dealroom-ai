# database/

This folder holds database *bootstrap* concerns for local development -
things that need to happen when the Postgres container is created, before
any application code runs.

- `init/` - SQL scripts mounted into the Postgres container's
  `docker-entrypoint-initdb.d`, executed once when the data volume is first
  created (e.g. enabling extensions such as `pgvector` later).

**Schema migrations are not here.** They live in `backend/alembic/`, colocated
with the SQLAlchemy models and settings they depend on, and are managed with
Alembic (`alembic revision --autogenerate`, `alembic upgrade head`). This
folder only covers infrastructure-level bootstrapping that happens outside
the application's own migration story.
