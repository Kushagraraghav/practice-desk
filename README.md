# Practice Desk

**Practice Desk** is a multi-tenant SaaS platform for accounting practices to manage client workspaces, ingest accounting and legal documents, run selective OCR and structure-preserving extraction, inspect provenance and warnings, and ask evidence-backed natural-language questions while maintaining strict firm and client-workspace isolation.

---

## Reviewer Quick Start

### Live Demo

https://practice-desk-five.vercel.app

### Backend API

https://practice-desk-4mw4.onrender.com

### Public Repository

https://github.com/Kushagraraghav/practice-desk

> The public demo uses free-tier infrastructure and may require a short cold start after inactivity.

### Synthetic Demo Accounts

Select **Initialize Demo Firms** on the login screen if the synthetic demo environment has not already been initialized.

Shared demo password:

```text
DemoPass123!
```

| Role | Email | Scope |
|---|---|---|
| Apex Firm Owner | `owner.a@practicedesk.example` | Firm A owner |
| Juniper + Cedar Accountant | `alice.a@practicedesk.example` | Juniper + Cedar |
| Meridian Accountant | `bob.a@practicedesk.example` | Meridian only |
| Juniper Client User | `client.juniper@practicedesk.example` | Juniper only |
| Separate Firm Owner | `owner.b@practicedesk.example` | Independent Firm B |

### Recommended Reviewer Flow

1. Open the live demo.
2. Initialize the synthetic demo firms if required.
3. Sign in as `owner.a@practicedesk.example`.
4. Open **Juniper Transit**.
5. Upload or inspect the supplied accounting documents.
6. Observe document processing status.
7. Open the Extraction Inspector and review transcription, structured data, warnings, tables and provenance.
8. Ask an evidence-backed question about Juniper.
9. Switch to **Meridian Venue Works**.
10. Ask:
   > Who supplied our steel, who manufactured it, and what GSTIN belongs to the manufacturer?
11. Verify that supplier and manufacturer evidence are distinguished.
12. Open a citation and verify the supporting document/page.
13. Open **Cedar Fulfilment**.
14. Ask:
   > What is the claim deadline for a delayed temperature-controlled shipment? Does the service notice state a different deadline, or does the agreement supply it?
15. Verify retrieval of the relevant agreement clause.
16. Ask an unsupported question and confirm honest no-answer behavior.
17. Optionally sign in with restricted demo identities to verify same-firm and cross-firm access-control boundaries.

---

## Architecture Summary

Practice Desk treats an accounting practice as a tenant.

Two important boundaries are enforced throughout the application:

```text
firm_id
client_workspace_id
```

Authorization is enforced server-side rather than relying on frontend visibility.

The boundaries apply to operations including:

- client workspaces
- documents
- document status
- extraction results
- original files
- structured data
- search
- chat
- citations
- exports
- cache entries

### Deployed Prototype Architecture

```text
┌─────────────────────────────┐
│       React + Vite SPA      │
│           Vercel            │
└──────────────┬──────────────┘
               │ HTTPS
               ▼
┌─────────────────────────────┐
│        FastAPI API          │
│          Render             │
├─────────────────────────────┤
│ Authentication / RBAC       │
│ Upload / Validation         │
│ Extraction / OCR            │
│ Search / Retrieval          │
│ Gemini Q&A                  │
│ Evidence / Citations        │
└───────┬─────────┬───────────┘
        │         │
        │         └──────────────► Gemini API
        │
        ▼
┌─────────────────────────────┐
│ Neon PostgreSQL + pgvector  │
│ Metadata / Jobs / Vectors   │
└─────────────────────────────┘

Local private container storage
        │
        └── uploaded document binaries

Bounded in-process worker
        │
        ├── extraction
        ├── selective OCR
        ├── structuring
        └── indexing
```

For detailed architecture:

- [`HLD/README.md`](HLD/README.md)
- [`LLD/README.md`](LLD/README.md)

---

## Technology Stack

### Frontend

- React 19
- Vite 6
- TypeScript
- Lucide Icons

### Backend

- Python 3.12
- FastAPI
- SQLAlchemy 2
- Alembic
- Pydantic v2

### Database

- Neon PostgreSQL
- pgvector
- SQLite for local/test parity where appropriate

### Document Processing

