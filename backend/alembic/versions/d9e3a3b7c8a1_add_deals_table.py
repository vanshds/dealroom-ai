"""add persistent deal table

Revision ID: d9e3a3b7c8a1
Revises: 42d86b730031
Create Date: 2026-09-26
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "d9e3a3b7c8a1"
down_revision: Union[str, None] = "42d86b730031"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "deals",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("deal_type", sa.String(length=50), nullable=False, server_default="buy_side"),
        sa.Column("buyer_company_id", sa.Integer(), nullable=False),
        sa.Column("target_company_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="draft"),
        sa.Column("description", sa.String(length=2000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["buyer_company_id"], ["companies.id"], name="fk_deals_buyer_company_id", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["target_company_id"], ["companies.id"], name="fk_deals_target_company_id", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "deal_type IN ('buy_side', 'sell_side', 'merger_of_equals', 'other')",
            name="ck_deals_deal_type",
        ),
        sa.CheckConstraint("status IN ('draft', 'active', 'closed', 'archived')", name="ck_deals_status"),
    )
    op.create_index(op.f("ix_deals_buyer_company_id"), "deals", ["buyer_company_id"], unique=False)
    op.create_index(op.f("ix_deals_name"), "deals", ["name"], unique=False)
    op.create_index(op.f("ix_deals_target_company_id"), "deals", ["target_company_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_deals_target_company_id"), table_name="deals")
    op.drop_index(op.f("ix_deals_name"), table_name="deals")
    op.drop_index(op.f("ix_deals_buyer_company_id"), table_name="deals")
    op.drop_table("deals")
