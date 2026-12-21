# DealRoom AI - M1 Architecture

## 1. Purpose and scope

This document describes the M1 architecture of DealRoom AI, an M&A Deal
Intelligence & Execution OS. It covers system architecture, component
responsibilities, request flow, database strategy, and the planned
integration path for AI/RAG functionality.

The M1 Company domain contains a repeatable real-company metadata importer,
Company Intelligence, and deterministic Target Screening. Later product
features such as valuation, deal modeling, and the AI deal analyst remain
outside this increment.

## 2. System architecture

DealRoom AI is built as a **modular monolith**: a single deployable backend
service, organized internally into clearly separated modules (API, services,
data access), paired with a fully decoupled frontend. This is a deliberate
choice for the current stage of the project.

**Why a modular monolith and not microservices:** at this stage there is one
team, one deploy target, and no independent scaling requirement between
components. Microservices would add network boundaries, deployment
complexity, and distributed-systems failure modes with no corresponding
benefit yet. A modular monolith gets the main benefit people actually want
from microservices - enforced separation of concerns - via internal package
boundaries (`api/`, `services/`, `db/`, and later a dedicated `ai/` package)
instead of network boundaries. If a specific component (e.g. the AI/RAG
layer, or a computationally heavy valuation engine) later needs independent
scaling, it can be extracted because the module boundary already exists in
the code.

```
                    ┌────────────────────────┐
                    │        Frontend          │
                    │   React + TypeScript     │
                    │      (Vite build)         │
                    └────────────┬─────────────┘
                                 │ HTTP/JSON (fetch)
                                 ▼
                    ┌────────────────────────┐
                    │         Backend           │
                    │        (FastAPI)           │
                    │                            │
                    │  api/        route handlers │
                    │  services/    business logic │
                    │  schemas/      API contracts   │
                    │  models/        ORM entities     │
                    │  db/             session/engine    │
                    │  core/            config, errors     │
                    └────────────┬─────────────┘
                                 │ SQLAlchemy (psycopg3)
                                 ▼
                    ┌────────────────────────┐
                    │       PostgreSQL           │
                    │   (pgvector available,     │
                    │    not yet enabled)          │
                    └────────────────────────┘
```

## 3. Component responsibilities

### 3.1 Frontend (`frontend/`)

- Renders the UI and owns all presentation state.
- Talks to the backend exclusively through the versioned HTTP API
  (`/api/v1/...`), via `frontend/src/lib/api.ts`.
- Holds no business logic and no direct database or AI access.
- Configured entirely through `VITE_API_URL` (see `.env.example`).

### 3.2 Backend API layer (`backend/app/api/`)

- FastAPI route handlers. Responsible for request/response shaping,
  input validation (via Pydantic schemas), and HTTP status codes.
- **Must not** contain business logic - handlers call into `services/` and
  return the result. This keeps route handlers testable independent of
  business rules, and keeps business rules testable independent of HTTP.
- `deps.py` centralizes FastAPI dependencies (e.g. `get_db`) so handlers
  don't construct resources themselves.

### 3.3 Services layer (`backend/app/services/`)

- Owns all business/domain logic. M1 includes Company operations and the
  deterministic screening service; later workflow stages will add their own
  isolated modules.
- **Deterministic financial computation** (comps, valuation math, synergy
  simulation) will live in service modules built on pandas/NumPy, with no
  dependency on any LLM or AI service. This is a hard boundary: financial
  outputs must be reproducible and auditable, which rules out
  non-deterministic computation.
