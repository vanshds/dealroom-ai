"""Aggregates an existing Deal's data into one read-only overview.

Every number here is read from something already computed and persisted
elsewhere (a saved DealScenario, a MarketSnapshot, a saved DealArtifact) or
counted from a related table - this module performs no financial
calculation of its own. Absent data renders as `None` (never fabricated).
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.deal import Deal
from app.models.deal_artifact import DealArtifact
from app.models.deal_document import DealDocument
from app.models.deal_scenario import DealScenario
from app.schemas.deal_overview import ArtifactStatus, DealOverview
from app.schemas.financial_analysis import MetricResult
from app.services import deal_artifact_service, market_data_service
from app.services.deal_knowledge_service import build_deal_knowledge
from app.services.deal_service import get_deal
from app.services.financial_analysis_service import compute_company_metrics

_ARTIFACT_TYPES = ("deal_analyst", "deal_memo", "management_call", "ic_materials")


def _artifact_status(db: Session, deal_id: int, artifact_type: str) -> ArtifactStatus:
    latest = deal_artifact_service.get_latest_artifact(db, deal_id, artifact_type)
    # A provider_error attempt is kept in artifact history for debugging,
    # but produced no usable content - the overview must not report it as a
    # successful generation (that would misrepresent a failure as done).
    if latest is None or latest.grounding_status == "provider_error":
        return ArtifactStatus(generated=False, created_at=None, grounding_status=latest.grounding_status if latest else None)
    return ArtifactStatus(generated=True, created_at=latest.created_at, grounding_status=latest.grounding_status)


def _market_metric(value, as_of_date, source, missing_reason: str) -> MetricResult:
    if value is None:
        return MetricResult(value=None, reason=missing_reason)
    return MetricResult(value=value, as_of_date=as_of_date, source=source)


def _dd_risk_count(db: Session, deal_id: int) -> int | None:
    """None means "don't actually know" - covers both "never run" and "the
    last run failed" (a provider_error's empty risks list must never be
    counted as 0 risks found - see _artifact_status's identical rule)."""
    latest = deal_artifact_service.get_latest_artifact(db, deal_id, "risk_extraction")
    if latest is None or latest.grounding_status == "provider_error":
        return None
    risks = latest.content.get("risks")
    return len(risks) if isinstance(risks, list) else None


def build_deal_overview(db: Session, deal_id: int) -> DealOverview:
    deal = get_deal(db, deal_id)  # raises NotFoundError if missing

    document_count = db.scalar(
        select(func.count()).select_from(DealDocument).where(DealDocument.deal_id == deal_id)
    ) or 0

    latest_scenario = db.scalars(
        select(DealScenario)
        .where(DealScenario.deal_id == deal_id)
        .order_by(DealScenario.updated_at.desc(), DealScenario.id.desc())
        .limit(1)
    ).first()

    active_scenario_name = None
    offer_price = transaction_value = pro_forma_eps = eps_accretion = realized_synergies = None
    if latest_scenario is not None:
        active_scenario_name = latest_scenario.name
        inputs = latest_scenario.inputs
        results = latest_scenario.results
        offer_price = MetricResult(value=inputs.get("offer_price_per_share"), source="deal_scenario")
        transaction_value = MetricResult(value=results.get("transaction_value"), source="deal_scenario")
        pro_forma_eps = MetricResult.model_validate(results.get("pro_forma_eps"))
        eps_accretion = MetricResult.model_validate(results.get("eps_accretion_dilution_percent"))
        realized_synergies = MetricResult(value=results.get("realized_synergies_after_tax"), source="deal_scenario")

    target_snapshot = market_data_service.get_latest_market_snapshot(db, deal.target_company_id)
    target_market_cap = _market_metric(
        target_snapshot.market_cap if target_snapshot else None,
        target_snapshot.as_of_date if target_snapshot else None,
        target_snapshot.source_provider if target_snapshot else None,
        "No market snapshot available for the target company.",
    )
    # A snapshot can exist (e.g. from a quote-only provider like Finnhub)
    # without enterprise value specifically, since EV needs debt and cash.
    # Rather than stop there, fall back to combining that same market cap
    # with net debt from SEC fundamentals (already computed by
    # financial_analysis_service, not recalculated here) - the DB -> SEC ->
    # provider priority chain, not a second EV formula.
    ev_value = target_snapshot.enterprise_value if target_snapshot else None
    ev_source = target_snapshot.source_provider if target_snapshot else None
    ev_as_of = target_snapshot.as_of_date if target_snapshot else None
    if ev_value is None and target_snapshot is not None and target_snapshot.market_cap is not None:
        target_net_debt = compute_company_metrics(db, deal.target_company_id).net_debt
        if target_net_debt is not None and target_net_debt.value is not None:
            ev_value = target_snapshot.market_cap + target_net_debt.value
            ev_source = f"{target_snapshot.source_provider} market cap + SEC net debt"

    ev_missing_reason = (
        f"The target's latest market snapshot ({target_snapshot.source_provider}, "
        f"as of {target_snapshot.as_of_date}) has no debt/cash data, and SEC fundamentals don't "
        f"resolve net debt either, so enterprise value cannot be computed."
        if target_snapshot is not None
        else "No market snapshot available for the target company."
    )
    target_enterprise_value = _market_metric(ev_value, ev_as_of, ev_source, ev_missing_reason)

    return DealOverview(
        id=deal.id,
        name=deal.name,
        deal_type=deal.deal_type,
        status=deal.status,
        description=deal.description,
        buyer_company=deal.buyer_company,
        target_company=deal.target_company,
        active_scenario_name=active_scenario_name,
        offer_price_per_share=offer_price,
        transaction_value=transaction_value,
        pro_forma_eps=pro_forma_eps,
        eps_accretion_dilution_percent=eps_accretion,
        realized_synergies_after_tax=realized_synergies,
        target_enterprise_value=target_enterprise_value,
        target_market_cap=target_market_cap,
        document_count=document_count,
        dd_risk_count=_dd_risk_count(db, deal_id),
        dd_risk_extraction=_artifact_status(db, deal_id, "risk_extraction"),
        deal_analyst=_artifact_status(db, deal_id, "deal_analyst"),
        deal_memo=_artifact_status(db, deal_id, "deal_memo"),
        management_call=_artifact_status(db, deal_id, "management_call"),
        ic_materials=_artifact_status(db, deal_id, "ic_materials"),
        intelligence=build_deal_knowledge(db, deal_id),
    )
