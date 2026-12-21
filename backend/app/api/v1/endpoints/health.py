"""Health check endpoints.

`/health` is a pure liveness check (no dependencies) so it can answer even
if the database is unreachable. `/health/db` additionally verifies the
database connection - useful for local setup verification and future
container orchestration readiness probes.
"""

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_db

router = APIRouter()


@router.get("")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/db")
def health_db(db: Session = Depends(get_db)) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "reachable"}
