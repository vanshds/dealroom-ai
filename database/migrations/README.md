# Migrations live in `backend/alembic/`

Alembic's migration environment (`env.py`) imports the SQLAlchemy models and
app configuration directly, so it is kept colocated with the backend package
rather than here. This folder is kept as the documented top-level home for
database concerns; see [`../README.md`](../README.md) for what actually
lives under `database/`.

Run migrations from `backend/`:

```bash
alembic upgrade head
```
