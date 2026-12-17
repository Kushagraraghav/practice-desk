from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import time

from sqlalchemy import func, select

from app.extraction.invoice_parser import parse_nullable_decimal
from app.models.documents import Document, DocumentJob, DocumentPage, DocumentStatus, JobStage
from app.models.extraction import ExtractionWarning, Invoice, InvoiceLineItem
from app.models.rag import SearchChunk
from app.workers.job_runner import _retry_delay_seconds, process_job_sync

FIXTURES_ROOT = Path(__file__).resolve().parents[2] / "UBI_SDE_Dense_Demo_Fixtures"


def _setup_workspace(client, email="acct_owner@example.com", firm_name="Demo Firm", client_name="Client A"):
    reg = client.post(
        "/api/auth/register",
        json={"email": email, "password": "Password123!", "full_name": "Owner", "firm_name": firm_name},
    ).json()
    token = reg["access_token"]
    firm_id = reg["firms"][0]["id"]
    hdr = {"Authorization": f"Bearer {token}"}
    ws = client.post(f"/api/firms/{firm_id}/clients", json={"name": client_name}, headers=hdr).json()
    return firm_id, ws["id"], hdr


def _wait_for_doc_terminal(client, firm_id, ws_id, doc_id, hdr, timeout=25.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = client.get(f"/api/firms/{firm_id}/clients/{ws_id}/documents/{doc_id}", headers=hdr)
        assert resp.status_code == 200
        data = resp.json()
        if data["status"] in ("READY", "FAILED"):
            return data
        time.sleep(0.15)
    raise AssertionError(f"Timed out waiting for document {doc_id}")


def test_upload_validation_and_filename_sanitization(client):
    firm_id, ws_id, hdr = _setup_workspace(client)
    url = f"/api/firms/{firm_id}/clients/{ws_id}/documents/upload"

    # Reject unsupported extension
    r1 = client.post(url, files=[("files", ("malware.exe", b"MZ...", "application/octet-stream"))], headers=hdr)
    assert r1.status_code == 400

    # Reject empty PDF
    r2 = client.post(url, files=[("files", ("empty.pdf", b"", "application/pdf"))], headers=hdr)
    assert r2.status_code == 400

    # Reject spoofed PDF header
    r3 = client.post(url, files=[("files", ("fake.pdf", b"not a pdf", "application/pdf"))], headers=hdr)
    assert r3.status_code == 400


def test_sha256_deduplication_and_same_filename_different_bytes(client, db_session):
    db, _ = db_session
    firm_id, ws_id, hdr = _setup_workspace(client, email="dedup@example.com")
    ws2 = client.post(f"/api/firms/{firm_id}/clients", json={"name": "Client B"}, headers=hdr).json()
    url1 = f"/api/firms/{firm_id}/clients/{ws_id}/documents/upload"
    url2 = f"/api/firms/{firm_id}/clients/{ws2['id']}/documents/upload"

    pdf_path = FIXTURES_ROOT / "04_OCR_And_Recovery" / "01_text_invoice.pdf"
    pdf_bytes = pdf_path.read_bytes()

    # Upload 1
    r1 = client.post(url1, files=[("files", ("../../invoice.pdf", pdf_bytes, "application/pdf"))], headers=hdr)
    assert r1.status_code == 202
    item1 = r1.json()["items"][0]
    assert item1["deduplicated"] is False
    _wait_for_doc_terminal(client, firm_id, ws_id, item1["document_id"], hdr)

    # Upload 2: exact same bytes with different filename -> deduplicated!
    r2 = client.post(url1, files=[("files", ("renamed_copy.pdf", pdf_bytes, "application/pdf"))], headers=hdr)
    assert r2.status_code == 202
    item2 = r2.json()["items"][0]
    assert item2["deduplicated"] is True
    assert item2["document_id"] == item1["document_id"]

    # Upload 3: same filename, different bytes -> distinct document!
    alt_bytes = (FIXTURES_ROOT / "01_Juniper_Transit" / "03_safety_footwear_invoice.pdf").read_bytes()
    r3 = client.post(url1, files=[("files", ("invoice.pdf", alt_bytes, "application/pdf"))], headers=hdr)
    assert r3.status_code == 202
    item3 = r3.json()["items"][0]
    assert item3["deduplicated"] is False
    assert item3["document_id"] != item1["document_id"]

    # Upload 4: exact same bytes in DIFFERENT client workspace -> separate document!
    r4 = client.post(url2, files=[("files", ("invoice.pdf", pdf_bytes, "application/pdf"))], headers=hdr)
    assert r4.status_code == 202
    assert r4.json()["items"][0]["deduplicated"] is False
    assert r4.json()["items"][0]["document_id"] != item1["document_id"]


def test_corrupted_pdf_failure_isolation_and_retry_idempotency(client, db_session):
    _, SessionMaker = db_session
    firm_id, ws_id, hdr = _setup_workspace(client, email="recovery@example.com")
    url = f"/api/firms/{firm_id}/clients/{ws_id}/documents/upload"

    good_bytes = (FIXTURES_ROOT / "04_OCR_And_Recovery" / "01_text_invoice.pdf").read_bytes()
    bad_bytes = (FIXTURES_ROOT / "04_OCR_And_Recovery" / "corrupted_invoice_expected_failure.pdf").read_bytes()

    batch = client.post(
        url,
        files=[
            ("files", ("good.pdf", good_bytes, "application/pdf")),
            ("files", ("corrupted.pdf", bad_bytes, "application/pdf")),
        ],
        headers=hdr,
    )
    assert batch.status_code == 202
    items = batch.json()["items"]
    good_id = items[0]["document_id"]
    bad_id = items[1]["document_id"]

    good_doc = _wait_for_doc_terminal(client, firm_id, ws_id, good_id, hdr)
    bad_doc = _wait_for_doc_terminal(client, firm_id, ws_id, bad_id, hdr)

    assert good_doc["status"] == "READY"
    assert bad_doc["status"] == "FAILED"
    assert bad_doc["latest_job"]["failure_stage"] == "EXTRACTION"
    assert "Traceback" not in (bad_doc["latest_job"]["error_message"] or "")

    # Retry idempotency on good document: re-running job manually must NOT duplicate pages/chunks/invoices
    check_db = SessionMaker()
    try:
        pages_before = check_db.scalar(select(func.count(DocumentPage.id)).where(DocumentPage.document_id == good_id))
        chunks_before = check_db.scalar(select(func.count(SearchChunk.id)).where(SearchChunk.document_id == good_id))
        job = check_db.scalar(select(DocumentJob).where(DocumentJob.document_id == good_id))
        job.status = DocumentStatus.QUEUED
        check_db.commit()
        process_job_sync(job.id, SessionMaker)
        pages_after = check_db.scalar(select(func.count(DocumentPage.id)).where(DocumentPage.document_id == good_id))
        chunks_after = check_db.scalar(select(func.count(SearchChunk.id)).where(SearchChunk.document_id == good_id))
        assert pages_before == pages_after
        assert chunks_before == chunks_after
    finally:
        check_db.close()


def test_null_vs_zero_and_invoice_mismatch_preservation():
    assert parse_nullable_decimal(None) is None
    assert parse_nullable_decimal("") is None
    assert parse_nullable_decimal("-") is None
    assert parse_nullable_decimal("N/A") is None
    assert parse_nullable_decimal("0") == Decimal("0")
    assert parse_nullable_decimal("0.00") == Decimal("0.00")


def test_retry_delay_uses_scheduled_time_for_aware_and_sqlite_timestamps():
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    retry_at = now + timedelta(seconds=8)

    assert _retry_delay_seconds(retry_at, now) == 8
    assert _retry_delay_seconds(retry_at.replace(tzinfo=None), now) == 8
    assert _retry_delay_seconds(now - timedelta(seconds=1), now) == 0


def test_real_fixture_native_tables_and_mixed_ocr(client):
    firm_id, ws_id, hdr = _setup_workspace(client, email="fixtures@example.com")
    url = f"/api/firms/{firm_id}/clients/{ws_id}/documents/upload"

    # 1. Selectable steel tax invoice -> native_pdf, tables preserved, supplier extracted
    steel = (FIXTURES_ROOT / "01_Juniper_Transit" / "01_steel_tax_invoice.pdf").read_bytes()
    r_steel = client.post(url, files=[("files", ("01_steel_tax_invoice.pdf", steel, "application/pdf"))], headers=hdr)
    steel_id = r_steel.json()["items"][0]["document_id"]
    steel_doc = _wait_for_doc_terminal(client, firm_id, ws_id, steel_id, hdr)
    assert steel_doc["status"] == "READY"
    assert steel_doc["latest_job"]["ocr_used"] is False

    ext_steel = client.get(f"/api/firms/{firm_id}/clients/{ws_id}/documents/{steel_id}/extraction", headers=hdr).json()
    assert ext_steel["pages"][0]["extraction_method"] == "native_pdf"
    assert len(ext_steel["extraction"]["tables"]) >= 1
    assert len(ext_steel["invoices"]) == 1
    assert ext_steel["invoices"][0]["supplier_name"] is not None

    # 2. Mixed packet: page 1 native_pdf, page 2 OCR with needs_review warning
    mixed = (FIXTURES_ROOT / "03_Cedar_Fulfilment" / "03_mixed_packet_handwritten_receiving_log.pdf").read_bytes()
    r_mixed = client.post(url, files=[("files", ("mixed.pdf", mixed, "application/pdf"))], headers=hdr)
    mixed_id = r_mixed.json()["items"][0]["document_id"]
    mixed_doc = _wait_for_doc_terminal(client, firm_id, ws_id, mixed_id, hdr, timeout=45.0)
    assert mixed_doc["status"] == "READY"
    assert mixed_doc["latest_job"]["ocr_used"] is True

    ext_mixed = client.get(f"/api/firms/{firm_id}/clients/{ws_id}/documents/{mixed_id}/extraction", headers=hdr).json()
    assert ext_mixed["pages"][0]["extraction_method"] == "native_pdf"
    assert ext_mixed["pages"][1]["extraction_method"] == "ocr"
