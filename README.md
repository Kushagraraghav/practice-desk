# Practice Desk

**Live Demo:** Not deployed yet. No live URL is claimed.

**Synthetic Demo Accounts:**

| Role | Email | Password |
|---|---|---|
| Apex Firm Owner | `owner.a@practicedesk.example` | `DemoPass123!` |
| Juniper + Cedar Accountant | `alice.a@practicedesk.example` | `DemoPass123!` |
| Meridian Accountant | `bob.a@practicedesk.example` | `DemoPass123!` |
| Juniper Client User | `client.juniper@practicedesk.example` | `DemoPass123!` |
| Separate Firm Owner | `owner.b@practicedesk.example` | `DemoPass123!` |

A multi-tenant SaaS platform for accounting practices to organize client workspaces, ingest PDF/PNG/JPEG documents, run native extraction and lazy OCR, inspect structured invoices and tables with provenance, and run evidence-grounded Q&A with authorized page citations.

---

## Problem Statement

Accounting firms manage sensitive invoices, GST registers, service notices, and long vendor agreements across many clients. Practice Desk keeps firms and client workspaces strictly isolated on the backend, prevents duplicate ingestion via `SHA-256` content hashing, isolates broken files, preserves structured tables and invoice line-item totals (`Null` vs. `0` without mutating printed totals), and grounds natural-language answers in `READY`-only documents with verifiable page citations.

---

## Features

- **Multi-Tenancy & RBAC**: Firms, `OWNER`/`ADMIN`/`ACCOUNTANT`/`CLIENT_USER` roles, client workspaces, and explicit client assignments enforced on every backend endpoint.
- **Client Switching**: Active firm & client workspace displayed in the header/sidebar; switching clears chat context, search state, and evidence panels.
- **Async Upload & SHA-256 Deduplication**: Single and batch upload (`PDF`, `PNG`, `JPEG`), extension/MIME/magic-byte validation, `(client_workspace_id, sha256)` unique constraint, non-blocking `202 Accepted` returning `document_id` + `job_id`.
- **Stage-Tracked Background Jobs**: `QUEUED` -> `PROCESSING` (`EXTRACTION` -> `STRUCTURING` -> `INDEXING`) -> `READY` | `FAILED`, bounded retries, startup recovery, and strict failure isolation.
- **Native PDF + Lazy Orientation-Aware OCR**: `PyMuPDF` native extraction first; lazy-loaded `rapidocr-onnxruntime` (`concurrency = 1`) only on scanned/image/low-text pages, with 0/90/180/270° rotation detection and explicit `needs_review` warnings for low-confidence/handwritten regions.
- **Tables, Invoices & Null vs. Zero**: Coordinate-based table parsing (including multi-page GST registers), distinct supplier/manufacturer/bill-to fields, SQL `NULL` for absent values, and `calculated_row_total` vs. `displayed_total` mismatch warnings.
- **Extraction Inspector & JSON Export**: Inspect page transcriptions, structured tables, invoices, line items, warnings, and provenance, or download full extraction JSON.
- **Hybrid RAG, Gemini Synthesis & Citations**: Structure-aware chunking, `pgvector` `VECTOR(384)` `.cosine_distance()` + lexical BM25 RRF (`READY`-only), prompt-injection fencing, honest `"Not found in the indexed documents."` fallback, and authorized `Document — Page N` citation viewer.
- **Cache & Index Versioning**: Bounded LRU+TTL cache keyed by `(firm_id, client_workspace_id, normalized_query, filters, index_version, retrieval_version, embedding_version, llm_model)` returning `HIT`/`MISS`.

---

## Technology Stack

- **Frontend**: React 19, Vite 6, TypeScript, Lucide Icons
- **Backend**: Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2
- **Database**: PostgreSQL + `pgvector` (`VECTOR(384)`)
- **Document Processing**: `PyMuPDF` (`fitz`), `Pillow`, lazy-loaded `rapidocr-onnxruntime`
- **LLM**: Configurable Gemini REST API (`GEMINI_API_KEY`, `GEMINI_MODEL`)

---

## Prototype vs. Recommended Production Architecture

- **Implemented Prototype**: Single FastAPI web/worker instance (`WORKER_CONCURRENCY=1`, `OCR_MAX_CONCURRENCY=1`), in-process `asyncio.Queue` backed by `document_jobs`, private local storage (`STORAGE_ROOT`, **ephemeral on free container hosts**), 384-dim deterministic feature-hashed vectors + lexical RRF (<50 MB RAM search footprint), and in-process LRU+TTL cache.
- **Render Runtime Dependencies**: Docker installs `backend/requirements-lite.txt` only. OCR is lazy-loaded on the first scanned page, uses a single OCR engine/thread, and extraction persists one page at a time. The deployment does not install PyTorch, Transformers, or sentence-transformers.
- **Recommended Production Architecture** (detailed in [HLD/README.md](HLD/README.md)): Private S3/R2 object storage with SSE-KMS, Redis + Celery/RQ splitting lightweight text queues from autoscaling OCR worker pools, dedicated dense bi-encoder + cross-encoder reranker, distributed Redis cache, and OpenTelemetry/Prometheus alerts.

---

## Repository Structure

