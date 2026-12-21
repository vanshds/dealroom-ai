"""add company source identity and filter indexes

Revision ID: 9f2d7c4b8a11
Revises: 33d484cd121a
Create Date: 2026-09-25

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "9f2d7c4b8a11"
down_revision: Union[str, None] = "33d484cd121a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("companies", sa.Column("source", sa.String(length=100), nullable=True))
    op.add_column(
        "companies",
        sa.Column("source_company_id", sa.String(length=100), nullable=True),
    )
    op.create_unique_constraint(
        "uq_companies_source_company_id", "companies", ["source", "source_company_id"]
    )
    op.create_index("ix_companies_ticker", "companies", ["ticker"], unique=False)
    op.create_index("ix_companies_country", "companies", ["country"], unique=False)
    op.create_index("ix_companies_sector", "companies", ["sector"], unique=False)
    op.create_index("ix_companies_industry", "companies", ["industry"], unique=False)
    op.create_index("ix_companies_is_public", "companies", ["is_public"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_companies_is_public", table_name="companies")
    op.drop_index("ix_companies_industry", table_name="companies")
    op.drop_index("ix_companies_sector", table_name="companies")
    op.drop_index("ix_companies_country", table_name="companies")
    op.drop_index("ix_companies_ticker", table_name="companies")
    op.drop_constraint("uq_companies_source_company_id", "companies", type_="unique")
    op.drop_column("companies", "source_company_id")
    op.drop_column("companies", "source")