- PyMuPDF
- Pillow
- RapidOCR
- ONNX Runtime

### Retrieval

- deterministic feature-hash embeddings
- 384-dimensional vectors
- PostgreSQL pgvector
- lexical / identifier retrieval
- hybrid ranking

### LLM

- Google Gemini REST API
- deployed model: `gemini-flash-latest`

### Hosting

- Frontend: Vercel
- Backend: Render
- Database: Neon PostgreSQL

---

## Feature List

Practice Desk includes:

- multi-tenant firm isolation
- role-based access control
- client workspaces
- workspace assignments
- active firm/client context
- PDF uploads
- PNG uploads
- JPEG uploads
- batch uploads
- upload validation
- configurable file/document limits
- SHA-256 content deduplication
- same-filename/different-content handling
- asynchronous document processing
- explicit processing states
- native PDF text extraction
- selective OCR
- lazy OCR initialization
- page-by-page processing
- structured invoice extraction
- table extraction
- line-item extraction
- missing-value vs explicit-zero preservation
- displayed-total reconciliation warnings
- handwriting / ambiguity warnings
- page transcription
- provenance
- JSON export
- READY-only retrieval
- workspace-scoped retrieval
- hybrid lexical/vector search
- evidence-grounded Q&A
- Gemini synthesis
- page-level citations
- evidence viewer
- honest no-answer behavior
- query cache
- index-version invalidation
- bounded retries
- idempotent processing
- failure isolation
- synthetic reviewer accounts

---

## Supported File Types & Limits

The application supports:

| Input | Support |
|---|---|
| PDF | Yes |
| PNG | Yes |
| JPEG / JPG | Yes |

Current configurable defaults include:

| Setting | Default |
|---|---:|
| Maximum upload size | 25 MB |
| Maximum documents per workspace | 50 |
| Maximum PDF pages | 200 |
| Worker concurrency | 1 |
| OCR concurrency | 1 |
| Job retry limit | 3 |

Unsupported, oversized, corrupted or unreadable documents are rejected or moved to an explicit failure state rather than silently ignored.

---

## Extraction & OCR Strategy

Practice Desk does not OCR every document.

### Selectable-Text PDFs

For PDFs containing usable embedded text:

```text
PDF
 ↓
PyMuPDF native text extraction
 ↓
reading-order transcription
 ↓
structured extraction
```

OCR is not initialized unnecessarily.

This reduces:

- processing overhead
- OCR-induced errors
- memory consumption

### Scanned / Image Documents

When native text is insufficient:

```text
scan / image
     ↓
lazy RapidOCR initialization
     ↓
OCR
     ↓
structured extraction
```

The constrained deployment keeps OCR concurrency at:

```text
1
```

Pages are processed individually and large image resources are released as processing progresses.

### Difficult Handwriting

Ambiguous handwriting is not guessed.

Low-confidence or uncertain regions are surfaced as review warnings so the accountant can verify the original evidence.

---

## Structured Extraction

For invoices and similar documents, the extraction layer can preserve fields such as:

- vendor / supplier
- GSTIN where present
- invoice number
- date
- currency
- line-item description
- quantity
- unit price
- amount
- displayed total
- calculated line total

### Missing Values vs Zero

Practice Desk keeps these semantically different:

```text
missing value → null

explicit zero → 0
```

A missing quantity or amount is not silently converted into zero.

### Invoice Reconciliation

Displayed source totals are preserved.

If extracted rows do not reconcile with the displayed total, Practice Desk records the discrepancy rather than modifying the source value.

---

## Tables

The extraction pipeline is designed to preserve meaningful table structure, including:

- headers
- rows
- columns
- page association

This supports multi-page accounting registers and structured invoice tables.

---

## Provenance

Extracted information is linked back to its source.

Depending on the extracted element, provenance can include:

- document ID
- 1-based page number
- source text / anchor
- extraction method
- warning/review information

The UI exposes extraction results and supporting source information for inspection.

---

## Retrieval & Grounded Q&A

Practice Desk retrieves evidence only from documents that are:

```text
READY
```

Retrieval is scoped by:

```text
firm_id
client_workspace_id
```

and may additionally use document-level filters.

### Hybrid Retrieval

The deployed prototype combines:

