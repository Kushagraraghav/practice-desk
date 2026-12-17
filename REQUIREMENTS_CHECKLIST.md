# Practice Desk Requirements Checklist

- `[x]` means implemented and verified in the local workspace.
- `[~]` means implemented but externally dependent or not fully verifiable here.
- `[ ]` means missing.

| Requirement | Status | Implementation / Evidence |
|---|---|---|
| Authentication and demo login | [x] | `backend/app/api/auth.py`; `backend/tests/test_auth_and_tenancy.py`; `frontend/src/components/AuthPage.tsx` |
| Firm and workspace isolation | [x] | `backend/app/security/rbac.py`; tenant-scoped API queries; security tests |
| Member roles and assignments | [x] | `backend/app/api/firms.py`, `backend/app/api/clients.py`; assignment isolation tests |
| Dashboard and active workspace context | [x] | `frontend/src/components/DashboardPanel.tsx`; `frontend/src/App.tsx`; frontend build |
| Upload validation and 202 response | [x] | `backend/app/api/documents.py`; `backend/app/services/upload_service.py`; upload tests |
| SHA-256 deduplication | [x] | `upload_service.py`; `test_upload_dedup_jobs_and_extraction.py` |
| Background job state machine/recovery | [x] | `backend/app/workers/job_runner.py`; processing and retry tests |
| Native PDF extraction | [x] | `backend/app/extraction/pipeline.py`; fixture extraction tests |
| Lazy orientation-aware OCR | [x] | `backend/app/extraction/ocr_engine.py`; real fixture/evaluation OCR check |
| Tables, invoices, null vs zero | [x] | `invoice_parser.py`, `table_parser.py`; fixture/unit tests |
| Extraction inspector and JSON export | [x] | `frontend/src/components/InspectorPanel.tsx`; `backend/app/api/documents.py` |
| READY-only search | [x] | `backend/app/search/retriever.py`; retrieval/evaluation checks |
| Citations and authorized evidence | [x] | `search_chat.py`; `EvidenceModal.tsx`; citation/evidence tests |
| Cache HIT/MISS and invalidation | [x] | `backend/app/search/cache.py`; evaluation checks 8 and 9 |
| Damaged PDF isolation | [x] | job runner and upload fixture tests; evaluation check 7 |
| Retry idempotency | [x] | job runner/indexer and retry test |
| Demo accounts and idempotent initialization | [x] | `POST /api/auth/demo/initialize`; `scripts/seed_fixtures.py` |
| PostgreSQL/pgvector runtime integration | [~] | Implementation uses pgvector `Vector(384)` and `.cosine_distance()`; live `/health` reports PostgreSQL connected and `pgvector=true`; local integration test is skipped without `TEST_DATABASE_URL` |
| Gemini synthesis | [~] | `backend/app/search/llm.py`; live `/health` reports Gemini configured with `gemini-flash-latest`; no live chat workflow was run in this pass |
| Live deployment | [x] | Frontend, backend `/health`, and backend `/ready` returned HTTP 200; authenticated workflows were not tested live |
| Render memory measurement | [~] | Docker/render configuration uses one web worker and concurrency 1; no live host memory measurement performed |
