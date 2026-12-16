from decimal import Decimal, InvalidOperation
import re
from typing import Any

from app.extraction.extractor import ExtractedPageData

# Matches standard 15-char GSTIN or synthetic demo GSTIN samples like 05DEMOX0441J1ZX / DEMO-...
GSTIN_RE = re.compile(r"\b(\d{2}[A-Z0-9]{5}\d{4}[A-Z0-9]{4}|DEMO-[A-Z0-9-]+)\b", re.IGNORECASE)


def parse_nullable_decimal(raw: str | None) -> Decimal | None:
    """
    Parse a numeric string into Decimal, strictly distinguishing missing/blank from explicit zero.
    Missing, empty, '-', 'N/A', 'NA' -> None (NULL).
    Explicit '0', '0.00' -> Decimal('0.00').
    """
    if raw is None:
        return None
    s = str(raw).strip()
    if not s or s in {"-", "--", "—", "N/A", "NA", "nil", "NIL", "null", "NULL"}:
        return None

    # Strip currency symbols, commas, units like "35 M", "20 EA" -> keep leading/trailing numeric token
    cleaned = re.sub(r"(?i)\b(INR|USD|EUR|GBP|RS\.?|EA|PCS|NOS|KG|MT|M|L)\b", "", s)
    cleaned = cleaned.replace(",", "").replace("₹", "").replace("$", "").strip()
    # Extract first signed decimal number
    m = re.search(r"[-+]?\d+(?:\.\d+)?", cleaned)
    if not m:
        return None
    try:
        return Decimal(m.group(0))
    except InvalidOperation:
        return None


def classify_document(full_text: str, filename: str) -> str:
    low = (full_text + " " + filename).lower()
    if "credit note" in low or "credit memo" in low:
        return "credit_note"
    if "invoice register" in low or ("gst" in low and "section-wise" in low):
        return "gst_register"
    if "agreement" in low or "whereas" in low or "indemnity" in low or "clause" in low:
        return "agreement"
    if "service notice" in low or "incident log" in low or "notice" in low:
        return "notice"
    if "registration" in low and ("manufacturer" in low or "certificate" in low):
        return "registration"
    if "receiving log" in low or "receiving register" in low:
        return "receiving_log"
    if "invoice" in low or "tax invoice" in low or "challan" in low:
        return "invoice"
    return "general"


def _extract_labeled_value(text: str, labels: list[str]) -> str | None:
    for label in labels:
        pattern = re.compile(
            rf"(?im)^\s*(?:{label})\s*[:\-]\s*(.+?)\s*$"
        )
        m = pattern.search(text)
        if m:
            val = m.group(1).strip()
            if val:
                return val[:500]
    return None


def _extract_section_entity(text: str, section_headers: list[str]) -> tuple[str | None, str | None]:
    """
    Look for a named section block (e.g. SUPPLIER / BILLED FROM) and extract (name, gstin)
    from the lines immediately following that section header without conflating roles.
    """
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for idx, line in enumerate(lines):
        low = line.lower()
        if any(h in low for h in section_headers):
            window = lines[idx : min(len(lines), idx + 8)]
            name = None
            gstin = None
            for wline in window[1:]:
                wlow = wline.lower()
                if any(stop in wlow for stop in ("buyer", "bill to", "consignee", "ship to", "reference /", "dispatch")):
                    break
                if name is None and any(k in wlow for k in ("legal name:", "name:", "supplier:", "vendor:", "manufacturer:")):
                    name = wline.split(":", 1)[1].strip()
                elif name is None and ":" not in wline and len(wline) > 2 and "gstin" not in wlow:
                    name = wline
                if gstin is None and "gstin" in wlow:
                    gm = GSTIN_RE.search(wline)
                    if gm:
                        gstin = gm.group(1)
                    elif ":" in wline:
                        cand = wline.split(":", 1)[1].strip()
                        if cand:
                            gstin = cand.split()[0]
            if name or gstin:
                return name, gstin
    return None, None


def _extract_currency(text: str) -> str | None:
    if "INR" in text or "₹" in text or re.search(r"\bRs\.?\b", text):
        return "INR"
    if "USD" in text or "$" in text:
        return "USD"
    if "EUR" in text or "€" in text:
        return "EUR"
    return None


