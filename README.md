# Practice Desk

Live Demo: [https://practice-desk-five.vercel.app](https://practice-desk-five.vercel.app)<br>
Backend API: [https://practice-desk-4mw4.onrender.com](https://practice-desk-4mw4.onrender.com)<br>
Public Repository: [https://github.com/Kushagraraghav/practice-desk](https://github.com/Kushagraraghav/practice-desk)

The frontend and backend health endpoints were reachable during the final readiness check. This confirms endpoint availability only; it is not an end-to-end workflow test. The live backend currently reports `ENVIRONMENT=development` from `/health`, while the Render blueprint specifies `production`; reconcile that Render setting before relying on production-mode validation.

## Synthetic Demo Accounts

Select **Initialize Demo Firms** on the login screen to create or refresh the fictional accounts below. The shared demo password is `DemoPass123!`.

| Role | Email |
|---|---|
| Apex Firm Owner | `owner.a@practicedesk.example` |
| Juniper + Cedar Accountant | `alice.a@practicedesk.example` |
| Meridian Accountant | `bob.a@practicedesk.example` |
| Juniper Client User | `client.juniper@practicedesk.example` |
| Separate Firm Owner | `owner.b@practicedesk.example` |

## Overview

Practice Desk is a multi-tenant accounting-practice prototype for organizing client workspaces, extracting information from PDF and image documents, inspecting structured results with provenance, and asking questions grounded in authorized documents.

## Problem

Accounting teams review invoices, registers, notices, and agreements across multiple clients. Practice Desk keeps client data scoped to firm and workspace, preserves document evidence, and supports grounded search and Q&A without treating extraction or model output as a substitute for source documents.

## Features

- Firm membership, roles, client workspaces, and assignment-based access control.
- PDF, PNG, and JPEG upload with validation, SHA-256 deduplication, and background job status.
- Native selectable-text PDF extraction; lazy OCR for scanned or image pages.
- Page-by-page extraction and persistence, with explicit release of image resources.
- Table and invoice inspection, warnings, and source provenance.
- Workspace-scoped hybrid lexical/vector retrieval over `READY` documents.
- Remote Gemini synthesis with evidence citations and an honest no-answer response.
- In-process bounded query cache with workspace/index-version scoping.

## Technology Stack

- **Frontend:** React 19, Vite 6, TypeScript.
- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic.
- **Database:** PostgreSQL with `pgvector`; SQLite is available for local development and tests.
- **Documents:** PyMuPDF, Pillow, and lazy RapidOCR/ONNX Runtime.
- **Embeddings:** deterministic feature hashing, dimension 384 (`fhash-v1`); no local embedding model.
- **LLM:** Gemini REST API; generation is remote, not a local model.

## Deployed Prototype vs. Recommended Production Architecture

**Deployed free-tier prototype:** one Uvicorn worker, an in-process background queue, `WORKER_CONCURRENCY=1`, `OCR_MAX_CONCURRENCY=1`, page-by-page extraction, local private container storage, deterministic 384-dimensional hash embeddings plus lexical retrieval, and an in-process cache. Local container storage is ephemeral and is not durable across container replacement. The Docker image installs `backend/requirements-lite.txt`; it does not install PyTorch or sentence-transformers.

**Recommended production architecture:** the [HLD](HLD/README.md) describes private durable object storage, external queues and separately scaled workers, stronger embedding/reranking options, distributed caching, and observability. These are recommendations, not services used by the deployed prototype.

No memory, latency, throughput, or load benchmarks are claimed; those require measurement on the target deployment.

## Repository Structure

```text
.
├── backend/
│   ├── alembic/                 # Database migrations
│   ├── app/                     # API, extraction, search, models, services, worker
│   ├── tests/                   # Backend tests
│   ├── Dockerfile
│   ├── requirements-lite.txt    # Lightweight container runtime dependencies
│   └── requirements.txt         # Development/test dependencies
├── evaluation/
│   ├── EVALUATION_REPORT.md
│   ├── evaluation_results.json
│   └── run_evaluation.py
├── frontend/
│   ├── src/
│   ├── package.json
│   └── vercel.json
├── HLD/README.md
├── LLD/README.md
├── scripts/seed_fixtures.py
├── .env.example
├── .gitignore
├── README.md
├── render.yaml
└── REQUIREMENTS_CHECKLIST.md
```

The demo fixture package is not tracked in this repository. Obtain it separately from the assignment materials and extract it at the repository root as `UBI_SDE_Dense_Demo_Fixtures/` before running fixture-dependent tests, fixture loading, or evaluation.

## Environment Variables

The source of truth is [`backend/app/config.py`](backend/app/config.py). Values below describe application defaults; deployment settings may override them.

| Variable | Purpose / default |
|---|---|
| `APP_NAME`, `ENVIRONMENT`, `DEBUG` | Application identity and runtime mode; `Practice Desk`, `development`, `false`. |
| `DATABASE_URL`, `TEST_DATABASE_URL` | Application database (local default is SQLite); optional PostgreSQL test database. |
| `SECRET_KEY`, `ALGORITHM`, `ACCESS_TOKEN_EXPIRE_MINUTES` | JWT signing configuration; use a high-entropy secret in deployment. |
| `CORS_ORIGINS` | Comma-separated exact allowed origins; local default is `http://localhost:5173`. |
| `STORAGE_ROOT` | Private local storage directory; default `./storage`. |
| `MAX_UPLOAD_MB`, `MAX_DOCS_PER_WORKSPACE`, `MAX_PAGES_PER_PDF` | Upload and document limits; defaults `25`, `50`, and `200`. |
| `WORKER_CONCURRENCY`, `OCR_MAX_CONCURRENCY`, `JOB_MAX_RETRIES`, `OCR_ENABLED` | Processing controls; defaults `1`, `1`, `3`, and `true`. |
| `EMBEDDING_DIM`, `EMBEDDING_VERSION`, `RETRIEVAL_VERSION` | Retrieval versioning; defaults `384`, `fhash-v1`, and `hybrid-rrf-v1`. |
| `CACHE_MAX_ENTRIES`, `CACHE_TTL_SECONDS` | In-process cache bounds; defaults `256` and `300`. |
| `GEMINI_API_KEY`, `GEMINI_MODEL`, `LLM_TIMEOUT_SECONDS` | Server-side Gemini access; default model `gemini-flash-latest`, timeout `30` seconds. |
| `DEMO_MODE`, `DEMO_PASSWORD` | Synthetic demo initialization; defaults `true` and `DemoPass123!`. |
| `VITE_API_BASE_URL` | Frontend build-time API URL; deployed demo value is `https://practice-desk-4mw4.onrender.com`. |

Copy `.env.example` to `backend/.env` for local backend configuration and set only placeholder values appropriate to your machine. Never commit `.env`, database credentials, `SECRET_KEY`, or `GEMINI_API_KEY`. Set `VITE_API_BASE_URL` in `frontend/.env.local` for local development or in Vercel's build environment for deployment.

## Local Setup

Prerequisites: Python 3.12+, Node.js 20+, and npm.

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

For the frontend, create `frontend/.env.local` with `VITE_API_BASE_URL=http://localhost:8000`, then run:

```powershell
cd frontend
npm ci
npm run dev
```

## Database Setup

For PostgreSQL, install PostgreSQL and `pgvector`, configure `DATABASE_URL`, and ensure the database role can create the extension. The application migration setup creates the extension when connecting to PostgreSQL; it can also be created explicitly:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

Then run `alembic upgrade head` from `backend/`. The search model and database vector column both use 384 dimensions. The real PostgreSQL integration test requires `TEST_DATABASE_URL` (or a PostgreSQL `DATABASE_URL`).

## Tests

With the fixture package in place:

```powershell
cd backend
python -m pytest -v
```

The PostgreSQL/pgvector integration test is skipped when no PostgreSQL test URL is configured. SQLite unit/API tests do not verify PostgreSQL's actual vector operator.

Frontend production build:

```powershell
cd frontend
npm run build
```

## Fixture Loading

The loader uses the normal application API and document-processing pipeline; it does not insert known answers or bypass extraction. With the backend running, use:

```powershell
python scripts/seed_fixtures.py --base-url http://localhost:8000
```

Optional arguments include `--email`, `--password`, and `--firm-name`. The loader expects the separately supplied `UBI_SDE_Dense_Demo_Fixtures/` directory at the repository root.

## Evaluation

The repeatable evaluation runner exercises extraction, OCR, tables, retrieval, no-answer behavior, deduplication, failure isolation, cache invalidation, and tenant access. It runs locally against an isolated SQLite database and writes `evaluation/EVALUATION_REPORT.md` and `evaluation/evaluation_results.json`.

```powershell
python evaluation/run_evaluation.py
```

The recorded report is local evaluation evidence, not a live-production workflow test.

## Example Questions

- What is the claim deadline for a delayed temperature-controlled shipment?
- What supplier and line items are shown on the selected invoice?
- Which rows and totals appear in the GST register?
- Is a requested identifier present in the indexed documents?

Answers should be checked against their cited source pages.

## API Contract Summary

- `GET /health` and `GET /ready`: database health/readiness checks.
- `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/demo/initialize`: account and synthetic demo setup.
- `POST /api/firms/{firm_id}/clients/{client_workspace_id}/documents/upload`: `202 Accepted` upload response with document/job identifiers.
- `GET /api/firms/{firm_id}/clients/{client_workspace_id}/documents/{document_id}/extraction`: extraction, page, invoice, and warning data; `?download=true` supports JSON export.
- `POST /api/firms/{firm_id}/clients/{client_workspace_id}/search`: workspace-scoped evidence, cache status, and index version.
- `POST /api/firms/{firm_id}/clients/{client_workspace_id}/chat`: grounded response and evidence citations.
- `GET /api/firms/{firm_id}/clients/{client_workspace_id}/citations/{citation_id}`: authorized citation metadata and protected relative paths for page image/download endpoints.

See the OpenAPI page at `/docs` on a running backend for the full request/response schemas.

## Deployment

- **Frontend:** [Vercel](https://practice-desk-five.vercel.app), configured with `VITE_API_BASE_URL=https://practice-desk-4mw4.onrender.com`; `frontend/vercel.json` supplies the SPA rewrite.
- **Backend:** [Render](https://practice-desk-4mw4.onrender.com), configured by [`render.yaml`](render.yaml) to build `backend/Dockerfile` and install the lightweight requirements.
- **Database:** Neon PostgreSQL with `pgvector` enabled. The live `/health` endpoint reported the database connected and `pgvector=true` during the readiness check.
- Never put secrets in frontend build variables. Keep Gemini credentials server-side.

The live frontend returned HTTP 200; backend `/health` and `/ready` returned HTTP 200. No user login, upload, or chat workflow was run against the live deployment during this readiness pass.

## Security

- Tenant and workspace authorization is enforced by backend dependencies and scoped queries.
- Evidence and document endpoints re-check access; raw filesystem paths are not returned.
- Uploaded binaries are stored privately under `STORAGE_ROOT`; the prototype's container storage is ephemeral.
- Production requires a generated high-entropy `SECRET_KEY`, exact `CORS_ORIGINS`, and server-side database/Gemini secrets.
- Do not treat synthetic demo accounts or locally stored files as suitable for real client records.

## HLD / LLD

- [High-Level Design](HLD/README.md): prototype/production boundary, architecture, flows, security, scaling concerns, dependencies, storage, and cost trade-offs.
- [Low-Level Design](LLD/README.md): schema, API contracts, authorization, retries, idempotency, extraction, retrieval, cache, and citation sequence.

## Known Limitations

- Render's local container filesystem is ephemeral; the prototype does not provide durable object storage.
- Feature-hash embeddings are lightweight and deterministic, but may be less effective than a trained dense model for semantic paraphrases.
- Dense handwriting can be uncertain; OCR warnings are surfaced instead of guessing.
- No memory, latency, throughput, or load-test measurements are included.
- Live `/health` currently reports `ENVIRONMENT=development` although `render.yaml` specifies `production`; verify/sync the Render service setting.
- The PostgreSQL integration test was not run locally without a test database URL.

## AI / Tool Disclosure

The project was developed with AI-assisted coding and review tools. Gemini is also used at runtime through its remote REST API for grounded answer generation; no local generative model is loaded. Retrieved documents and user queries are sent to the configured remote Gemini service when synthesis is enabled. Review the project and provider terms before using real client data.
