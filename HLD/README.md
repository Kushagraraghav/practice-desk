# Practice Desk — High-Level Design (HLD)

## 1. Prototype vs. Recommended Production Boundary

Practice Desk maintains an explicit distinction between the **Implemented Prototype** (a single memory-constrained free-tier backend host + Vercel SPA + managed PostgreSQL) and the **Recommended Production Architecture**:

| Capability | Implemented Prototype | Recommended Production Architecture |
| :--- | :--- | :--- |
| **Compute & API** | Single FastAPI instance (`--workers 1`) on Render's constrained free tier | Stateless horizontally autoscaled FastAPI pods behind ALB/Cloudflare |
| **Background Queue** | In-process `asyncio.Queue` + DB-backed `document_jobs` with startup recovery | Managed Redis + Celery/RQ splitting lightweight text queues from heavy OCR queues |
| **OCR Concurrency** | Lazy-loaded `rapidocr-onnxruntime`, `OCR_MAX_CONCURRENCY=1` | Dedicated isolated OCR worker autoscaling group (CPU/GPU), concurrency scaled by queue depth |
| **Binary Storage** | Private local filesystem (`STORAGE_ROOT`, ephemeral on free container tiers) | Private S3-compatible object storage (AWS S3 / Cloudflare R2) with SSE-KMS & zero public ACLs |
| **Embeddings & Search** | 384-dim deterministic feature-hashed vectors (`pgvector` `VECTOR(384)`) + lexical BM25 RRF | Dedicated dense bi-encoder service (e.g. BGE/Gemini Embeddings) + cross-encoder reranker + `pgvector` HNSW + `tsvector` GIN |
| **Query Cache** | Bounded in-process LRU + TTL (`256` entries, `300s`) keyed by `index_version` | Distributed Redis cluster with per-workspace key namespacing & `index_version` invalidation |
| **Observability** | Structured Python logs (status, duration, OCR flag, cache HIT/MISS, latency) | OpenTelemetry traces, Prometheus/Grafana dashboards, PagerDuty alerts |

---

## 2. Capacity & Performance Evidence

The prototype has not been load-tested or profiled for memory, throughput, or latency. Production capacity, traffic targets, and alert thresholds should be established from measured workload and provider limits rather than inferred from the prototype.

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
   - `EXTRACTION`: Reads PDF via `PyMuPDF`. Per-page checks select native text when adequate; only image-only/poor-text pages or PNG/JPEG files invoke lazy-loaded `RapidOCR` (with 0/90/180/270° orientation detection). Low-confidence/handwritten spans generate explicit `needs_review` warnings without guessing text.
   - `STRUCTURING`: Extracts coordinate-aligned tables, invoice headers, distinct business roles (supplier, manufacturer, bill-to), `Null`-preserving line items, and independently checks `calculated_row_total` vs. `displayed_total`.
   - `INDEXING`: Structure-aware chunking (clauses, headings, tables with repeated headers), 384-dim embeddings, atomic transition `Document.status = READY` and `ClientWorkspace.index_version += 1`.
3. **Failure Isolation & Tenant Fairness**: Each job runs independently in a DB transaction per stage. A corrupted PDF fails at `EXTRACTION` without affecting other jobs, workspaces, or existing `READY` search. The prototype has one shared in-process worker and no per-tenant fair scheduler, so a long OCR job can delay other workspaces. In production, per-firm rate limits and fair-share queues should prevent one firm's large batch from starving others.

---

## 5. Multi-Tenancy, Security & Prompt-Injection Defense

- **Strict Backend Enforcement**: Every endpoint resolves `WorkspaceContext` verifying JWT -> active `User` -> `FirmMembership` -> `ClientWorkspace.firm_id == firm_id` -> `ClientAssignment` (for `ACCOUNTANT` and `CLIENT_USER`).
- **Authorized Evidence Viewing**: No raw storage paths or S3 URLs are ever returned. Citations link to backend endpoints that re-verify `WorkspaceContext` before streaming rendered page PNGs or original files.
- **Prompt Injection Fencing**: Retrieved document passages are wrapped inside `<EVIDENCE>...</EVIDENCE>` and explicitly labeled as untrusted passive data in Gemini's system instruction.

---

## 6. Dependency Outages, Monitoring & Cost Trade-Offs

- **LLM Outage / Quota**: Search retrieval and citation evidence remain available; Gemini failures return preserved evidence passages with a retryable status (`llm_status = error`) without crashing the API or caching the error.
- **OCR / Runtime Dependency Failure**: OCR is loaded only when a page requires it. An OCR/ONNX failure is isolated to that document job and follows the job retry/failure path; existing `READY` documents remain searchable.
- **Monitoring & Alerts (Production)**: Monitor sustained queue growth, worker restarts, OCR processing delays, LLM errors/rate limits, database saturation, and end-to-end latency. Set thresholds only after measuring the target workload.
- **Cost Trade-Offs**: The prototype avoids local embedding-model inference and external queue/cache services. Production object storage, worker pools, neural inference, and observability introduce provider-dependent costs; estimate them from measured workload and selected providers. No memory, latency, throughput, or cost benchmark is claimed here.