- **AI-assisted logic** (company intelligence enrichment, the "AI Deal
  Analyst", document Q&A over due-diligence materials) will live in a
  separate service module/package, so a deterministic financial answer can
  never silently depend on model output. Route handlers - and other
  services - will be able to depend on financial services without ever
  importing anything AI-related.

### 3.4 Schemas (`backend/app/schemas/`)

- Pydantic models defining the API's request/response contracts.
- Deliberately separate from ORM models: the API's public shape and the
  database's internal shape are allowed to diverge without breaking each
  other.

### 3.5 Models (`backend/app/models/`)

- SQLAlchemy ORM entities (declarative models), one module per domain
  concern. M1 includes `company.py`; later domains will add their own models.
- Imported into `db/base.py` so Alembic's autogenerate can see them.

### 3.6 Data access (`backend/app/db/`)

- `session.py` owns the SQLAlchemy `Engine` and `SessionLocal` factory, and
  exposes `get_db()` as the only sanctioned way to obtain a session.
- `base.py` provides the shared `DeclarativeBase` used by all models.
- No other module constructs a database connection directly - this keeps
  persistence swappable and makes services testable with an injected
  session.

### 3.7 Core (`backend/app/core/`)

- `config.py`: a single `Settings` object (pydantic-settings) sourced from
  environment variables / `.env`. No configuration or secret is hardcoded
  anywhere else in the codebase.
- `exceptions.py`: application-level exception types and their FastAPI
  handlers, so API error shape is decided in one place, decoupled from
  where an error originates (a service can raise `NotFoundError` without
  knowing anything about HTTP).

## 4. Request flow

Example: a (future) `GET /api/v1/companies/{id}` request.

1. Frontend calls `fetch('/api/v1/companies/123')` via `lib/api.ts`.
2. FastAPI routes the request to a handler in `api/v1/endpoints/companies.py`.
3. The handler obtains a DB session via the `get_db` dependency and calls
   `services.company_service.get_company(db, id)`.
4. The service applies business rules and queries via SQLAlchemy, using
   models from `app/models/`.
5. The service returns a domain object; the handler serializes it through a
   Pydantic schema and returns JSON.
6. If the company doesn't exist, the service raises `NotFoundError`; the
   registered handler in `core/exceptions.py` converts it to a `404` JSON
   response - the route handler itself never has to know the HTTP mapping.

The same flow powers `POST /api/v1/companies/screen`: the screening schema
validates criteria, the screening service builds parameterized SQLAlchemy
conditions joined with AND logic, and the endpoint returns paginated matches
plus the criteria used. Screening matches are not investment recommendations.

## 5. Financial data foundation

M2.1 adds normalized persistence only:

```text
companies
    |
    +-- financial_periods
            |
            +-- financial_statements
                    |
                    +-- financial_values -- financial_line_items
```

- `financial_periods` stores company, fiscal year, fiscal label, period type,
  and actual start/end dates. It does not assume a universal fiscal year-end.
- `financial_statements` stores extensible statement types (`income_statement`,
  `balance_sheet`, and `cash_flow`) plus source, source reference, reported
  date, and retrieval timestamp.
- `financial_line_items` is a reusable concept catalog keyed by statement type
  and stable code, rather than columns such as revenue or EBITDA.
- `financial_values` stores `NUMERIC(28,10)` values with currency, unit, scale,
  reported/derived classification, and optional value-level provenance.

Statement uniqueness includes period, statement type, source, and source
reference, allowing future restatements from a different source/reference to
coexist. A statement has one value per line-item concept.

M2.1 intentionally defers ingestion, normalization/calculation engines,
financial metrics, historical analysis, APIs, and frontend financial UI to
later M2 increments.

## 6. Database strategy

- **Engine:** PostgreSQL 16, run via Docker Compose for local development
  (`docker-compose.yml`), using the `pgvector/pgvector:pg16` image.
- **Why the pgvector image now, even though nothing uses vectors yet:**
  switching base Postgres images later would mean a data migration path
  for existing deployments. Starting on an image that already has the
  extension *available* (but not enabled) costs nothing today and removes
  that future migration entirely - enabling it later is a single
  `CREATE EXTENSION IF NOT EXISTS vector;` statement, run as an Alembic
  migration when the AI/RAG layer needs it.
- **Schema management:** Alembic, colocated at `backend/alembic/` because
  its `env.py` needs direct import access to the SQLAlchemy models and the
  app's own settings (single source of truth for the connection string).
  `alembic revision --autogenerate` / `alembic upgrade head` from
  `backend/`.
- **Bootstrap scripts:** `database/init/` holds SQL that runs once when the
  Postgres container's data volume is first created (Docker's
  `docker-entrypoint-initdb.d` convention) - reserved for infrastructure-
  level setup, not schema, which stays in Alembic.
- The M1 `companies` table is managed by Alembic. It includes nullable source
  and source-company identity fields so imported issuers can be upserted
  without mixing ticker identity across exchanges. Company Intelligence and
  screening use the existing table without a separate screening table.

## 7. Future AI/RAG integration strategy

The architecture is built so RAG can be added without a rewrite:

1. **Vector storage:** `pgvector` is already present in the Postgres image.
   Enabling it is one migration (`CREATE EXTENSION vector`) plus one or more
   tables with a `vector` column (e.g. `document_chunks.embedding`).
2. **Isolation:** AI-assisted logic will live in its own service module
   (e.g. `app/services/ai/`), never mixed into deterministic financial
   service modules. A valuation calculation will never have an implicit
   dependency on an LLM call - if AI-derived data feeds into a financial
   calculation, it must be materialized as an explicit, inspectable input
   (e.g. a stored, versioned assumption), not fetched live mid-calculation.
3. **API surface:** AI features get their own endpoints/routers under
   `api/v1/endpoints/` (e.g. `ai_deal_analyst.py`), following the same
   handler → service pattern as everything else - no special-casing in the
   routing layer.
4. **Provider abstraction:** when an LLM provider is chosen, it will sit
   behind a thin interface in the AI service module, so the provider can be
   swapped without touching callers.
5. **No chatbot-for-its-own-sake:** per the project's engineering
   constraints, no AI functionality is being scaffolded speculatively in
   Phase 0. The isolation described above is structural preparation, not a
   placeholder feature.

## 8. M1 verification

Performed during this phase, in the development environment:

- Frontend: `npm run build` and TypeScript project build (`tsc -b`) both
  succeed with no errors.
- Backend: the complete pytest suite covers Company, screening, validation,
  pagination, conflict, and not-found behavior.
- Backend: started with `uvicorn` and manually verified over HTTP:
  - `GET /` → `200`, service metadata.
  - `GET /api/v1/health` → `200`, `{"status": "ok"}` (no DB dependency).
  - `GET /api/v1/health/db` → correctly surfaces a `500` with a clean JSON
    error body when the database is unreachable/misconfigured (verified
    against a Postgres instance without the `dealroom` role provisioned),
    confirming the exception-handling path works end-to-end.
- Docker Compose runs PostgreSQL on host port 5433 and container port 5432.
  The idempotent `python -m app.db.seed` command imports the checked-in real
  metadata snapshot after removing legacy synthetic rows.

## 9. Multi-user / auth readiness

No authentication is implemented in M1. The design keeps this cheap to
add later:

- The API is already versioned (`/api/v1`) and structured around FastAPI
  dependencies (`api/deps.py`), so an `get_current_user` dependency can be
  introduced and applied per-router without restructuring existing code.
- The database strategy (Alembic-managed schema) means a `users` table and
  ownership/foreign-key columns on future domain tables can be added as a
  normal migration.
- CORS is already configured explicitly (`core/config.py`,
  `cors_origins`), rather than left wide open, so tightening it further for
  authenticated requests is a config change, not a structural one.
