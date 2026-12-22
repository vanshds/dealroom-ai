"""Aggregates all v1 endpoint routers into a single APIRouter."""

from fastapi import APIRouter, Depends

from app.api.v1.endpoints import (
    companies,
    company_financials,
    deal_analyst,
    deal_intelligence,
    deal_scenario,
    deal_workspace,
    deals,
    documents,
    due_diligence,
    health,
    market_data,
    synergy,
    valuation,
)

from app.portfolio.algo_api import router as algo_router
from app.portfolio.auth import require_team, require_user
from app.portfolio.auth import router as auth_router
from app.portfolio.api import router as portfolio_router

api_router = APIRouter()
api_router.include_router(auth_router, prefix="/auth", tags=["auth"])
signed_in = [Depends(require_user)]
team_only = [Depends(require_team)]  # shared DealRoom workspace
api_router.include_router(portfolio_router, prefix="/portfolio", tags=["portfolio-ai"], dependencies=signed_in)
api_router.include_router(algo_router, prefix="/portfolio", tags=["algorithm-lab"], dependencies=signed_in)
api_router.include_router(health.router, prefix="/health", tags=["health"])
api_router.include_router(companies.router, prefix="/companies", tags=["companies"], dependencies=team_only)
api_router.include_router(company_financials.router, prefix="/companies", tags=["companies"], dependencies=team_only)
api_router.include_router(market_data.router, prefix="/companies", tags=["market-data"], dependencies=team_only)
api_router.include_router(valuation.router, prefix="/valuation", tags=["valuation"], dependencies=team_only)
api_router.include_router(deal_scenario.router, prefix="/deal-scenario", tags=["deal-scenario"], dependencies=team_only)
api_router.include_router(synergy.router, prefix="/synergy", tags=["synergy"], dependencies=team_only)
api_router.include_router(deals.router, prefix="/deals", tags=["deals"], dependencies=team_only)
api_router.include_router(deal_workspace.router, prefix="/deals", tags=["deal-workspace"], dependencies=team_only)
api_router.include_router(documents.router, prefix="/documents", tags=["documents"], dependencies=team_only)
api_router.include_router(due_diligence.router, prefix="/due-diligence", tags=["due-diligence"], dependencies=team_only)
api_router.include_router(deal_analyst.router, prefix="/deal-analyst", tags=["deal-analyst"], dependencies=team_only)
api_router.include_router(deal_intelligence.router, prefix="/deals", tags=["deal-intelligence"], dependencies=team_only)
