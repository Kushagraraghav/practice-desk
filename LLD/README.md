# Practice Desk — Low-Level Design (LLD)

## 1. Database Schema (16 Entities)

All tenant-scoped tables enforce `firm_id` and `client_workspace_id` foreign keys and composite tenant indexes.

| Table | Key Columns & Constraints |
| :--- | :--- |
| `users` | `id (PK)`, `email (UNIQUE)`, `password_hash`, `full_name`, `is_active`, `created_at` |
| `firms` | `id (PK)`, `name`, `slug (UNIQUE)`, `created_at` |
| `firm_memberships` | `id (PK)`, `firm_id (FK)`, `user_id (FK)`, `role (OWNER\|ADMIN\|ACCOUNTANT\|CLIENT_USER)`, `UQ(firm_id, user_id)` |
| `client_workspaces` | `id (PK)`, `firm_id (FK)`, `name`, `code`, `index_version (int, default 1)`, `UQ(firm_id, name)` |
| `client_assignments` | `id (PK)`, `firm_id (FK)`, `client_workspace_id (FK)`, `user_id (FK)`, `UQ(client_workspace_id, user_id)` |
| `documents` | `id (PK)`, `firm_id`, `client_workspace_id`, `original_filename`, `mime_type`, `extension`, `size_bytes`, `sha256`, `storage_key`, `status (QUEUED\|PROCESSING\|READY\|FAILED)`, `page_count`, `UQ(client_workspace_id, sha256)` |
| `document_jobs` | `id (PK)`, `firm_id`, `client_workspace_id`, `document_id`, `status`, `current_stage (EXTRACTION\|STRUCTURING\|INDEXING)`, `failure_stage`, `error_message`, `retry_count`, `max_retries`, `next_retry_at`, `extraction_duration_ms`, `ocr_used`, `indexing_duration_ms` |
| `document_pages` | `id (PK)`, `firm_id`, `client_workspace_id`, `document_id`, `page_number (1-based)`, `extraction_method (native_pdf\|ocr)`, `text_content`, `blocks_json`, `tables_json`, `confidence`, `needs_review`, `applied_rotation`, `UQ(document_id, page_number)` |
| `extractions` | `id (PK)`, `firm_id`, `client_workspace_id`, `document_id (UQ)`, `document_type`, `summary_json`, `structured_tables_json`, `extraction_version` |
| `invoices` | `id (PK)`, `firm_id`, `client_workspace_id`, `document_id`, `invoice_index`, `vendor_name`, `vendor_gstin`, `supplier_name`, `manufacturer_name`, `manufacturer_gstin`, `bill_to_name`, `invoice_number`, `invoice_date`, `currency`, `displayed_total (Numeric nullable)`, `calculated_row_total (Numeric nullable)`, `has_mismatch`, `provenance_json`, `UQ(document_id, invoice_index)` |
| `invoice_line_items` | `id (PK)`, `firm_id`, `client_workspace_id`, `invoice_id`, `document_id`, `line_index`, `description`, `quantity (nullable)`, `unit_price (nullable)`, `tax_amount (nullable)`, `amount (nullable)`, `page_number`, `provenance_json`, `UQ(invoice_id, line_index)` |
| `extraction_warnings` | `id (PK)`, `firm_id`, `client_workspace_id`, `document_id`, `page_number`, `warning_type`, `status`, `reason`, `details_json`, `provenance_json` |
| `search_chunks` | `id (PK)`, `firm_id`, `client_workspace_id`, `document_id`, `chunk_index`, `page_start`, `page_end`, `section_title`, `chunk_type`, `content`, `anchor`, `provenance_json`, `embedding (VECTOR(384))`, `embedding_version`, `UQ(document_id, chunk_index)` |
| `chat_sessions` | `id (PK)`, `firm_id`, `client_workspace_id`, `user_id`, `title`, `created_at`, `updated_at` |
| `chat_messages` | `id (PK)`, `firm_id`, `client_workspace_id`, `session_id`, `role`, `content`, `cache_status`, `index_version`, `retrieval_meta_json` |
| `citations` | `id (PK)`, `firm_id`, `client_workspace_id`, `message_id`, `document_id`, `chunk_id`, `document_name`, `page_number`, `section`, `passage`, `anchor`, `bbox_json` |

---

## 2. API Contracts

