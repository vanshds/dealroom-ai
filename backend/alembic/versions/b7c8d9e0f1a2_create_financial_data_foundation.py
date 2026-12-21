"""create normalized financial data foundation

Revision ID: b7c8d9e0f1a2
Revises: 9f2d7c4b8a11
Create Date: 2026-09-25

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7c8d9e0f1a2"
down_revision: Union[str, None] = "9f2d7c4b8a11"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "financial_periods",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("fiscal_year", sa.Integer(), nullable=False),
        sa.Column("fiscal_period", sa.String(length=10), nullable=False),
        sa.Column("period_type", sa.String(length=20), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], name="fk_financial_periods_company_id", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "company_id",
            "fiscal_year",
            "fiscal_period",
            "period_start",
            "period_end",
            name="uq_financial_period_identity",
        ),
        sa.CheckConstraint("period_type IN ('annual', 'quarterly')", name="ck_financial_period_type"),
        sa.CheckConstraint("period_end >= period_start", name="ck_financial_period_dates"),
        sa.CheckConstraint(
            "(period_type = 'annual' AND fiscal_period = 'FY') OR "
            "(period_type = 'quarterly' AND fiscal_period IN ('Q1', 'Q2', 'Q3', 'Q4'))",
            name="ck_financial_period_label",
        ),
    )
    op.create_index("ix_financial_periods_company_id", "financial_periods", ["company_id"])
    op.create_index("ix_financial_periods_fiscal_year", "financial_periods", ["fiscal_year"])
    op.create_index("ix_financial_periods_period_end", "financial_periods", ["period_end"])

    op.create_table(
        "financial_line_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("statement_type", sa.String(length=30), nullable=False),
        sa.Column("code", sa.String(length=100), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("statement_type", "code", name="uq_financial_line_item_code"),
        sa.CheckConstraint(
            "statement_type IN ('income_statement', 'balance_sheet', 'cash_flow')",
            name="ck_financial_line_item_type",
        ),
    )
    op.create_index("ix_financial_line_items_statement_type", "financial_line_items", ["statement_type"])

    op.create_table(
        "financial_statements",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("period_id", sa.Integer(), nullable=False),
        sa.Column("statement_type", sa.String(length=30), nullable=False),
        sa.Column("source", sa.String(length=100), nullable=False),
        sa.Column("source_reference", sa.String(length=255), nullable=False),
        sa.Column("reported_date", sa.Date(), nullable=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["period_id"], ["financial_periods.id"], name="fk_financial_statements_period_id", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "period_id", "statement_type", "source", "source_reference", name="uq_financial_statement_source"
        ),
        sa.CheckConstraint(
            "statement_type IN ('income_statement', 'balance_sheet', 'cash_flow')",
            name="ck_financial_statement_type",
        ),
    )
    op.create_index("ix_financial_statements_period_id", "financial_statements", ["period_id"])
    op.create_index("ix_financial_statements_statement_type", "financial_statements", ["statement_type"])

    op.create_table(
        "financial_values",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("statement_id", sa.Integer(), nullable=False),
        sa.Column("line_item_id", sa.Integer(), nullable=False),
        sa.Column("value", sa.Numeric(precision=28, scale=10), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("unit", sa.String(length=50), server_default="currency", nullable=False),
        sa.Column("scale", sa.String(length=30), server_default="units", nullable=False),
        sa.Column("value_type", sa.String(length=20), server_default="reported", nullable=False),
        sa.Column("source", sa.String(length=100), nullable=True),
        sa.Column("source_reference", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["statement_id"], ["financial_statements.id"], name="fk_financial_values_statement_id", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["line_item_id"], ["financial_line_items.id"], name="fk_financial_values_line_item_id"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("statement_id", "line_item_id", name="uq_financial_value_line_item"),
        sa.CheckConstraint("value_type IN ('reported', 'derived')", name="ck_financial_value_type"),
    )
    op.create_index("ix_financial_values_statement_id", "financial_values", ["statement_id"])
    op.create_index("ix_financial_values_line_item_id", "financial_values", ["line_item_id"])


def downgrade() -> None:
    op.drop_index("ix_financial_values_line_item_id", table_name="financial_values")
    op.drop_index("ix_financial_values_statement_id", table_name="financial_values")
    op.drop_table("financial_values")
    op.drop_index("ix_financial_statements_statement_type", table_name="financial_statements")
    op.drop_index("ix_financial_statements_period_id", table_name="financial_statements")
    op.drop_table("financial_statements")
    op.drop_index("ix_financial_line_items_statement_type", table_name="financial_line_items")
    op.drop_table("financial_line_items")
    op.drop_index("ix_financial_periods_period_end", table_name="financial_periods")
    op.drop_index("ix_financial_periods_fiscal_year", table_name="financial_periods")
    op.drop_index("ix_financial_periods_company_id", table_name="financial_periods")
    op.drop_table("financial_periods")
