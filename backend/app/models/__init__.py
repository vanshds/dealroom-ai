# ORM models live here as separate modules (e.g. company.py, deal.py).
#
# Every model module is imported below so that importing this package
# registers all tables against Base.metadata - Alembic's env.py relies on
# this for autogenerate support.

from app.models.company import Company  # noqa: F401
from app.models.deal import Deal  # noqa: F401
from app.models.deal_artifact import DealArtifact  # noqa: F401
from app.models.deal_document import DealDocument  # noqa: F401
from app.models.deal_scenario import DealScenario  # noqa: F401
from app.models.document_chunk import DocumentChunk  # noqa: F401
from app.models.document_embedding import DocumentEmbedding  # noqa: F401
from app.models.document_page import DocumentPage  # noqa: F401
from app.models.financial_line_item import FinancialLineItem  # noqa: F401
from app.models.financial_period import FinancialPeriod  # noqa: F401
from app.models.financial_statement import FinancialStatement  # noqa: F401
from app.models.financial_value import FinancialValue  # noqa: F401
from app.models.market_data import (
    CorporateAction,
    MarketDataProvenance,
    MarketPrice,
    MarketSnapshot,
    Security,
    SharesOutstandingHistory,
)  # noqa: F401
from app.models.deal_intelligence import (  # noqa: F401
    Claim,
    ClaimContradiction,
    DealKnowledge,
    DealOutcome,
    DealStressRun,
    Investigation,
    InvestigationFinding,
    InvestigationStep,
    ManagementMeeting,
    MeetingSegment,
    OpenRequest,
)
from app.portfolio.models import (  # noqa: F401  (Portfolio AI tables share the same metadata)
    PfCorporateAction,
    PfNews,
    PfPrice,
    PfPriceCoverage,
    PfSecurity,
    Portfolio,
    PortfolioEvent,
    PortfolioHolding,
    PortfolioSnapshot,
)

from app.portfolio.algo_models import AlgoPaper, AlgoRun, AlgoStrategy, AlgoVersion  # noqa: E402,F401