| Group | Method & Path | Authorization |
| :--- | :--- | :--- |
| Health | `GET /health` | Public |
| Readiness | `GET /ready` | Public |
| Auth | `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me` | Public / JWT |
| Firms | `GET/POST /api/firms`, `GET/POST /api/firms/{firm_id}/members`, `PATCH .../members/{user_id}` | Member / `OWNER` or `ADMIN` |
| Clients | `GET/POST /api/firms/{firm_id}/clients`, `POST/DELETE .../clients/{ws_id}/assignments` | Member / `OWNER` or `ADMIN` |
| Documents | `POST .../documents/upload` (`202`), `GET .../documents`, `GET .../documents/{id}`, `GET .../jobs/{job_id}`, `POST .../documents/{id}/retry`, `DELETE .../documents/{id}` | `WorkspaceContext` (retry/delete exclude `CLIENT_USER`) |
| Inspector & Evidence | `GET .../documents/{id}/extraction[?download=true]`, `GET .../documents/{id}/pages/{page}/image`, `GET .../documents/{id}/download` | `WorkspaceContext` |
| Search & Chat | `POST .../search`, `POST .../chat`, `GET .../chat/sessions`, `GET .../chat/sessions/{sid}/messages`, `GET .../citations/{cit_id}` | `WorkspaceContext` |
| Summaries | `GET .../invoices`, `GET .../warnings` | `WorkspaceContext` |

---

## 3. Authorization, Job States, Retries & Idempotency

- **`WorkspaceContext` Dependency**: Verifies JWT signature & active user -> checks `FirmMembership(firm_id, user_id)` -> verifies `ClientWorkspace.firm_id == firm_id` -> for `ACCOUNTANT` or `CLIENT_USER`, requires `ClientAssignment(client_workspace_id, user_id)`.
- **Job States & Retries**: `QUEUED` -> `PROCESSING` (`EXTRACTION` -> `STRUCTURING` -> `INDEXING`) -> `READY` | `FAILED`. Permanent errors (`CorruptDocumentError`) fail immediately at `current_stage`. Transient errors update `next_retry_at` with exponential backoff, which the in-process worker honors. With the default `max_retries=3`, the current counter permits two retries (2s and 8s) before marking the job failed. Startup recovery resets interrupted `PROCESSING` jobs to `QUEUED`.
- **Stage Idempotency**: Each stage deletes and re-inserts only its own scoped child rows (`document_pages`, `extractions`/`invoices`/`warnings`, `search_chunks`) inside a transaction before advancing stage.

---

## 4. Deduplication, Extraction, Search & Cache

- **Deduplication**: `SHA-256(bytes)` checked against `(client_workspace_id, sha256)` with `uq_document_workspace_sha256` catching concurrent races via `IntegrityError` rollback.
- **Chunk Schema**: `{chunk_index, page_start, page_end, section_title, chunk_type, content, anchor: "doc:<id>:p<page>:c<idx>", provenance_json, embedding: float[384]}`.
- **Hybrid Search**: Filters strictly `Document.status == READY` within `(firm_id, client_workspace_id)`. PostgreSQL runs `SearchChunk.embedding.cosine_distance(query_vec)` combined with lexical BM25-like scoring + multi-document diversity RRF.
- **Cache Key & Index Version**: `SHA-256` of canonical `(firm_id, client_workspace_id, normalized_query, filters, index_version, retrieval_version, embedding_version, llm_model)`. `ClientWorkspace.index_version` increments atomically whenever a document becomes `READY` or is deleted.

---

## 5. Upload-to-Search Sequence Diagram

```mermaid
sequenceDiagram
    participant C as Client UI
    participant API as FastAPI API
    participant DB as PostgreSQL + pgvector
    participant W as Worker (Concurrency=1)
    participant OCR as Lazy RapidOCR
    participant LLM as Gemini API

    C->>API: POST /documents/upload (PDF/PNG/JPEG)
    API->>API: Validate MIME/magic/size + SHA-256
    API->>DB: Insert Document(QUEUED) + DocumentJob(QUEUED)
    API-->>C: 202 Accepted {document_id, job_id}
    W->>DB: Lock & mark PROCESSING (EXTRACTION)
    alt Selectable PDF page
        W->>W: PyMuPDF text + coordinate table parser
    else Scanned / Image page
        W->>OCR: Lazy-load + orientation-aware OCR
    end
    W->>DB: Replace DocumentPages (STRUCTURING)
    W->>W: Parse Invoices (Null vs Zero) + Warnings
    W->>DB: Replace Extraction, Invoices, Warnings (INDEXING)
    W->>DB: Insert 384-d SearchChunks, set READY, index_version++
    C->>API: POST /chat {query}
    API->>DB: Hybrid pgvector cosine_distance + lexical (READY only)
    API->>LLM: Grounded synthesis (<EVIDENCE> fenced)
    API->>DB: Save ChatMessage + Citations
    API-->>C: Answer + clickable citations + X-Cache: HIT|MISS
```