- deterministic 384-dimensional feature-hash vectors
- pgvector similarity
- lexical retrieval
- exact identifier matching
- structure-aware chunks

Identifier matching is useful for values such as:

- GSTIN
- invoice number
- document number
- clause number

PostgreSQL deployments use pgvector for vector similarity.

Local SQLite-based tests can use the corresponding lightweight fallback behavior.

---

## Entity Role Separation

Accounting documents may contain multiple organizations with different roles.

Practice Desk avoids automatically treating them as the same entity.

Where supported by evidence, the system distinguishes:

- seller
- supplier
- distributor
- manufacturer
- bill-to party
- GST registrant

If the indexed evidence does not establish a relationship, the answer should not invent one.

---

## Honest No-Answer Behavior

If the indexed documents do not establish an answer, Practice Desk returns:

```text
Not found in the indexed documents.
```

The system does not fabricate:

- GSTINs
- supplier relationships
- manufacturer relationships
- deadlines
- bank information
- citations

---

## Evidence & Citations

Grounded answers can include:

- source document
- page number
- supporting passage
- surrounding context
- evidence navigation

Citation/evidence access is authorization checked.

Changing a document or workspace ID in the browser does not grant access to another client's evidence.

---

## Retrieval Cache

Repeated retrieval work can be reused through a bounded cache.

Cache identity includes relevant scope/version information such as:

- firm
- client workspace
- normalized query
- filters
- workspace index version
- retrieval version
- embedding version
- LLM model

When the searchable workspace corpus changes, the index version changes so stale evidence is not reused as though it were current.

---

## Background Processing & Recovery

Typical lifecycle:

```text
QUEUED
   ↓
PROCESSING
   ↓
READY
```

Failure path:

```text
QUEUED
   ↓
PROCESSING
   ↓
FAILED
```

Processing stages cover extraction, structuring and indexing.

The implementation uses:

- finite retries
- idempotent processing
- failure isolation
- READY-only search

A broken document does not make previously indexed READY documents unavailable.

---

## Prototype vs. Recommended Production Architecture

### Free Reviewer Prototype

The public deployment is optimized for constrained hosting.

It uses:

```text
EMBEDDING_DIM=384
EMBEDDING_VERSION=fhash-v1

WORKER_CONCURRENCY=1
OCR_MAX_CONCURRENCY=1

GEMINI_MODEL=gemini-flash-latest
```

Characteristics:

- deterministic lightweight embeddings
- no local generative model
- lazy OCR
- bounded worker concurrency
- in-process background processing
- in-process bounded cache
- PostgreSQL + pgvector
- remote Gemini generation
- local private container storage

The deployment avoids unnecessary heavyweight local ML dependencies.

### Recommended Production Architecture

For higher-scale production deployment, the HLD recommends concepts such as:

- durable private object storage
- distributed job queues
- independently scalable processing workers
- stronger embedding/reranking models
- distributed caching
- tenant-aware concurrency controls
- backlog monitoring
- query-latency monitoring
- structured observability
- autoscaling

These are production recommendations and are not falsely presented as services used by the free reviewer deployment.

---

## Setup & Running Locally

### Prerequisites

- Python 3.12+
- Node.js 20+
- npm

### Backend