def _extract_displayed_total(text: str) -> tuple[Decimal | None, str | None]:
    patterns = [
        r"(?im)(?:grand\s+total|invoice\s+total|total\s+payable|net\s+payable|total\s+invoice\s+value|final\s+total|total\s+amount)\s*(?:\([^)]*\))?\s*[:\-]?\s*(?:INR|USD|EUR|Rs\.?|₹|\$)?\s*([\d,]+\.\d{1,2}|\d[\d,]*)",
        r"(?im)^\s*total\s*[:\-]\s*(?:INR|USD|EUR|Rs\.?|₹|\$)?\s*([\d,]+\.\d{1,2}|\d[\d,]*)\s*$",
    ]
    for pat in patterns:
        matches = list(re.finditer(pat, text))
        if matches:
            last = matches[-1]
            val = parse_nullable_decimal(last.group(1))
            if val is not None:
                return val, last.group(0).strip()
    return None, None


def _map_table_columns(headers: list[str]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for idx, h in enumerate(headers):
        low = h.lower()
        if "desc" in low or "item" in low or "particular" in low or "goods" in low:
            mapping.setdefault("description", idx)
        elif "qty" in low or "quantity" in low:
            mapping.setdefault("quantity", idx)
        elif "rate" in low or "unit price" in low or "price" in low:
            mapping.setdefault("unit_price", idx)
        elif "taxable" in low:
            mapping.setdefault("taxable_amount", idx)
        elif ("gst" in low or "tax" in low) and "total" not in low and "gstin" not in low:
            mapping.setdefault("tax_amount", idx)
        elif "total" in low or "amount" in low or "value" in low:
            mapping.setdefault("amount", idx)
    return mapping


def extract_structured_invoice(
    document_id: str,
    filename: str,
    pages: list[ExtractedPageData],
) -> dict[str, Any]:
    """
    Generic, non-hardcoded invoice & warning extractor across all pages.
    Preserves Null vs Zero, keeps business roles separate, and detects row-vs-displayed total discrepancies.
    """
    full_text = "\n\n".join(p.text_content for p in pages)
    doc_type = classify_document(full_text, filename)

    # Extract distinct business entities
    supplier_name, supplier_gstin = _extract_section_entity(
        full_text, ["supplier / billed from", "supplier", "sold by", "seller", "billed from"]
    )
    if not supplier_name:
        supplier_name = _extract_labeled_value(full_text, [r"supplier(?:\s+name)?", r"vendor(?:\s+name)?", r"seller(?:\s+name)?", r"from"])

    manufacturer_name, manufacturer_gstin = _extract_section_entity(
        full_text, ["manufacturer", "manufactured by", "mfg"]
    )
    if not manufacturer_name:
        manufacturer_name = _extract_labeled_value(full_text, [r"manufacturer(?:\s+name)?", r"manufactured\s+by"])

    bill_to_name, _ = _extract_section_entity(full_text, ["buyer / bill to", "bill to", "billed to", "buyer"])
    if not bill_to_name:
        bill_to_name = _extract_labeled_value(full_text, [r"bill\s*to", r"buyer(?:\s+name)?"])

    invoice_number = _extract_labeled_value(
        full_text, [r"document\s+no\.?", r"invoice\s*(?:no\.?|number|#)", r"credit\s*note\s*(?:no\.?|number)"]
    )
    invoice_date = _extract_labeled_value(full_text, [r"invoice\s*date", r"document\s*date", r"date"])
    currency = _extract_currency(full_text)
    displayed_total, total_source = _extract_displayed_total(full_text)

    # Extract line items from structured tables across pages
    line_items: list[dict] = []
    for p in pages:
        for t_idx, tbl in enumerate(p.tables):
            headers = tbl.get("headers") or []
            col_map = _map_table_columns(headers)
            if "description" not in col_map and "amount" not in col_map and "taxable_amount" not in col_map:
                continue
            for r_idx, row in enumerate(tbl.get("rows") or []):
                def _cell(key: str) -> str | None:
                    ci = col_map.get(key)
                    if ci is None or ci >= len(row):
                        return None
                    return row[ci]

                desc = _cell("description")
                # Skip summary/total rows inside tables
                if desc and any(k in desc.lower() for k in ("grand total", "sub total", "subtotal", "page total")):
                    continue

                qty = parse_nullable_decimal(_cell("quantity"))
                unit_price = parse_nullable_decimal(_cell("unit_price"))
                tax_amt = parse_nullable_decimal(_cell("tax_amount"))
                amt = parse_nullable_decimal(_cell("amount"))
                if amt is None:
                    amt = parse_nullable_decimal(_cell("taxable_amount"))

                # Only include meaningful line items
                if desc or amt is not None or qty is not None:
                    line_items.append(
                        {
                            "line_index": len(line_items),
                            "description": desc,
                            "quantity": qty,
                            "unit_price": unit_price,
                            "tax_amount": tax_amt,
                            "amount": amt,
                            "page_number": p.page_number,
                            "provenance": {
                                "document_id": document_id,
                                "page_number": p.page_number,
                                "anchor": f"doc:{document_id}:p{p.page_number}:tbl{t_idx}:r{r_idx}",
                                "source_text": " | ".join(row),
                                "bbox": tbl.get("bbox"),
                                "extraction_method": p.extraction_method,
                                "confidence": p.confidence,
                            },
                        }
                    )

    # Calculate row total independently when line items carry amounts
    amounts = [item["amount"] for item in line_items if item["amount"] is not None]
    calculated_row_total: Decimal | None = None
    if amounts:
        calculated_row_total = sum(amounts, Decimal("0.00"))
        # Include explicit row tax amounts if 'amount' came from taxable_amount column without tax included
        taxes = [item["tax_amount"] for item in line_items if item["tax_amount"] is not None]
        if taxes and displayed_total is not None:
            with_tax = calculated_row_total + sum(taxes, Decimal("0.00"))
            if abs(with_tax - displayed_total) < abs(calculated_row_total - displayed_total):
                calculated_row_total = with_tax

    warnings: list[dict] = []
    has_mismatch = False
    if (
        doc_type in {"invoice", "credit_note"}
        and displayed_total is not None
        and calculated_row_total is not None
        and abs(displayed_total - calculated_row_total) > Decimal("1.00")
    ):
        has_mismatch = True
        warnings.append(
            {
                "page_number": 1,
                "warning_type": "invoice_total_mismatch",
                "status": "mismatch",
                "reason": (
                    f"Calculated line-item total ({calculated_row_total}) differs from "
                    f"displayed document total ({displayed_total}). Displayed total preserved."
                ),
                "details": {
                    "displayed_total": str(displayed_total),
                    "calculated_row_total": str(calculated_row_total),
                    "difference": str(displayed_total - calculated_row_total),
                    "line_item_count": len(line_items),
                },
                "provenance": {
                    "document_id": document_id,
                    "page_number": 1,
                    "source_text": total_source or "",
                    "anchor": f"doc:{document_id}:p1:total",
                },
            }
        )

    # Also add explicit needs_review warnings for handwritten/low-confidence OCR pages
    for p in pages:
        if p.needs_review:
            warnings.append(
                {
                    "page_number": p.page_number,
                    "warning_type": "needs_review",
                    "status": "needs_review",
                    "reason": "Ambiguous, handwritten, or low-confidence OCR content; manual verification recommended.",
                    "details": {
                        "extraction_method": p.extraction_method,
                        "mean_confidence": p.confidence,
                        "low_confidence_regions": p.low_confidence_regions[:15],
                        "applied_rotation": p.applied_rotation,
                    },
                    "provenance": {
                        "document_id": document_id,
                        "page_number": p.page_number,
                        "anchor": f"doc:{document_id}:p{p.page_number}:ocr_review",
                        "extraction_method": p.extraction_method,
                        "confidence": p.confidence,
                    },
                }
            )

    invoice_record = None
    if doc_type in {"invoice", "credit_note"} or invoice_number or displayed_total is not None or line_items:
        invoice_record = {
            "invoice_index": 0,
            "vendor_name": supplier_name,
            "vendor_gstin": supplier_gstin,
            "supplier_name": supplier_name,
            "manufacturer_name": manufacturer_name,
            "manufacturer_gstin": manufacturer_gstin,
            "bill_to_name": bill_to_name,
            "invoice_number": invoice_number,
            "invoice_date": invoice_date,
            "currency": currency,
            "displayed_total": displayed_total,
            "calculated_row_total": calculated_row_total,
            "has_mismatch": has_mismatch,
            "provenance": {
                "document_id": document_id,
                "page_number": 1,
                "anchor": f"doc:{document_id}:p1:invoice",
                "total_source": total_source,
            },
            "line_items": line_items,
        }

    return {
        "document_type": doc_type,
        "summary": {
            "document_type": doc_type,
            "page_count": len(pages),
            "table_count": sum(len(p.tables) for p in pages),
            "line_item_count": len(line_items),
            "warning_count": len(warnings),
            "supplier_name": supplier_name,
            "manufacturer_name": manufacturer_name,
            "invoice_number": invoice_number,
            "currency": currency,
        },
        "invoice": invoice_record,
        "warnings": warnings,
    }