```text
.
├── backend/
│   ├── alembic/                  # Database migrations
│   ├── app/
│   │   ├── api/                  # Auth, firms, clients, documents, search/chat, health
│   │   ├── extraction/           # PyMuPDF, lazy RapidOCR, coordinate table & invoice parsers
│   │   ├── models/               # 16 SQLAlchemy models (tenancy, docs, extraction, RAG)
│   │   ├── schemas/              # Pydantic v2 request/response contracts
│   │   ├── search/               # Chunker, 384-d embeddings, pgvector/hybrid retriever, cache, LLM
│   │   ├── security/             # bcrypt, JWT, WorkspaceContext RBAC
│   │   ├── services/             # Validation, SHA-256 storage, upload ingestion
│   │   └── workers/              # In-process background JobRunner + retries
│   ├── tests/                    # Automated unit, RBAC, extraction, RAG & pgvector tests
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/                     # React + Vite + TypeScript SPA
├── evaluation/                   # 10-check repeatable evaluation runner & report
├── scripts/                      # API fixture loader (seed_fixtures.py)
├── HLD/                          # High-Level Design & architecture diagrams
├── LLD/                          # Low-Level Design, schema, API & sequence diagrams
├── UBI_SDE_Dense_Demo_Fixtures/  # Intact demo fixtures
├── .env.example                  # Placeholder environment variables
├── render.yaml                   # Render backend blueprint
└── IMPLEMENTATION_PLAN.md        # Phased engineering roadmap
```

---

## Prerequisites & Environment Variables

- Python 3.12+
- Node.js 20+ & npm
- PostgreSQL 15+ with `pgvector` extension (for production / PostgreSQL integration tests)

Copy `.env.example` to `.env` (never commit `.env` or secrets):

- `DATABASE_URL`: PostgreSQL URL (`postgresql+psycopg://...`)
- `TEST_DATABASE_URL`: Optional PostgreSQL URL for `test_pgvector_integration.py`
- `SECRET_KEY`: Random secret (>= 32 bytes)
- `CORS_ORIGINS`: Exact frontend origin(s), e.g. `https://your-app.vercel.app`
- `STORAGE_ROOT`: Private storage directory (prototype default `./storage`)
- `GEMINI_API_KEY` & `GEMINI_MODEL`: Server-side Gemini configuration (default `gemini-2.5-flash`)
- `VITE_API_BASE_URL` (in `frontend/.env` or Vercel): **Build-time variable** baked into the Vite bundle; changing it requires rebuilding/redeploying the frontend.

---

## Local Setup & Commands

### Database & Backend

```bash
cd backend
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

*(Note: Background processing runs inside the FastAPI worker loop (`WORKER_CONCURRENCY=1`) launched during app lifespan.)*

### Frontend

```bash
cd frontend
npm install
npm run dev        # Development server on http://localhost:5173
npm run build      # Type-check + production bundle
```

### Tests & PostgreSQL Integration Test

```bash
cd backend
pytest -v
```

To run the real PostgreSQL + `pgvector` `.cosine_distance()` integration test (not faked with SQLite):

```bash
TEST_DATABASE_URL=postgresql+psycopg://user:pass@host:5432/dbname pytest -v tests/test_pgvector_integration.py
```

### Fixture Loading & Repeatable Evaluation

```bash
# Load UBI_SDE_Dense_Demo_Fixtures via HTTP upload API against a running backend:
python scripts/seed_fixtures.py --base-url http://localhost:8000

# Run the 10-check repeatable evaluation suite and regenerate evaluation/EVALUATION_REPORT.md:
python evaluation/run_evaluation.py
```

---

## Deployment Notes

- **Backend (Render)**: Deploy `backend/Dockerfile` (`render.yaml`). Set `ENVIRONMENT=production`, high-entropy `SECRET_KEY`, managed PostgreSQL `DATABASE_URL` (with `vector` extension enabled), `GEMINI_API_KEY`, `GEMINI_MODEL`, and exact `CORS_ORIGINS`.
- The Docker image uses `requirements-lite.txt`; local tests/development may continue to install `requirements.txt`.
- **Frontend (Vercel)**: Set root directory to `frontend`, configure `VITE_API_BASE_URL` to the deployed Render URL **before** building (Vercel build-time variable), and include `frontend/vercel.json` SPA rewrites.

---

## API & Output Contract Summary

- `POST /api/firms/{firm_id}/clients/{ws_id}/documents/upload` -> `202 Accepted` `{ items: [{ document_id, job_id, sha256, status, deduplicated }] }`
- `GET .../documents/{id}/extraction[?download=true]` -> `{ document, extraction, pages, invoices, warnings }`
- `POST .../search` -> `{ query, cache_status: "HIT"|"MISS", index_version, evidence: [...] }` + `X-Cache` header
- `POST .../chat` -> `{ id, session_id, role, content, cache_status, index_version, llm_status, evidence: [...] }`
- `GET .../citations/{citation_id}` -> authorized citation metadata + protected `page_image_path`

---

## Known Limitations

1. Prototype uses local container disk (`STORAGE_ROOT`) which is ephemeral across container restarts; production requires S3/R2.
2. Prototype uses deterministic 384-dim feature-hashed embeddings + lexical BM25 RRF to operate reliably within 512 MB RAM without PyTorch.
3. Dense cursive handwriting on scanned pages is flagged with `needs_review` warnings rather than guessed.

---

## Security & AI Disclosure

- All tenant checks (`firm_id`, `client_workspace_id`, role/assignments) are enforced server-side on every endpoint.
- Raw storage paths/URLs are never exposed; all evidence previews stream through authorized API routes.
- Built with AI engineering assistance (Gemini) for architecture, code authoring, and verification; all tests and evaluation checks were executed directly in this workspace.