```bash
cd backend
python -m venv .venv
```

Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m alembic upgrade head
python -m uvicorn app.main:app --reload --port 8000
```

Linux/macOS:

```bash
source .venv/bin/activate
pip install -r requirements.txt
python -m alembic upgrade head
python -m uvicorn app.main:app --reload --port 8000
```

### Frontend

Create:

```text
frontend/.env.local
```

with:

```text
VITE_API_BASE_URL=http://localhost:8000
```

Then:

```bash
cd frontend
npm install
npm run dev
```

Production build:

```bash
npm run build
```

---

## PostgreSQL & pgvector

Enable the PostgreSQL vector extension:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

Apply migrations:

```bash
cd backend
python -m alembic upgrade head
```

The configured embedding dimension and database vector dimension must remain compatible.

---

## Important Environment Variables

The source of truth is `.env.example` and the backend configuration.

### Application

```text
ENVIRONMENT
DATABASE_URL
TEST_DATABASE_URL
SECRET_KEY
ACCESS_TOKEN_EXPIRE_MINUTES
CORS_ORIGINS
```

### Storage & Limits

```text
STORAGE_ROOT
MAX_UPLOAD_MB
MAX_DOCS_PER_WORKSPACE
MAX_PAGES_PER_PDF
```

### Background Processing

```text
WORKER_CONCURRENCY
OCR_MAX_CONCURRENCY
JOB_MAX_RETRIES
OCR_ENABLED
```

### Retrieval

```text
EMBEDDING_DIM
EMBEDDING_VERSION
RETRIEVAL_VERSION
CACHE_MAX_ENTRIES
CACHE_TTL_SECONDS
```

### Gemini

```text
GEMINI_API_KEY
GEMINI_MODEL
LLM_TIMEOUT_SECONDS
```

### Frontend

```text
VITE_API_BASE_URL
```

Never commit real credentials.

---

## Public Demo Deployment

### Frontend

Hosted on Vercel:

https://practice-desk-five.vercel.app

Production frontend configuration:

```text
VITE_API_BASE_URL=https://practice-desk-4mw4.onrender.com
```

### Backend

Hosted on Render:

https://practice-desk-4mw4.onrender.com

Health:

https://practice-desk-4mw4.onrender.com/health

Readiness:

https://practice-desk-4mw4.onrender.com/ready

The live health endpoint has been verified to report:

```text
status=ok
database=connected
pgvector=true
environment=production
llm_configured=true
llm_model=gemini-flash-latest
```

### Database

The deployed backend uses Neon PostgreSQL with pgvector enabled.

### LLM

The deployed demo uses:

```text
gemini-flash-latest
```

through the Google Gemini API.

The Gemini API was independently verified before deployment.

---

## Live End-to-End Verification

The deployed application has been manually exercised end-to-end.

Verification included:

- authentication
- demo environment access
- client workspace navigation
- document processing
- extraction inspection
- retrieval/chat
- evidence
- citations

Local automated evaluation and manual live verification are treated as separate forms of evidence.

---

## Running Automated Tests

From `backend`:

```bash
python -m pytest -v
```

Latest verified local result:

```text
15 passed
1 skipped
```

The skipped test is the dedicated PostgreSQL/pgvector integration test because a separate `TEST_DATABASE_URL` was not configured for that local run.

It is intentionally reported as **skipped**, not passed.

The automated suite covers areas including:

- authentication
- tenant isolation
- workspace authorization
- upload validation
- SHA-256 deduplication
- same-filename/different-content behavior
- background processing
- extraction
- OCR
- retry/idempotency
- failure isolation
- READY-only retrieval
- cache behavior
- citation behavior
- lightweight deployment behavior

### PostgreSQL Integration Test

With a dedicated PostgreSQL test database:

```bash
TEST_DATABASE_URL=postgresql+psycopg://user:password@host/database \
python -m pytest -v tests/test_pgvector_integration.py
```

A production health check confirming `pgvector=true` is useful deployment evidence but is not presented as a substitute for the skipped dedicated query integration test.

---

## Frontend Production Build

Run:

```bash
cd frontend
npm run build
```

Latest final-readiness verification: **passed**.

---

## Fixture Loading

The original hiring fixture package is supplied separately and is intentionally not committed to this public repository.

With the supplied fixture directory available at the expected local location:

```bash
python scripts/seed_fixtures.py --base-url http://localhost:8000
```

The fixture loader uses the application's real upload and processing path.

It does not insert known answers directly into search/index tables.

---

## Official Fixture Demonstrations

### Juniper Transit

Demonstrates:

- selectable-text invoice extraction
- scanned/handwritten document processing
- supplier identification
- GSTIN retrieval
- structured line items
- reconciliation warnings

Example:

> Who supplied our steel stock, timber and safety shoes? What GSTIN is listed for the timber supplier?

### Meridian Venue Works

Demonstrates:

- distributor/supplier evidence
- manufacturer distinction
- manufacturer GSTIN evidence
- large GST register
- cross-document retrieval

Example:

> Who supplied our steel, who manufactured it, and what GSTIN belongs to the manufacturer?

### Cedar Fulfilment

Demonstrates:

- service notice
- long agreement
- buried clause retrieval
- deadline evidence
- related/conflicting evidence

Example:

> What is the claim deadline for a delayed temperature-controlled shipment? Does the service notice state a different deadline, or does the agreement supply it?

### OCR & Recovery

Demonstrates:

- scanned documents
- image OCR
- handwriting review warnings
- damaged document isolation
- retry behavior

---

## Evaluation

Evaluation artifacts are available in:

[`evaluation/`](evaluation/)

Run:

```bash
python evaluation/run_evaluation.py
```

Latest repeatable evaluation:

```text
10 / 10 checks passed
```

The evaluation covers areas including:

- extraction
- OCR
- structured tables
- retrieval
- long-document evidence
- no-answer behavior
- deduplication
- recovery
- cache behavior
- tenant/workspace access

The evaluation is local automated evidence; live manual verification is documented separately.

---

## Security & Tenant Isolation

Every sensitive operation is protected server-side.

Authorization applies to areas including:

- workspace metadata
- documents
- document status
- extraction
- files
- exports
- search
- chat
- citations
- evidence

Expected authorization behavior:

```text
missing / invalid authentication → 401

