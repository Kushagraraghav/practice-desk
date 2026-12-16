from pathlib import Path
import time

from sqlalchemy import select

from app.models.documents import Document, DocumentStatus
from app.models.rag import SearchChunk
from app.search.cache import get_retrieval_cache
from app.search.embeddings import compute_embedding

FIXTURES_ROOT = Path(__file__).resolve().parents[2] / "UBI_SDE_Dense_Demo_Fixtures"


def _register_and_client(client, email: str, firm_name: str, client_name: str):
    reg = client.post(
        "/api/auth/register",
        json={"email": email, "password": "Password123!", "full_name": "Tester", "firm_name": firm_name},
    ).json()
    hdr = {"Authorization": f"Bearer {reg['access_token']}"}
    firm_id = reg["firms"][0]["id"]
    ws = client.post(f"/api/firms/{firm_id}/clients", json={"name": client_name}, headers=hdr).json()
    return firm_id, ws["id"], hdr


def _upload_and_wait(client, firm_id, ws_id, hdr, file_path: Path, filename: str | None = None, timeout=35.0):
    mime = "application/pdf" if file_path.suffix.lower() == ".pdf" else "image/png"
    resp = client.post(
        f"/api/firms/{firm_id}/clients/{ws_id}/documents/upload",
        files=[("files", (filename or file_path.name, file_path.read_bytes(), mime))],
        headers=hdr,
    )
    assert resp.status_code == 202, resp.text
    doc_id = resp.json()["items"][0]["document_id"]
    deadline = time.time() + timeout
    while time.time() < deadline:
        d = client.get(f"/api/firms/{firm_id}/clients/{ws_id}/documents/{doc_id}", headers=hdr).json()
        if d["status"] in ("READY", "FAILED"):
            return d
        time.sleep(0.15)
    raise AssertionError("Timed out waiting for document")


def test_embedding_dimension_is_exact_384():
    vec = compute_embedding("Northforge Steelworks GSTIN 05DEMOX0441J1ZX")
    assert len(vec) == 384


def test_ready_only_search_and_cache_invalidation(client, db_session):
    _, SessionMaker = db_session
    get_retrieval_cache().clear()
    firm_id, ws_id, hdr = _register_and_client(client, "cache@example.com", "Cache Firm", "Juniper")

    doc_ready = _upload_and_wait(
        client, firm_id, ws_id, hdr, FIXTURES_ROOT / "01_Juniper_Transit" / "01_steel_tax_invoice.pdf"
    )
    assert doc_ready["status"] == "READY"

    # Insert a synthetic QUEUED document + SearchChunk to verify READY-only filter blocks non-READY documents
    db = SessionMaker()
    try:
        queued_doc = Document(
            firm_id=firm_id,
            client_workspace_id=ws_id,
            original_filename="queued_secret.pdf",
            mime_type="application/pdf",
            extension=".pdf",
            size_bytes=123,
            sha256="a" * 64,
            storage_key="dummy/queued.pdf",
            status=DocumentStatus.QUEUED,
        )
        db.add(queued_doc)
        db.flush()
        db.add(
            SearchChunk(
                firm_id=firm_id,
                client_workspace_id=ws_id,
                document_id=queued_doc.id,
                chunk_index=0,
                page_start=1,
                page_end=1,
                section_title="Secret",
                chunk_type="narrative",
                content="UniqueSecretQueuedToken998877",
                anchor=f"doc:{queued_doc.id}:p1:c0",
                embedding=compute_embedding("UniqueSecretQueuedToken998877"),
            )
        )
        db.commit()
    finally:
        db.close()

    # Search for queued token must return zero results
    r_queued = client.post(
        f"/api/firms/{firm_id}/clients/{ws_id}/search",
        json={"query": "UniqueSecretQueuedToken998877"},
        headers=hdr,
    )
    assert r_queued.status_code == 200
    assert r_queued.json()["evidence"] == []

    # Cache MISS then Cache HIT
    r1 = client.post(
        f"/api/firms/{firm_id}/clients/{ws_id}/search",
        json={"query": "Northforge Steelworks"},
        headers=hdr,
    )
    assert r1.status_code == 200
    assert r1.json()["cache_status"] == "MISS"
    assert r1.headers["X-Cache"] == "MISS"
    assert len(r1.json()["evidence"]) >= 1
    v1 = r1.json()["index_version"]

    r2 = client.post(
        f"/api/firms/{firm_id}/clients/{ws_id}/search",
        json={"query": "  northforge   steelworks  "},
        headers=hdr,
    )
    assert r2.status_code == 200
    assert r2.json()["cache_status"] == "HIT"
    assert r2.headers["X-Cache"] == "HIT"

    # Uploading another document -> READY bumps index_version and invalidates old cache
    doc2 = _upload_and_wait(
        client, firm_id, ws_id, hdr, FIXTURES_ROOT / "01_Juniper_Transit" / "03_safety_footwear_invoice.pdf"
    )
    assert doc2["status"] == "READY"

    r3 = client.post(
        f"/api/firms/{firm_id}/clients/{ws_id}/search",
        json={"query": "Northforge Steelworks"},
        headers=hdr,
    )
    assert r3.status_code == 200
    assert r3.json()["index_version"] > v1
    assert r3.json()["cache_status"] == "MISS"


