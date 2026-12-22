"""Run once when the server container starts, before it serves: background runs from the previous process can never finish."""

from app.db.session import SessionLocal
from app.portfolio import algo_service
from app.portfolio.auth import User  # noqa: F401  (registers the model)

if __name__ == "__main__":
    with SessionLocal() as db:
        print(f"Marked {algo_service.fail_unfinished(db, older_than=None)} interrupted run(s) as failed.")
