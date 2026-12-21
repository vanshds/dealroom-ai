"""Business logic for the Company domain.

Route handlers (once added) call into this module rather than querying
Company directly, keeping persistence details out of the API layer.
"""

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.company import Company
from app.models.financial_period import FinancialPeriod
from app.models.market_data import MarketPrice, MarketSnapshot, Security, SharesOutstandingHistory
from app.schemas.company import CompanyCreate
from app.services.financial_data_access import latest_annual_values


def apply_company_filters(
    stmt,
    *,
    q: str | None = None,
    legal_name: str | None = None,
    ticker: str | None = None,
    country: str | None = None,
    sector: str | None = None,
    industry: str | None = None,
    is_public: bool | None = None,
):
    """Apply the shared Company filter semantics used by list and screening APIs.

    `q` is a single free-text search box term (legal name OR ticker,
    partial, case-insensitive) - for a combobox that doesn't ask the user
    which field they're typing into. `legal_name`/`ticker` remain separate,
    more precise filters for callers that already know which field they
    want (e.g. the screening form)."""
    if q:
        pattern = f"%{q}%"
        stmt = stmt.where(or_(Company.legal_name.ilike(pattern), Company.ticker.ilike(pattern)))
    if legal_name:
        stmt = stmt.where(Company.legal_name.ilike(f"%{legal_name}%"))
    if ticker:
        stmt = stmt.where(func.lower(Company.ticker) == ticker.lower())
    if country:
        stmt = stmt.where(func.lower(Company.country) == country.lower())
    if sector:
        stmt = stmt.where(func.lower(Company.sector) == sector.lower())
    if industry:
        stmt = stmt.where(func.lower(Company.industry) == industry.lower())
    if is_public is not None:
        stmt = stmt.where(Company.is_public == is_public)
    return stmt


def create_company(db: Session, data: CompanyCreate) -> Company:
    company = Company(**data.model_dump())
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def get_company(db: Session, company_id: int) -> Company:
    company = db.get(Company, company_id)
    if company is None:
        raise NotFoundError(f"Company {company_id} not found.")
    return company


def list_companies(db: Session, limit: int = 50, offset: int = 0) -> list[Company]:
    stmt = select(Company).order_by(Company.id).limit(limit).offset(offset)
    return list(db.scalars(stmt).all())


def search_companies(
    db: Session,
    *,
    q: str | None = None,
    legal_name: str | None = None,
    ticker: str | None = None,
    country: str | None = None,
    sector: str | None = None,
    industry: str | None = None,
    is_public: bool | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[Company], int]:
    """Filtered, paginated company listing for the API's list endpoint.

    Kept separate from `list_companies` (simple, unfiltered) so the basic
    M1.1 listing behavior stays untouched while this covers the richer
    query shape the API needs.
    """
    stmt = select(Company)

    stmt = apply_company_filters(
        stmt,
        q=q,
        legal_name=legal_name,
        ticker=ticker,
        country=country,
        sector=sector,
        industry=industry,
        is_public=is_public,
    )

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0

    stmt = stmt.order_by(Company.id).offset((page - 1) * page_size).limit(page_size)
    items = list(db.scalars(stmt).all())

    return items, total


def market_data_readiness_for_company(db: Session, company_id: int) -> dict:
    """Provider-neutral readiness for a single company.

    A company only counts as market-data ready when it has a usable security
    mapping and at least one actual market-data artifact (price, shares history,
    or snapshot). This avoids the false 14-company ceiling created by counting
    only MarketSnapshot rows from a single provider.
    """
    security = db.query(Security).filter(Security.company_id == company_id).first()
    has_security_mapping = security is not None
    has_market_price = db.query(MarketPrice.id).filter(MarketPrice.company_id == company_id).first() is not None
    has_shares_history = (
        db.query(SharesOutstandingHistory.id).filter(SharesOutstandingHistory.company_id == company_id).first()
        is not None
    )
    has_market_snapshot = (
        db.query(MarketSnapshot.id).filter(MarketSnapshot.company_id == company_id).first() is not None
    )
    has_market_data = has_security_mapping and (has_market_price or has_shares_history or has_market_snapshot)

    return {
        "company_id": company_id,
        "has_security_mapping": has_security_mapping,
        "has_market_price": has_market_price,
        "has_shares_history": has_shares_history,
        "has_market_snapshot": has_market_snapshot,
        "has_market_data": has_market_data,
        "reason": None if has_market_data else "missing security mapping or usable market data",
    }


