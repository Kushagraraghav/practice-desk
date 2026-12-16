from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.extraction.extractor import ExtractedPageData, iter_document_pages
from app.extraction.invoice_parser import extract_structured_invoice
from app.models.documents import Document, DocumentPage
from app.models.extraction import Extraction, ExtractionWarning, Invoice, InvoiceLineItem
from app.services.storage import resolve_storage_path


def run_extraction_stage(db: Session, document: Document) -> bool:
    """
    Stage 1 (EXTRACTION): Stream pages in reading order and persist each result immediately.
    """
    file_path = resolve_storage_path(document.storage_key)
    db.execute(delete(DocumentPage).where(DocumentPage.document_id == document.id))
    db.flush()
    page_count = 0
    ocr_used = False
    for p, page_used_ocr in iter_document_pages(file_path, document.extension):
        page_row = DocumentPage(
            firm_id=document.firm_id,
            client_workspace_id=document.client_workspace_id,
            document_id=document.id,
            page_number=p.page_number,
            extraction_method=p.extraction_method,
            text_content=p.text_content,
            blocks_json=p.blocks,
            tables_json=p.tables,
            confidence=p.confidence,
            needs_review=p.needs_review,
            width=p.width,
            height=p.height,
            applied_rotation=p.applied_rotation,
        )
        db.add(page_row)
        db.flush()
        db.expunge(page_row)
        page_count += 1
        ocr_used = ocr_used or page_used_ocr
        del p, page_row

    document.page_count = page_count
    db.flush()
    return ocr_used


def run_structuring_stage(db: Session, document: Document, pages: list[ExtractedPageData] | None = None) -> None:
    """
    Stage 2 (STRUCTURING): Idempotently extract structured tables, invoice fields, line items,
    and reconciliation / review warnings.
    """
    if pages is None:
        db_page_rows = db.scalars(
            select(DocumentPage)
            .where(DocumentPage.document_id == document.id)
            .order_by(DocumentPage.page_number.asc())
        ).yield_per(1)
        pages = []
        for dp in db_page_rows:
            pages.append(ExtractedPageData(
                page_number=dp.page_number,
                extraction_method=dp.extraction_method,
                text_content=dp.text_content,
                blocks=dp.blocks_json or [],
                tables=dp.tables_json or [],
                confidence=dp.confidence if dp.confidence is not None else 1.0,
                needs_review=dp.needs_review,
                width=dp.width or 0.0,
                height=dp.height or 0.0,
                applied_rotation=dp.applied_rotation,
            ))
            db.expunge(dp)

    structured = extract_structured_invoice(document.id, document.original_filename, pages)

    # Idempotent replace of structuring artifacts
    db.execute(delete(InvoiceLineItem).where(InvoiceLineItem.document_id == document.id))
    db.execute(delete(Invoice).where(Invoice.document_id == document.id))
    db.execute(delete(ExtractionWarning).where(ExtractionWarning.document_id == document.id))
    db.execute(delete(Extraction).where(Extraction.document_id == document.id))
    db.flush()

    all_tables = []
    for p in pages:
        for t in p.tables:
            all_tables.append(t)

    db.add(
        Extraction(
            firm_id=document.firm_id,
            client_workspace_id=document.client_workspace_id,
            document_id=document.id,
            document_type=structured["document_type"],
            summary_json=structured["summary"],
            structured_tables_json=all_tables,
            extraction_version="v1",
        )
    )

    inv_data = structured.get("invoice")
    if inv_data:
        inv = Invoice(
            firm_id=document.firm_id,
            client_workspace_id=document.client_workspace_id,
            document_id=document.id,
            invoice_index=inv_data["invoice_index"],
            vendor_name=inv_data["vendor_name"],
            vendor_gstin=inv_data["vendor_gstin"],
            supplier_name=inv_data["supplier_name"],
            manufacturer_name=inv_data["manufacturer_name"],
            manufacturer_gstin=inv_data["manufacturer_gstin"],
            bill_to_name=inv_data["bill_to_name"],
            invoice_number=inv_data["invoice_number"],
            invoice_date=inv_data["invoice_date"],
            currency=inv_data["currency"],
            displayed_total=inv_data["displayed_total"],
            calculated_row_total=inv_data["calculated_row_total"],
            has_mismatch=inv_data["has_mismatch"],
            provenance_json=inv_data["provenance"],
        )
        db.add(inv)
        db.flush()

        for item in inv_data["line_items"]:
            db.add(
                InvoiceLineItem(
                    firm_id=document.firm_id,
                    client_workspace_id=document.client_workspace_id,
                    invoice_id=inv.id,
                    document_id=document.id,
                    line_index=item["line_index"],
                    description=item["description"],
                    quantity=item["quantity"],
                    unit_price=item["unit_price"],
                    tax_amount=item["tax_amount"],
                    amount=item["amount"],
                    page_number=item["page_number"],
                    provenance_json=item["provenance"],
                )
            )

    for w in structured.get("warnings", []):
        db.add(
            ExtractionWarning(
                firm_id=document.firm_id,
                client_workspace_id=document.client_workspace_id,
                document_id=document.id,
                page_number=w.get("page_number"),
                warning_type=w["warning_type"],
                status=w["status"],
                reason=w["reason"],
                details_json=w.get("details"),
                provenance_json=w.get("provenance"),
            )
        )
    db.flush()
