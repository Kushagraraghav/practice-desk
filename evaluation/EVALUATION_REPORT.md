# Practice Desk — Repeatable Evaluation Report

- **Run Timestamp (UTC)**: 2026-12-16T19:31:56.489404+00:00
- **Summary**: 10 / 10 checks PASSED

| # | Check | Input | Expected | Observed | Result |
|---:|---|---|---|---|---|
| 1 | Selectable invoice extraction | `01_Juniper_Transit/01_steel_tax_invoice.pdf` | READY via native_pdf (no OCR), supplier + line items extracted | status=READY, ocr_used=False, supplier=Northforge Steelworks, line_items=30 | **PASS** |
| 2 | Scanned & rotated image OCR | `04_OCR_And_Recovery/timber_invoice_handwritten_rotated.jpg` | READY via lazy OCR, rotation corrected, text extracted | status=READY, rotation=90deg, chars=2243 | **PASS** |
| 3 | Multi-page table preservation | `02_Meridian_Venue_Works/04_GST_sectionwise_invoice_register.pdf` | 7 pages, 7 preserved tables, ~173 rows extracted | pages=7, tables=7, total_rows=173 | **PASS** |
| 4 | Long agreement buried-clause retrieval | `What is the claim deadline for a delayed temperature-controlled shipment? Does the service notice state a different deadline, or does the agreement supply it?` | Retrieves and cites both service notice and buried clause in 24-page agreement | cited=[('01_cold_chain_service_notice.pdf', 1), ('02_vendor_agreement_24_pages.pdf', 13), ('02_vendor_agreement_24_pages.pdf', 20), ('01_cold_chain_service_notice.pdf', 1), ('02_vendor_agreement_24_pages.pdf', 12)] | **PASS** |
| 5 | Honest no-answer | `What is the submarine nuclear reactor serial number?` | 'Not found in the indexed documents.' with zero fabricated citations | content='Not found in the indexed documents.', evidence_count=0 | **PASS** |
| 6 | SHA-256 duplicate upload | `Re-upload exact bytes of 01_steel_tax_invoice.pdf as duplicate_name.pdf` | deduplicated=True returning original document_id | deduplicated=True, document_id=a662f1e1-ad66-4be3-8fab-196073097604 | **PASS** |
| 7 | Broken PDF failure isolation | `corrupted_invoice_expected_failure.pdf uploaded into Juniper Transit` | FAILED at EXTRACTION stage while READY search continues | status=FAILED, stage=EXTRACTION, ready_hits=6 | **PASS** |
| 8 | Repeat-query Cache HIT/MISS | `Query 'Mallowleaf Events' twice in Meridian Venue Works` | 1st=MISS, 2nd=HIT | 1st=MISS, 2nd=HIT | **PASS** |
| 9 | Cache invalidation after READY | `Upload 01_steel_distributor_invoice.pdf -> READY, repeat search` | index_version increments and cache returns MISS | idx 2 -> 3, cache=MISS | **PASS** |
| 10 | Cross-firm & unassigned client denial | `Firm B user -> Firm A Juniper; Firm A unassigned accountant -> Meridian; assigned -> Juniper` | 403, 403, 200 | cross_firm=403, unassigned=403, assigned=200 | **PASS** |

## Known Limitations & Future Improvements

1. **Prototype Hashing Embeddings**: Uses deterministic 384-dim feature-hashed embeddings + lexical BM25 RRF to stay safely within 512 MB RAM without PyTorch/sentence-transformers. Deep semantic paraphrase matching (without shared lexical stems) will improve significantly when upgraded to a dedicated dense bi-encoder + cross-encoder reranker in production (see `HLD/`).
2. **Handwritten Scan Accuracy**: Lightweight mobile ONNX OCR (`rapidocr-onnxruntime`) reliably reads printed scans and rotated pages, while dense cursive handwriting is explicitly flagged as `needs_review` rather than guessed. Adding an optional multimodal vision pass for `needs_review` crops is a natural next improvement.
3. **Ephemeral Prototype Storage**: Prototype stores uploaded binaries on local container disk (`STORAGE_ROOT`), which is ephemeral on free container tiers; production HLD specifies private S3-compatible object storage.
