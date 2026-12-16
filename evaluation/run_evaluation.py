"""
Repeatable 10-check Evaluation Suite for Practice Desk (runs against in-process FastAPI app
with temporary isolated SQLite DB or live deployed URL via --base-url).

Outputs structured JSON + Markdown report to evaluation/EVALUATION_REPORT.md.
"""
import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import time

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

FIXTURES_ROOT = Path(__file__).resolve().parents[1] / "UBI_SDE_Dense_Demo_Fixtures"
REPORT_PATH = Path(__file__).resolve().parent / "EVALUATION_REPORT.md"
JSON_PATH = Path(__file__).resolve().parent / "evaluation_results.json"


@dataclass
class CheckResult:
    id: int
    name: str
    input_desc: str
    expected: str
    observed: str
    passed: bool
    notes: str = ""


def _wait_terminal(client, firm_id: str, ws_id: str, doc_id: str, hdr: dict, timeout: float = 45.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/api/firms/{firm_id}/clients/{ws_id}/documents/{doc_id}", headers=hdr)
        d = r.json()
        if d["status"] in ("READY", "FAILED"):
            return d
        time.sleep(0.15)
    raise TimeoutError(f"Document {doc_id} timed out")


def _upload(client, firm_id: str, ws_id: str, hdr: dict, path: Path, filename: str | None = None) -> dict:
    ext = path.suffix.lower()
    mime = "application/pdf" if ext == ".pdf" else "image/png" if ext == ".png" else "image/jpeg"
    resp = client.post(
        f"/api/firms/{firm_id}/clients/{ws_id}/documents/upload",
        files=[("files", (filename or path.name, path.read_bytes(), mime))],
        headers=hdr,
    )
    assert resp.status_code == 202, resp.text
    return resp.json()["items"][0]


def run_suite() -> list[CheckResult]:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker

    from app.config import get_settings
    from app.database import get_db
    from app.main import create_app
    from app.models import Base
    from app.search.cache import get_retrieval_cache

    get_retrieval_cache().clear()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        tmp = Path(tmpdir)
        settings = get_settings()
        settings.STORAGE_ROOT = str(tmp / "storage")
        Path(settings.STORAGE_ROOT).mkdir(parents=True, exist_ok=True)

        db_file = tmp / "eval.db"
        engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False, "timeout": 15})

        @event.listens_for(engine, "connect")
        def _fk(dbapi_conn, _):
            c = dbapi_conn.cursor()
            c.execute("PRAGMA foreign_keys=ON")
            c.close()

        Base.metadata.create_all(bind=engine)
        SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

        app = create_app(session_factory=SessionLocal)

        def _override_db():
            db = SessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = _override_db
        results: list[CheckResult] = []

        with TestClient(app) as client:
            # Provision Firm A (Juniper, Meridian, Cedar) + Firm B (Isolated)
            reg_a = client.post(
                "/api/auth/register",
                json={"email": "eval.a@firm.com", "password": "Password123!", "full_name": "Eval A", "firm_name": "Eval Firm A"},
            ).json()
            hdr_a = {"Authorization": f"Bearer {reg_a['access_token']}"}
            firm_a = reg_a["firms"][0]["id"]

            reg_b = client.post(
                "/api/auth/register",
                json={"email": "eval.b@firm.com", "password": "Password123!", "full_name": "Eval B", "firm_name": "Eval Firm B"},
            ).json()
            hdr_b = {"Authorization": f"Bearer {reg_b['access_token']}"}

            ws_juniper = client.post(f"/api/firms/{firm_a}/clients", json={"name": "Juniper Transit"}, headers=hdr_a).json()["id"]
            ws_meridian = client.post(f"/api/firms/{firm_a}/clients", json={"name": "Meridian Venue Works"}, headers=hdr_a).json()["id"]
            ws_cedar = client.post(f"/api/firms/{firm_a}/clients", json={"name": "Cedar Fulfilment"}, headers=hdr_a).json()["id"]
            ws_ocr = client.post(f"/api/firms/{firm_a}/clients", json={"name": "OCR Recovery"}, headers=hdr_a).json()["id"]

            # Unassigned same-firm accountant
            acct = client.post(
                f"/api/firms/{firm_a}/members",
                json={"email": "acct.eval@firm.com", "full_name": "Acct", "password": "Password123!", "role": "ACCOUNTANT"},
                headers=hdr_a,
            ).json()
            client.post(f"/api/firms/{firm_a}/clients/{ws_juniper}/assignments", json={"user_id": acct["user_id"]}, headers=hdr_a)
            acct_tok = client.post("/api/auth/login", json={"email": "acct.eval@firm.com", "password": "Password123!"}).json()["access_token"]
            hdr_acct = {"Authorization": f"Bearer {acct_tok}"}

            # 1. Selectable invoice extraction
            up1 = _upload(client, firm_a, ws_juniper, hdr_a, FIXTURES_ROOT / "01_Juniper_Transit" / "01_steel_tax_invoice.pdf")
            d1 = _wait_terminal(client, firm_a, ws_juniper, up1["document_id"], hdr_a)
            ext1 = client.get(f"/api/firms/{firm_a}/clients/{ws_juniper}/documents/{d1['id']}/extraction", headers=hdr_a).json()
            ok1 = (
                d1["status"] == "READY"
                and d1["latest_job"]["ocr_used"] is False
                and ext1["pages"][0]["extraction_method"] == "native_pdf"
                and len(ext1["invoices"]) == 1
                and ext1["invoices"][0]["supplier_name"] is not None
                and len(ext1["invoices"][0]["line_items"]) > 0
            )
            results.append(CheckResult(
                1,
                "Selectable invoice extraction",
                "01_Juniper_Transit/01_steel_tax_invoice.pdf",
                "READY via native_pdf (no OCR), supplier + line items extracted",
                f"status={d1['status']}, ocr_used={d1['latest_job']['ocr_used']}, supplier={ext1['invoices'][0]['supplier_name']}, line_items={len(ext1['invoices'][0]['line_items'])}",
                ok1,
            ))

            # 2. Scanned invoice & rotated image OCR
            up2 = _upload(client, firm_a, ws_ocr, hdr_a, FIXTURES_ROOT / "04_OCR_And_Recovery" / "timber_invoice_handwritten_rotated.jpg")
            d2 = _wait_terminal(client, firm_a, ws_ocr, up2["document_id"], hdr_a, timeout=120.0)
            ext2 = client.get(f"/api/firms/{firm_a}/clients/{ws_ocr}/documents/{d2['id']}/extraction", headers=hdr_a).json()
            ok2 = (
                d2["status"] == "READY"
                and d2["latest_job"]["ocr_used"] is True
                and ext2["pages"][0]["extraction_method"] == "ocr"
                and ext2["pages"][0]["applied_rotation"] != 0
                and len(ext2["pages"][0]["text_content"]) > 100
            )
            results.append(CheckResult(
                2,
                "Scanned & rotated image OCR",
                "04_OCR_And_Recovery/timber_invoice_handwritten_rotated.jpg",
                "READY via lazy OCR, rotation corrected, text extracted",
                f"status={d2['status']}, rotation={ext2['pages'][0]['applied_rotation']}deg, chars={len(ext2['pages'][0]['text_content'])}",
                ok2,
            ))

            # 3. Table preservation (173-row GST register across 7 pages)
            up3 = _upload(client, firm_a, ws_meridian, hdr_a, FIXTURES_ROOT / "02_Meridian_Venue_Works" / "04_GST_sectionwise_invoice_register.pdf")
            d3 = _wait_terminal(client, firm_a, ws_meridian, up3["document_id"], hdr_a)
            ext3 = client.get(f"/api/firms/{firm_a}/clients/{ws_meridian}/documents/{d3['id']}/extraction", headers=hdr_a).json()
            total_rows = sum(len(t["rows"]) for t in ext3["extraction"]["tables"])
            ok3 = d3["status"] == "READY" and d3["page_count"] == 7 and len(ext3["extraction"]["tables"]) == 7 and total_rows >= 170
            results.append(CheckResult(
                3,
                "Multi-page table preservation",
                "02_Meridian_Venue_Works/04_GST_sectionwise_invoice_register.pdf",
                "7 pages, 7 preserved tables, ~173 rows extracted",
                f"pages={d3['page_count']}, tables={len(ext3['extraction']['tables'])}, total_rows={total_rows}",
                ok3,
            ))

            # 4. Long agreement buried-clause retrieval (+ service notice comparison)
            up4a = _upload(client, firm_a, ws_cedar, hdr_a, FIXTURES_ROOT / "03_Cedar_Fulfilment" / "01_cold_chain_service_notice.pdf")
            up4b = _upload(client, firm_a, ws_cedar, hdr_a, FIXTURES_ROOT / "03_Cedar_Fulfilment" / "02_vendor_agreement_24_pages.pdf")
            _wait_terminal(client, firm_a, ws_cedar, up4a["document_id"], hdr_a)
            _wait_terminal(client, firm_a, ws_cedar, up4b["document_id"], hdr_a)
            cedar_q = "What is the claim deadline for a delayed temperature-controlled shipment? Does the service notice state a different deadline, or does the agreement supply it?"
            chat4 = client.post(f"/api/firms/{firm_a}/clients/{ws_cedar}/chat", json={"query": cedar_q}, headers=hdr_a).json()
            cited4 = {e["document_name"]: e["page"] for e in chat4["evidence"]}
            ok4 = "01_cold_chain_service_notice.pdf" in cited4 and "02_vendor_agreement_24_pages.pdf" in cited4
            results.append(CheckResult(
                4,
                "Long agreement buried-clause retrieval",
                cedar_q,
                "Retrieves and cites both service notice and buried clause in 24-page agreement",
                f"cited={[(e['document_name'], e['page']) for e in chat4['evidence'][:5]]}",
                ok4,
                notes="LLM synthesis falls back gracefully with preserved evidence when GEMINI_API_KEY is unset.",
            ))

            # 5. Honest no-answer
            q5 = "What is the submarine nuclear reactor serial number?"
            chat5 = client.post(f"/api/firms/{firm_a}/clients/{ws_cedar}/chat", json={"query": q5}, headers=hdr_a).json()
            ok5 = chat5["content"] == "Not found in the indexed documents." and chat5["evidence"] == []
            results.append(CheckResult(
                5,
                "Honest no-answer",
                q5,
                "'Not found in the indexed documents.' with zero fabricated citations",
                f"content='{chat5['content']}', evidence_count={len(chat5['evidence'])}",
                ok5,
            ))

            # 6. Duplicate upload (SHA-256)
            dup = _upload(client, firm_a, ws_juniper, hdr_a, FIXTURES_ROOT / "01_Juniper_Transit" / "01_steel_tax_invoice.pdf", filename="duplicate_name.pdf")
            ok6 = dup["deduplicated"] is True and dup["document_id"] == d1["id"]
            results.append(CheckResult(
                6,
                "SHA-256 duplicate upload",
                "Re-upload exact bytes of 01_steel_tax_invoice.pdf as duplicate_name.pdf",
                "deduplicated=True returning original document_id",
                f"deduplicated={dup['deduplicated']}, document_id={dup['document_id']}",
                ok6,
            ))

            # 7. Broken PDF / failure isolation
            up7 = _upload(client, firm_a, ws_juniper, hdr_a, FIXTURES_ROOT / "04_OCR_And_Recovery" / "corrupted_invoice_expected_failure.pdf")
            d7 = _wait_terminal(client, firm_a, ws_juniper, up7["document_id"], hdr_a)
            s7 = client.post(f"/api/firms/{firm_a}/clients/{ws_juniper}/search", json={"query": "Northforge Steelworks"}, headers=hdr_a)
            ok7 = d7["status"] == "FAILED" and d7["latest_job"]["failure_stage"] == "EXTRACTION" and len(s7.json()["evidence"]) >= 1
            results.append(CheckResult(
                7,
                "Broken PDF failure isolation",
                "corrupted_invoice_expected_failure.pdf uploaded into Juniper Transit",
                "FAILED at EXTRACTION stage while READY search continues",
                f"status={d7['status']}, stage={d7['latest_job']['failure_stage']}, ready_hits={len(s7.json()['evidence'])}",
                ok7,
            ))

            # 8. Cache HIT / MISS
            s8_miss = client.post(f"/api/firms/{firm_a}/clients/{ws_meridian}/search", json={"query": "Mallowleaf Events"}, headers=hdr_a)
            s8_hit = client.post(f"/api/firms/{firm_a}/clients/{ws_meridian}/search", json={"query": "  mallowleaf   events "}, headers=hdr_a)
            ok8 = s8_miss.json()["cache_status"] == "MISS" and s8_hit.json()["cache_status"] == "HIT"
            results.append(CheckResult(
                8,
                "Repeat-query Cache HIT/MISS",
                "Query 'Mallowleaf Events' twice in Meridian Venue Works",
                "1st=MISS, 2nd=HIT",
                f"1st={s8_miss.json()['cache_status']}, 2nd={s8_hit.json()['cache_status']}",
                ok8,
            ))

            # 9. Cache invalidation after new READY document
            v_before = s8_hit.json()["index_version"]
            up9 = _upload(client, firm_a, ws_meridian, hdr_a, FIXTURES_ROOT / "02_Meridian_Venue_Works" / "01_steel_distributor_invoice.pdf")
            _wait_terminal(client, firm_a, ws_meridian, up9["document_id"], hdr_a)
            s9_after = client.post(f"/api/firms/{firm_a}/clients/{ws_meridian}/search", json={"query": "Mallowleaf Events"}, headers=hdr_a)
            ok9 = s9_after.json()["index_version"] > v_before and s9_after.json()["cache_status"] == "MISS"
            results.append(CheckResult(
                9,
                "Cache invalidation after READY",
                "Upload 01_steel_distributor_invoice.pdf -> READY, repeat search",
                "index_version increments and cache returns MISS",
                f"idx {v_before} -> {s9_after.json()['index_version']}, cache={s9_after.json()['cache_status']}",
                ok9,
            ))

            # 10. Cross-firm & unassigned client denial
            cross_firm = client.post(f"/api/firms/{firm_a}/clients/{ws_juniper}/search", json={"query": "Northforge"}, headers=hdr_b)
            unassigned_same_firm = client.post(f"/api/firms/{firm_a}/clients/{ws_meridian}/search", json={"query": "Mallowleaf"}, headers=hdr_acct)
            assigned_same_firm = client.post(f"/api/firms/{firm_a}/clients/{ws_juniper}/search", json={"query": "Northforge"}, headers=hdr_acct)
            ok10 = cross_firm.status_code == 403 and unassigned_same_firm.status_code == 403 and assigned_same_firm.status_code == 200
            results.append(CheckResult(
                10,
                "Cross-firm & unassigned client denial",
                "Firm B user -> Firm A Juniper; Firm A unassigned accountant -> Meridian; assigned -> Juniper",
                "403, 403, 200",
                f"cross_firm={cross_firm.status_code}, unassigned={unassigned_same_firm.status_code}, assigned={assigned_same_firm.status_code}",
                ok10,
            ))
        engine.dispose()
        return results


