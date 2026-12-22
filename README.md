# DealRoom AI

An M&A Deal Intelligence & Execution OS for investment banking / M&A
workflows, covering the deal lifecycle end to end:

```
Target Screening → Company Intelligence → Financial Analysis →
Comparable Companies → Valuation → Deal Modeling → Synergy Simulation →
Due Diligence → AI Deal Analyst → Deal Outputs
```

**Status: M1.6 - a repeatable real company universe, Company Intelligence, and
deterministic Target Screening are implemented.** Later workflow stages remain
placeholders. See
[`docs/architecture/initial-architecture.md`](docs/architecture/initial-architecture.md)
for the architectural write-up and the planned AI/RAG integration boundaries.

## Architecture at a glance

A **modular monolith**, not microservices:

- **Frontend** - React + TypeScript, built with Vite. Talks to the backend
  over a JSON HTTP API. No server-side rendering, no framework coupling to
  the backend.
- **Backend** - FastAPI (Python), organized in layers: API routes → services
  (business logic) → data access (SQLAlchemy). Deterministic financial
  computation (pandas/numpy) is isolated from anything AI-related.
- **Database** - PostgreSQL, managed with SQLAlchemy + Alembic migrations.
  The Postgres image already ships `pgvector` so the AI/RAG layer can enable
  it with a single `CREATE EXTENSION` later, with no infrastructure change.

```
frontend (React/Vite) --HTTP/JSON--> backend (FastAPI)
                                         |
                                services (business logic)
                                         |
                                 db session (SQLAlchemy)
                                         |
                                   PostgreSQL (+ pgvector, later)
```

## Technology stack

| Layer | Technology |
|---|---|
| Frontend | React, TypeScript, Vite |
| Backend | Python, FastAPI, Pydantic, SQLAlchemy, Alembic |
| Database | PostgreSQL (pgvector-ready) |
| Financial computation | Python, pandas, NumPy (deterministic, no LLM) |
| Testing | pytest (backend) |
| Dev infrastructure | Docker Compose (database only), `.env`-based config |

## Repository structure

```
.
├── frontend/                    React + TypeScript + Vite app
│   ├── src/
│   │   ├── lib/api.ts            Thin fetch wrapper for the backend API
│   │   ├── App.tsx                Minimal shell (workflow stage list, backend status)
│   │   └── ...
│   └── .env.example
├── backend/                     FastAPI application
│   ├── app/
│   │   ├── main.py                App entry point: wiring only, no business logic
│   │   ├── core/                  Config (env-driven settings) and exception handling
│   │   ├── api/                   Route handlers (v1), thin - delegate to services
│   │   ├── services/               Company, screening, universe import, SEC ingestion
│   │   ├── schemas/                 Company, screening, financial, SEC API contracts
│   │   ├── models/                   Company + financial-domain SQLAlchemy ORM models
│   │   ├── integrations/sec/          SEC EDGAR client/parser (M2.2A, see docs)
│   │   └── db/                        Engine/session management, declarative base, seed/ingest CLIs
│   ├── alembic/                 Database migrations (Alembic)
│   ├── tests/                   pytest suite (incl. tests/fixtures/sec/)
│   ├── requirements.txt / requirements-dev.txt
│   └── .env.example
├── database/                    DB bootstrap concerns (Docker init scripts)
│   ├── init/                      SQL run once when the Postgres container is created
│   └── migrations/                 Pointer doc - real migrations live in backend/alembic
├── data/
│   ├── reference/                 Real company-universe snapshot (M1.6)
│   └── raw-sec/                   Gitignored raw SEC response cache (M2.2A, dev-only)
├── docs/
│   └── architecture/{initial-architecture,sec-ingestion}.md
├── docker-compose.yml           Postgres (with pgvector) for local development
└── .gitignore
```

## Running locally

### Prerequisites

- Node.js 20+ and npm
- Python 3.12+
- Docker Desktop (for PostgreSQL) - or a local PostgreSQL 16 instance if you
  prefer not to use Docker

### 1. Database

```bash
docker compose up -d db
```

