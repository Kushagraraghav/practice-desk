# Practice Desk — High-Level Design (HLD)

## 1. Prototype vs. Recommended Production Boundary

Practice Desk maintains an explicit distinction between the **Implemented Prototype** (optimized for a single 512 MB RAM backend host + Vercel SPA + managed PostgreSQL) and the **Recommended Production Architecture**:

| Capability | Implemented Prototype | Recommended Production Architecture |
| :--- | :--- | :--- |
| **Compute & API** | Single FastAPI instance (`--workers 1`) on Render | Stateless horizontally autoscaled FastAPI pods behind ALB/Cloudflare |
| **Background Queue** | In-process `asyncio.Queue` + DB-backed `document_jobs` with startup recovery | Managed Redis + Celery/RQ splitting lightweight text queues from heavy OCR queues |
| **OCR Concurrency** | Lazy-loaded `rapidocr-onnxruntime`, `OCR_MAX_CONCURRENCY=1` | Dedicated isolated OCR worker autoscaling group (CPU/GPU), concurrency scaled by queue depth |
| **Binary Storage** | Private local filesystem (`STORAGE_ROOT`, ephemeral on free container tiers) | Private S3-compatible object storage (AWS S3 / Cloudflare R2) with SSE-KMS & zero public ACLs |
| **Embeddings & Search** | 384-dim deterministic feature-hashed vectors (`pgvector` `VECTOR(384)`) + lexical BM25 RRF | Dedicated dense bi-encoder service (e.g. BGE/Gemini Embeddings) + cross-encoder reranker + `pgvector` HNSW + `tsvector` GIN |
| **Query Cache** | Bounded in-process LRU + TTL (`256` entries, `300s`) keyed by `index_version` | Distributed Redis cluster with per-workspace key namespacing & `index_version` invalidation |
| **Observability** | Structured Python logs (status, duration, OCR flag, cache HIT/MISS, latency) | OpenTelemetry traces, Prometheus/Grafana dashboards, PagerDuty alerts |

---

## 2. Scale & Traffic Assumptions (Production Target)

- **Tenants**: 500 accounting firms, ~5,000 active client workspaces (~10 clients/firm).
- **Active Users**: 2,500 accountants & client users (~400 concurrent peak).
- **Document Inflow**: ~50,000 pages/day (~40% native PDF, ~60% scanned PDF/PNG/JPEG), bursty around tax/month-end deadlines.
- **Query Load**: ~20 QPS search & Q&A at peak, p95 retrieval latency target `< 250 ms`, p95 end-to-end LLM chat latency `< 3.5 s`.

---

## 3. System Architecture Diagram

```mermaid
flowchart LR
    U[Accountant / Client Browser] -->|HTTPS + JWT| FE[React + Vite SPA on Vercel]
    FE -->|REST API + Bearer JWT| API[FastAPI Backend]
    API -->|Auth / RBAC / Metadata| PG[(PostgreSQL + pgvector)]
    API -->|Private Write / Authorized Stream| ST[(Private Storage: Local Disk Prototype / S3 Production)]
    API -->|Enqueue Job ID| Q[In-Process Queue Prototype / Redis Production]
    Q --> W[Worker Pipeline: Extract -> OCR -> Structure -> Index]
    W -->|Lazy OCR Concurrency=1| OCR[RapidOCR ONNX Engine]
    W -->|Write Pages, Invoices, Warnings, Chunks + index_version++| PG
    API -->|Hybrid Search + Cache HIT/MISS| CACHE[LRU+TTL Cache / Redis]
    API -->|Grounded Prompt + Untrusted Evidence Fence| LLM[Gemini API]
```

---

## 4. Upload, Processing & OCR Flow

1. **Upload Ingestion**: Validates extension (`.pdf`, `.png`, `.jpg`, `.jpeg`), MIME, magic bytes (`%PDF-`, PNG, JPEG), size (`<= 25 MB`), and workspace quota (`<= 50` docs in prototype). Computes `SHA-256(bytes)` and checks `(client_workspace_id, sha256)` unique constraint. Stores binary privately and returns `202 Accepted` immediately with `document_id` and `job_id`.
2. **Stage Isolation**:
   - `EXTRACTION`: Reads PDF via `PyMuPDF`. Per-page check determines if native text is adequate (`>= 40` printable chars). Only image-only/poor-text pages or PNG/JPEG files invoke lazy-loaded `RapidOCR` (with 0/90/180/270° orientation detection). Low-confidence/handwritten spans generate explicit `needs_review` warnings without guessing text.
   - `STRUCTURING`: Extracts coordinate-aligned tables, invoice headers, distinct business roles (supplier, manufacturer, bill-to), `Null`-preserving line items, and independently checks `calculated_row_total` vs. `displayed_total`.
   - `INDEXING`: Structure-aware chunking (clauses, headings, tables with repeated headers), 384-dim embeddings, atomic transition `Document.status = READY` and `ClientWorkspace.index_version += 1`.
3. **Failure Isolation & Tenant Fairness**: Each job runs independently in a DB transaction per stage. A corrupted PDF fails at `EXTRACTION` without affecting other jobs, workspaces, or existing `READY` search. In production, per-firm rate limits and fair-share Redis queues prevent one firm's large batch from starving other firms.

---

## 5. Multi-Tenancy, Security & Prompt-Injection Defense

- **Strict Backend Enforcement**: Every endpoint resolves `WorkspaceContext` verifying JWT -> active `User` -> `FirmMembership` -> `ClientWorkspace.firm_id == firm_id` -> `ClientAssignment` (for `ACCOUNTANT` and `CLIENT_USER`).
- **Authorized Evidence Viewing**: No raw storage paths or S3 URLs are ever returned. Citations link to backend endpoints that re-verify `WorkspaceContext` before streaming rendered page PNGs or original files.
- **Prompt Injection Fencing**: Retrieved document passages are wrapped inside `<EVIDENCE>...</EVIDENCE>` and explicitly labeled as untrusted passive data in Gemini's system instruction.

---

## 6. Dependency Outages, Monitoring & Cost Trade-Offs

- **LLM Outage / Quota**: Search retrieval and citation evidence remain fully operational; Gemini failures return preserved evidence passages with a clear retryable status (`llm_status = error`) without crashing the API or caching the error.
- **Monitoring & Alerts (Production)**: Alert on Redis queue depth (`> 200` jobs for `> 5 min`), OCR latency p95 (`> 15 s/page`), worker crash loops, LLM HTTP 5xx/429 rate (`> 5%`), and PostgreSQL connection saturation.
- **Cost Trade-Offs**: Deterministic 384-dim hashing + lexical RRF costs `$0` in embedding inference and `< 50 MB` RAM on free tiers; upgrading to dedicated neural embeddings + S3 + Redis adds ~$40–$120/month at moderate SMB scale while improving semantic synonym recall.
