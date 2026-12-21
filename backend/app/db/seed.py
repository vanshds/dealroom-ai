"""Load the checked-in real company-universe snapshot."""

from app.db.session import SessionLocal
from app.services.company_universe_import import import_company_universe


def seed_companies(db):
    """Import the real snapshot for backward-compatible local setup."""
    report = import_company_universe(db)
    return report


if __name__ == "__main__":
    session = SessionLocal()
    try:
        report = seed_companies(session)
        print(
            f"Imported {report.inserted} new companies, updated {report.updated}, "
            f"unchanged {report.unchanged}, invalid {report.invalid}, "
            f"duplicates {report.duplicates}, removed demo {report.removed_demo}."
        )
    finally:
        session.close()