This starts PostgreSQL 16 (with the `pgvector` extension available, not yet
enabled) on `localhost:5433`, using the credentials in
[`docker-compose.yml`](docker-compose.yml) (`dealroom` / `dealroom` -
local-only development defaults, not real secrets). Host port 5433 (rather
than Postgres's default 5432) is used because 5432 may already be bound by
a separate, unrelated local PostgreSQL install; the container's internal
port is unaffected.

### 2. Backend

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS/Linux
pip install -r requirements-dev.txt
copy .env.example .env        # cp on macOS/Linux
uvicorn app.main:app --reload
```

The API is served at `http://localhost:8000`. Check it with:

```bash
curl http://localhost:8000/api/v1/health
curl http://localhost:8000/api/v1/health/db   # requires the database to be running
```

Apply database migrations:

```bash
alembic upgrade head
```

Load the checked-in real company universe (safe to run repeatedly):

```bash
python -m app.db.seed
```

The seed command imports `data/reference/companies.csv`, removes the five
legacy synthetic rows, and upserts by source identity. To refresh the snapshot
from its documented public metadata sources, run
`python -m app.db.refresh_company_universe` from `backend/`, then run the seed
command. The snapshot contains approximately 500 real public issuers and
metadata only; it does not contain financial data.

### 3. Frontend

```bash
cd frontend
npm install
copy .env.example .env        # cp on macOS/Linux
npm run dev
```

The app is served at `http://localhost:5173` and expects the backend at the
URL in `frontend/.env` (`VITE_API_URL`, default `http://localhost:8000`).

Current M1 functionality is limited to the Company API, Company Intelligence,
Target Screening, and Company Detail pages. Imported provenance is preserved
through `source` and `source_company_id`.

### 4. Tests

```bash
cd backend
pytest
```

## Target Screening API

Target Screening is a deterministic filter over the existing `companies`
table. Use `POST /api/v1/companies/screen` with a JSON body such as:

```json
{
  "criteria": {
    "country": "US",
    "sector": "Health Care",
    "is_public": true
  },
  "page": 1,
  "page_size": 20
}
```

Supported criteria are `legal_name` (case-insensitive partial match),
`ticker`, `country`, `sector`, `industry` (case-insensitive exact matches),
and `is_public` (`true`, `false`, or `null` for either). Supplied criteria are
combined with AND logic. The response includes matching `items`, `total`,
`page`, `page_size`, `pages`, and the normalized `criteria` used for the
screen. A match is a transparent criteria match, not an investment
recommendation.

## M2.1 Financial Data Foundation

M2.1 adds only the normalized PostgreSQL foundation for future financial
statement data. The relationship is:

```text
Company
  -> Financial Period
      -> Financial Statement
          -> Financial Value -> Financial Line Item
```

Periods store actual fiscal dates and annual/quarterly labels. Statements
store extensible statement types and required source provenance. Line items
are identified by statement type and stable concept code. Values use precise
database numerics and preserve currency, unit, scale, reported/derived type,
and optional value-level provenance.

M2.1 intentionally does not ingest financial data, expose a financial API or
UI, calculate metrics, or implement valuation. Those belong to later M2
increments.

## M2.2A SEC EDGAR Ingestion (5-Company Pilot)

M2.2A adds a SEC EDGAR ingestion adapter (`backend/app/integrations/sec/`)
and proves it end-to-end against **5 real companies** (Apple, Microsoft,
Amazon, JPMorgan Chase, Coca-Cola) - writing into the exact same M2.1
tables, with no schema changes. **This is a pilot, not production coverage
of the 499-company universe** - see
[`docs/architecture/sec-ingestion.md`](docs/architecture/sec-ingestion.md)
for the full architecture, canonical line-item mapping, period-handling
policy, provenance strategy, idempotency design, how to run the pilot
(`python -m app.db.ingest_sec_pilot`), and known SEC/XBRL limitations.

## Configuration

All configuration is via environment variables, loaded from a local `.env`
file (never committed - see `.env.example` in `backend/` and `frontend/`).
The repository contains only documented local-development defaults; production
secrets and production API/database URLs must be supplied through environment
variables.

## Development principles

- Frontend and backend are fully decoupled, communicating only over HTTP.
- Business logic lives in `app/services/`, never directly in route handlers.
- Financial calculations are deterministic Python (pandas/NumPy) and never
  depend on an LLM.
- AI-assisted functionality (once built) will live in its own service layer,
  isolated from deterministic financial computation.
- Database access is isolated in `app/db/`; services depend on a session,
  never on SQLAlchemy engine/connection details directly.
- The architecture assumes multi-user access and authentication will be
  added later, without requiring a rewrite.

## Deploying

The production stack is `docker-compose.prod.yml`: Postgres (pgvector), the API (migrations run on start, no auto-reload) and an nginx web container that serves the built site and forwards `/api` to the API on the same origin. CI (`.github/workflows/ci.yml`) runs the backend tests and the frontend build.

```bash
cp .env.production.example .env.production      # fill in POSTGRES_PASSWORD, JWT_SECRET, CORS_ORIGINS and your API keys
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
docker compose -f docker-compose.prod.yml exec backend python -m app.db.seed   # first deploy only: loads the company universe
```

- Terminate HTTPS in front of the `web` service (platform load balancer or reverse proxy) and forward `X-Forwarded-Proto`. Login cookies are marked `Secure`, so the site will not keep a login over plain HTTP.
- `JWT_SECRET` is mandatory in production; the API refuses to start login without it. Keep real API keys only in `.env.production` or the host's secret store, never in git.
- Back up the `dealroom_prod_db` and `dealroom_documents` volumes.
- The DealRoom workspace (deals, documents) is shared, so it is limited to `DEALROOM_TEAM_EMAILS`; left empty, nobody gets in. Register those accounts yourself straight after deploying, because emails are not verified. Portfolio AI data is separate per user.
- The whole site is behind login: Portfolio AI, the Algorithm Lab and the DealRoom workspace all require an account (the API returns 401 otherwise). Anyone can register; if you want invite-only access, restrict `/api/v1/auth/register` at your proxy.

### Free demo hosting (Neon + Render + Vercel)

1. Push this repository to GitHub.
2. Neon: create a free project and copy its connection string.
3. Render: New > Blueprint, pick the repository (`render.yaml`). Enter `DATABASE_URL` (the Neon string), your API keys and `DEALROOM_TEAM_EMAILS`.
4. If Render gave the service a different address than `https://dealroom-api.onrender.com`, put that address in `frontend/vercel.json`.
5. Vercel: import the repository with `frontend` as the root directory.
6. Set `CORS_ORIGINS` on Render to the Vercel address.

Limits: the backend sleeps after 15 idle minutes, uploaded documents are lost when it restarts, and the rate limit is only a basic brake.