def valuation_readiness_for_company(db: Session, company_id: int) -> dict:
    """Granular valuation readiness based on the actual inputs each model needs.

    DCF can be ready even when comps is not; comps can be ready even when a full
    valuation metric is missing. The engine should not collapse all of this to a
    single boolean.
    """
    market = market_data_readiness_for_company(db, company_id)
    _, values = latest_annual_values(db, company_id)
    has_financial_data = bool(values)

    dcf_candidates = (
        "free_cash_flow",
        "operating_cash_flow",
        "cash_flow_from_operations",
        "revenue",
        "net_income",
        "operating_income",
        "depreciation_and_amortization",
    )
    dcf_ready = has_financial_data and any(values.get(name) is not None for name in dcf_candidates)

    comps_candidates = ("revenue", "net_income", "stockholders_equity")
    comps_ready = market["has_market_data"] and has_financial_data and any(
        values.get(name) is not None for name in comps_candidates
    )

    latest_snapshot = (
        db.query(MarketSnapshot)
        .filter(MarketSnapshot.company_id == company_id)
        .order_by(MarketSnapshot.as_of_date.desc())
        .first()
    )
    full_can_use_market = latest_snapshot is not None and latest_snapshot.market_cap is not None
    financial_requirements = (
        values.get("revenue") is not None,
        values.get("net_income") is not None,
        values.get("stockholders_equity") is not None,
        values.get("operating_income") is not None or values.get("depreciation_and_amortization") is not None,
    )
    full_valuation_ready = market["has_market_data"] and has_financial_data and full_can_use_market and all(
        financial_requirements
    )

    return {
        "company_id": company_id,
        "has_financial_data": has_financial_data,
        "market_data_ready": market["has_market_data"],
        "dcf_ready": dcf_ready,
        "comps_ready": comps_ready,
        "full_valuation_ready": full_valuation_ready,
    }


_DCF_CANDIDATE_CODES = (
    "free_cash_flow", "operating_cash_flow", "cash_flow_from_operations",
    "revenue", "net_income", "operating_income", "depreciation_and_amortization",
)
_COMPS_CANDIDATE_CODES = ("revenue", "net_income", "stockholders_equity")


def get_universe_stats(db: Session):
    """Dashboard aggregates - a handful of set-based SQL queries, never a
    499-iteration Python loop re-deriving each company's full financial
    history (that version took ~15s; this takes well under a second)."""
    from app.models.financial_line_item import FinancialLineItem
    from app.models.financial_statement import FinancialStatement
    from app.models.financial_value import FinancialValue

    total_companies = db.scalar(select(func.count()).select_from(Company)) or 0
    companies_with_financial_data = db.scalar(
        select(func.count(func.distinct(FinancialPeriod.company_id)))
    ) or 0

    # Market-data readiness: a security mapping plus at least one of
    # price/shares-history/snapshot, in one query per artifact type (each a
    # cheap indexed distinct-count), unioned in Python rather than a 499x loop.
    mapped_company_ids = {
        row[0] for row in db.execute(select(Security.company_id).distinct()).all()
    }
    price_company_ids = {row[0] for row in db.execute(select(MarketPrice.company_id).distinct()).all()}
    shares_company_ids = {
        row[0] for row in db.execute(select(SharesOutstandingHistory.company_id).distinct()).all()
    }
    snapshot_company_ids = {row[0] for row in db.execute(select(MarketSnapshot.company_id).distinct()).all()}
    market_ready_ids = mapped_company_ids & (price_company_ids | shares_company_ids | snapshot_company_ids)

    # Which companies have at least one of the DCF/comps candidate concepts
    # tagged ANYWHERE (not restricted to the single latest period - a
    # reasonable, fast approximation for a dashboard count, unlike the
    # single-period-exact logic the per-company valuation engine itself uses).
    concept_rows = db.execute(
        select(FinancialPeriod.company_id, FinancialLineItem.code)
        .join(FinancialStatement, FinancialStatement.period_id == FinancialPeriod.id)
        .join(FinancialValue, FinancialValue.statement_id == FinancialStatement.id)
        .join(FinancialLineItem, FinancialLineItem.id == FinancialValue.line_item_id)
        .where(FinancialLineItem.code.in_(_DCF_CANDIDATE_CODES + _COMPS_CANDIDATE_CODES))
        .distinct()
    ).all()
    codes_by_company: dict[int, set[str]] = {}
    for company_id, code in concept_rows:
        codes_by_company.setdefault(company_id, set()).add(code)

    dcf_ready_ids = {
        cid for cid, codes in codes_by_company.items() if codes & set(_DCF_CANDIDATE_CODES)
    }
    comps_ready_ids = {
        cid
        for cid, codes in codes_by_company.items()
        if cid in market_ready_ids and codes & set(_COMPS_CANDIDATE_CODES)
    }

    # Full valuation readiness needs a market snapshot with an actual market
    # cap plus revenue/net_income/stockholders_equity and (operating_income
    # or D&A) - fetched per-company only for the already-small snapshot set,
    # not the full universe.
    full_valuation_ready_ids: set[int] = set()
    snapshot_with_cap_ids = {
        row[0]
        for row in db.execute(
            select(MarketSnapshot.company_id).where(MarketSnapshot.market_cap.isnot(None)).distinct()
        ).all()
    }
    for cid in snapshot_with_cap_ids & market_ready_ids:
        codes = codes_by_company.get(cid, set())
        if (
            "revenue" in codes
            and "net_income" in codes
            and "stockholders_equity" in codes
            and ("operating_income" in codes or "depreciation_and_amortization" in codes)
        ):
            full_valuation_ready_ids.add(cid)

    return {
        "total_companies": total_companies,
        "companies_with_financial_data": companies_with_financial_data,
        "companies_with_market_data": len(market_ready_ids),
        "dcf_ready_companies": len(dcf_ready_ids),
        "comps_ready_companies": len(comps_ready_ids),
        "full_valuation_ready_companies": len(full_valuation_ready_ids),
        "companies_with_valuation_ready_data": len(full_valuation_ready_ids),
    }
