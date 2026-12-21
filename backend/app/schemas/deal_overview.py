"""Schema for the aggregated Deal Overview (read-only, computes nothing new).

Every field here is either copied from the persistent Deal row, counted
from a related table, or read from the target's already-computed financial
metrics (M2) / latest saved scenario (M4.4) / latest saved artifact (M7/M8).
No new calculation happens in this module - an absent input renders as
`None` (the frontend's `Unavailable` state), never a fabricated number.
"""

from __future__ import annotations

import datetime

from pydantic import BaseModel

from app.schemas.company import CompanyRead
from app.schemas.financial_analysis import MetricResult


class ArtifactStatus(BaseModel):
    generated: bool
    created_at: datetime.datetime | None = None
    grounding_status: str | None = None


class DealOverview(BaseModel):
    id: int
    name: str
    deal_type: str
    status: str
    description: str | None
    buyer_company: CompanyRead
    target_company: CompanyRead

    # Latest saved scenario (None if no scenario has been saved yet)
    active_scenario_name: str | None = None
    offer_price_per_share: MetricResult | None = None
    transaction_value: MetricResult | None = None
    pro_forma_eps: MetricResult | None = None
    eps_accretion_dilution_percent: MetricResult | None = None
    realized_synergies_after_tax: MetricResult | None = None

    # Target's standalone valuation (independent of any scenario)
    target_enterprise_value: MetricResult | None = None
    target_market_cap: MetricResult | None = None

    document_count: int
    # None means "genuinely don't know" - either never run, or the last run
    # failed (provider error) rather than genuinely finding zero risks.
    # `dd_risk_extraction.generated` distinguishes those two None cases from
    # each other, and from "0 risks found" (generated=True, count=0).
    dd_risk_count: int | None = None
    dd_risk_extraction: ArtifactStatus

    deal_analyst: ArtifactStatus
    deal_memo: ArtifactStatus
    management_call: ArtifactStatus
    ic_materials: ArtifactStatus

    # AI intelligence summary (investigation, deal truth, meetings, stress, memory);
    # each section is None when that system has not been run for this deal.
    intelligence: dict | None = None