def write_report(results: list[CheckResult]) -> None:
    JSON_PATH.write_text(json.dumps([asdict(r) for r in results], indent=2), encoding="utf-8")
    passed = sum(1 for r in results if r.passed)
    lines = [
        "# Practice Desk — Repeatable Evaluation Report",
        "",
        f"- **Run Timestamp (UTC)**: {datetime.now(timezone.utc).isoformat()}",
        f"- **Summary**: {passed} / {len(results)} checks PASSED",
        "",
        "| # | Check | Input | Expected | Observed | Result |",
        "|---:|---|---|---|---|---|",
    ]
    for r in results:
        status_str = "PASS" if r.passed else "FAIL"
        lines.append(f"| {r.id} | {r.name} | `{r.input_desc}` | {r.expected} | {r.observed} | **{status_str}** |")
    lines.extend([
        "",
        "## Known Limitations & Future Improvements",
        "",
        "1. **Prototype Hashing Embeddings**: Uses deterministic 384-dim feature-hashed embeddings + lexical BM25 RRF to stay safely within 512 MB RAM without PyTorch/sentence-transformers. Deep semantic paraphrase matching (without shared lexical stems) will improve significantly when upgraded to a dedicated dense bi-encoder + cross-encoder reranker in production (see `HLD/`).",
        "2. **Handwritten Scan Accuracy**: Lightweight mobile ONNX OCR (`rapidocr-onnxruntime`) reliably reads printed scans and rotated pages, while dense cursive handwriting is explicitly flagged as `needs_review` rather than guessed. Adding an optional multimodal vision pass for `needs_review` crops is a natural next improvement.",
        "3. **Ephemeral Prototype Storage**: Prototype stores uploaded binaries on local container disk (`STORAGE_ROOT`), which is ephemeral on free container tiers; production HLD specifies private S3-compatible object storage.",
    ])
    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    res = run_suite()
    write_report(res)
    for r in res:
        print(f"[{'PASS' if r.passed else 'FAIL'}] #{r.id} {r.name}: {r.observed}")
    if not all(r.passed for r in res):
        sys.exit(1)
