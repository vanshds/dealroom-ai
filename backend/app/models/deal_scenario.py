"""Persistent deal scenario snapshots.

M4.4 (app.services.deal_scenario_service.build_deal_scenario) remains the
sole calculation engine - a row here stores the inputs given to it and the
result it returned for one named scenario (e.g. "Base Case") under a deal,
so a user can save/reopen/compare scenarios instead of losing them on
navigation. Recalculating replaces `results` (and optionally `inputs`) in
place rather than creating a new row, keeping one row per named scenario.
"""

import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DealScenario(Base):
    __tablename__ = "deal_scenarios"

    id: Mapped[int] = mapped_column(primary_key=True)
    deal_id: Mapped[int] = mapped_column(ForeignKey("deals.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)

    # DealScenarioInputs / DealScenarioResult, serialized via
    # `.model_dump(mode="json")` - Decimals become JSON-safe strings/numbers,
    # never recomputed differently on read.
    inputs: Mapped[dict] = mapped_column(JSONB, nullable=False)
    results: Mapped[dict] = mapped_column(JSONB, nullable=False)

    # Which fields in `inputs` were filled in automatically (from existing
    # market data) rather than typed by the user, and where each came from -
    # e.g. {"acquirer_share_price": {"source": "FMP", "as_of_date": "2025-12-31"}}.
    # A field the user actually provided is never listed here, and is never
    # silently overwritten by a resolved value.
    resolved_fields: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
