from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import get_settings
from app.db.seed import seed_companies
from app.db.session import SessionLocal, engine
from app.main import app
from app.portfolio.auth import require_team, require_user


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture(scope="session", autouse=True)
def ensure_company_universe() -> None:
    """Ensure the real snapshot exists before regression tests run."""
    with SessionLocal() as session:
        seed_companies(session)


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    """A DB session whose writes are rolled back after the test.

    Runs against the real PostgreSQL database configured via DATABASE_URL
    (the local Docker instance). Assumes migrations have already been
    applied - this fixture does not create schema itself. Each test gets
    its own outer transaction (via a SAVEPOINT so the service layer's own
    `db.commit()` calls don't end it early) that is rolled back on
    teardown, so tests don't leave data behind or depend on each other.
    """
    connection = engine.connect()
    outer_transaction = connection.begin()
    session = SessionLocal(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer_transaction.rollback()
        connection.close()


@pytest.fixture
def api_client(db_session: Session) -> Generator[TestClient, None, None]:
    """A TestClient whose requests run against the real Postgres database
    through the same rolled-back-on-teardown session as `db_session`, via a
    `get_db` dependency override. No database mocking - real DB, isolated
    per test.
    """

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture
def document_storage_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Points document storage (M6.2) at a per-test temp directory instead
    of the real configured storage path, so tests never write into (or
    depend on) real local document storage."""
    monkeypatch.setenv("DOCUMENT_STORAGE_PATH", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def isolated_market_data():
    """Portfolio AI tests must never reach Yahoo: every test starts with an empty mock provider."""
    from app.portfolio.market_data import MockMarketDataProvider, set_market_provider

    from app.portfolio.company_events import MockEarningsSource, set_earnings_source

    mock = MockMarketDataProvider()
    set_market_provider(mock)
    set_earnings_source(MockEarningsSource())  # SEC / Finnhub are never contacted from tests
    from app.portfolio.research_data import MockResearchSource, set_research_source

    set_research_source(MockResearchSource())
    try:
        yield mock
    finally:
        set_market_provider(None)
        set_earnings_source(None)
        set_research_source(None)


@pytest.fixture(autouse=True)
def _isolate_cached_market_prices(request: pytest.FixtureRequest) -> None:
    """The dev database can hold REAL cached prices (indices, sector ETFs, tickers used while exercising the app live). Portfolio AI tests use
    a mock provider with synthetic series under the same symbols, so inside each DB-backed test's rolled-back transaction the cached prices
    for those symbols are cleared and the mock is the only source."""
    if "db_session" not in request.fixturenames and "api_client" not in request.fixturenames:
        return
    from sqlalchemy import delete, or_, select

    from app.portfolio.models import PfCorporateAction, PfPrice, PfPriceCoverage, PfSecurity

    session = request.getfixturevalue("db_session")
    synthetic = ["AAA", "BBB", "ZZZ", "WIN", "UP", "FLAT", "DOWN", "VOLA", "CALM", "NWS", "GHOST"]
    ids = list(session.scalars(select(PfSecurity.id).where(or_(PfSecurity.symbol.in_(synthetic), PfSecurity.quote_type.in_(["INDEX", "ETF"]), PfSecurity.symbol.like("^%"), PfSecurity.symbol.like("%=F")))))
    if ids:
        for table in (PfPrice, PfCorporateAction, PfPriceCoverage):
            session.execute(delete(table).where(table.security_id.in_(ids)))
        session.flush()


@pytest.fixture(autouse=True)
def _force_mock_llm_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests must never hit a real LLM (quota/network flakiness): any code
    path that resolves the default provider gets the deterministic mock."""
    from app.services import llm_provider

    mock = llm_provider.MockLLMProvider()
    monkeypatch.setattr(llm_provider, "get_llm_provider", lambda *a, **k: mock)
    import sys

    for name, module in list(sys.modules.items()):
        if name.startswith("app.") and getattr(module, "get_llm_provider", None) is not None and name != "app.services.llm_provider":
            monkeypatch.setattr(module, "get_llm_provider", lambda *a, **k: mock)


@pytest.fixture(autouse=True)
def _isolate_tests_from_shared_deal_memory(request: pytest.FixtureRequest) -> None:
    """The dev database can hold real shared Deal Memory (live validation, demo
    deals). Inside each DB-backed test's rolled-back transaction, treat all of it
    as private so no test depends on what happens to be in the dev database."""
    if "db_session" not in request.fixturenames and "api_client" not in request.fixturenames:
        return
    from app.models.deal_intelligence import DealKnowledge

    session = request.getfixturevalue("db_session")
    session.query(DealKnowledge).update({DealKnowledge.shareable: False})
    session.flush()


@pytest.fixture(autouse=True)
def signed_in(request) -> Generator[None, None, None]:
    """Tests run as signed in, except the auth tests themselves."""
    if "test_auth" not in request.node.nodeid:
        app.dependency_overrides[require_user] = lambda: None
        app.dependency_overrides[require_team] = lambda: None
    yield
    app.dependency_overrides.pop(require_user, None)
    app.dependency_overrides.pop(require_team, None)