def test_long_agreement_buried_clause_honest_no_answer_and_citation_idor(client):
    get_retrieval_cache().clear()
    firm_a, ws_cedar, hdr_a = _register_and_client(client, "cedar@example.com", "Firm A", "Cedar Fulfilment")
    firm_b, ws_other, hdr_b = _register_and_client(client, "other@example.com", "Firm B", "Other Client")

    # Upload 24-page vendor agreement + cold chain service notice to Cedar
    d_notice = _upload_and_wait(
        client, firm_a, ws_cedar, hdr_a, FIXTURES_ROOT / "03_Cedar_Fulfilment" / "01_cold_chain_service_notice.pdf"
    )
    d_agree = _upload_and_wait(
        client, firm_a, ws_cedar, hdr_a, FIXTURES_ROOT / "03_Cedar_Fulfilment" / "02_vendor_agreement_24_pages.pdf"
    )
    assert d_notice["status"] == "READY"
    assert d_agree["status"] == "READY"

    # Query about delayed temperature-controlled shipment claim deadline should retrieve BOTH docs!
    chat_resp = client.post(
        f"/api/firms/{firm_a}/clients/{ws_cedar}/chat",
        json={"query": "What is the claim deadline for a delayed temperature-controlled shipment? Does the service notice state a different deadline, or does the agreement supply it?"},
        headers=hdr_a,
    )
    assert chat_resp.status_code == 200
    body = chat_resp.json()
    cited_docs = {ev["document_name"] for ev in body["evidence"]}
    assert "01_cold_chain_service_notice.pdf" in cited_docs
    assert "02_vendor_agreement_24_pages.pdf" in cited_docs

    # Authorized citation access works and returns image path (no raw disk path)
    cit_id = body["evidence"][0]["citation_id"]
    cit_detail = client.get(f"/api/firms/{firm_a}/clients/{ws_cedar}/citations/{cit_id}", headers=hdr_a)
    assert cit_detail.status_code == 200
    img_path = cit_detail.json()["page_image_path"]
    assert "/api/firms/" in img_path
    assert "storage" not in img_path.lower()
    assert client.get(img_path, headers=hdr_a).status_code == 200

    # Cross-firm IDOR attempt on citation & page image MUST be denied (403)
    assert client.get(f"/api/firms/{firm_a}/clients/{ws_cedar}/citations/{cit_id}", headers=hdr_b).status_code == 403
    assert client.get(img_path, headers=hdr_b).status_code == 403

    # Honest no-answer on unrelated question
    no_ans = client.post(
        f"/api/firms/{firm_a}/clients/{ws_cedar}/chat",
        json={"query": "What is the submarine nuclear reactor serial number?"},
        headers=hdr_a,
    )
    assert no_ans.status_code == 200
    assert no_ans.json()["content"] == "Not found in the indexed documents."
    assert no_ans.json()["evidence"] == []