authenticated but unauthorized → 403
```

A user cannot gain access to another workspace merely by modifying an ID in a URL or request.

Secrets remain server-side.

The final repository readiness scan found no candidate committed:

- Gemini/OpenAI API keys
- AWS keys
- private keys
- credential-bearing database/Redis URLs
- local user paths

Synthetic demo credentials are intentionally shareable.

---

## High-Level Design

See:

[`HLD/README.md`](HLD/README.md)

The HLD documents:

- architecture
- tenant boundaries
- upload flow
- background processing
- OCR
- indexing
- retrieval
- scaling assumptions
- shared-resource controls
- dependency failure behavior
- storage trade-offs
- cost trade-offs
- monitoring considerations

---

## Low-Level Design

See:

[`LLD/README.md`](LLD/README.md)

The LLD documents:

- data model
- API contracts
- authorization
- job states
- retries
- idempotency
- deduplication
- extraction schema
- provenance
- retrieval
- cache/index versioning
- citation mapping
- upload-to-search sequence

---

## External APIs / Tools / Models Disclosure

### Embeddings

The deployed prototype uses deterministic 384-dimensional feature hashing.

This keeps the reviewer deployment lightweight and avoids requiring a local heavyweight embedding model.

### OCR

The deployed prototype uses RapidOCR / ONNX Runtime and initializes OCR lazily.

### LLM

The deployed demo uses the Google Gemini API server-side with:

```text
gemini-flash-latest
```

No local generative model is loaded.

### AI-Assisted Development

AI-assisted engineering tools were used during implementation and review.

Fixture-specific answers are not hard-coded into the application.

---

## Known Limitations

- The free deployed prototype uses local container storage, which is ephemeral across container replacement/redeployment.
- Production should use private durable object storage.
- Feature-hash embeddings are lightweight and deterministic but may be less semantically expressive than a trained dense embedding model.
- Difficult handwriting and low-confidence OCR remain inherently uncertain and are surfaced for review rather than guessed.
- Free-tier hosting has constrained CPU/RAM and may experience cold starts.
- No memory, latency, throughput or load-test benchmark is claimed without measurement.
- The dedicated PostgreSQL/pgvector integration test was skipped in the latest local test suite because no separate `TEST_DATABASE_URL` was configured.

---

## Repository Structure

```text
practice-desk/
├── backend/
│   ├── alembic/
│   ├── app/
│   ├── tests/
│   ├── Dockerfile
│   ├── requirements-lite.txt
│   └── requirements.txt
│
├── frontend/
│   ├── src/
│   ├── package.json
│   └── vercel.json
│
├── evaluation/
├── scripts/
├── HLD/
├── LLD/
├── .env.example
├── .gitignore
├── README.md
├── REQUIREMENTS_CHECKLIST.md
└── render.yaml
```

Internal development/agent planning documents and the original supplied fixture package are intentionally not part of the public repository.

---

## Submission

### Live Demo

https://practice-desk-five.vercel.app

### Backend

https://practice-desk-4mw4.onrender.com

### Public GitHub Repository

https://github.com/Kushagraraghav/practice-desk

### HLD

`HLD/`

### LLD

`LLD/`

### Evaluation

`evaluation/`

### Exact Commit SHA

After the final approved commit:

```bash
git rev-parse HEAD
```

Use the complete output as the exact commit SHA in the submission form.
