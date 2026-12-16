from dataclasses import dataclass, field
import logging
from pathlib import Path
from typing import Iterator

import fitz
from PIL import Image, UnidentifiedImageError

from app.config import get_settings
from app.extraction.ocr_engine import ocr_pil_image
from app.extraction.table_parser import extract_tables_from_fitz_page, extract_tables_from_ocr_lines
from app.services.storage import CorruptDocumentError

logger = logging.getLogger(__name__)


@dataclass
class ExtractedPageData:
    page_number: int  # 1-based
    extraction_method: str  # native_pdf | ocr
    text_content: str
    blocks: list[dict] = field(default_factory=list)
    tables: list[dict] = field(default_factory=list)
    confidence: float = 1.0
    needs_review: bool = False
    low_confidence_regions: list[dict] = field(default_factory=list)
    width: float = 0.0
    height: float = 0.0
    applied_rotation: int = 0


def _is_native_text_adequate(text: str) -> bool:
    stripped = text.strip()
    if len(stripped) < 40:
        return False
    alnum_or_space = sum(1 for ch in stripped if ch.isalnum() or ch.isspace() or ch in ".,;:/-()|₹$%#&")
    ratio = alnum_or_space / max(1, len(stripped))
    return ratio >= 0.72


def iter_document_pages(file_path: Path, extension: str) -> Iterator[tuple[ExtractedPageData, bool]]:
    """
    Yield extracted pages in reading order and whether OCR was used on that page.
    Page image and pixmap buffers are released before the next page is processed.
    Raises CorruptDocumentError on malformed/unreadable input.
    """
    settings = get_settings()
    ext = extension.lower()
    if ext in {".png", ".jpg", ".jpeg"}:
        if not settings.OCR_ENABLED:
            raise CorruptDocumentError("OCR is disabled in configuration; cannot process image files.")
        try:
            with Image.open(file_path) as img:
                img.load()
                ocr_res = ocr_pil_image(img, try_rotations=True)
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise CorruptDocumentError(f"Unreadable image file: {type(exc).__name__}") from exc

        tables = extract_tables_from_ocr_lines(ocr_res.lines, page_number=1)
        needs_review = bool(
            ocr_res.mean_confidence < 0.72
            or len(ocr_res.low_confidence_regions) > 0
            or len(ocr_res.text.strip()) < 15
        )
        blocks = [
            {"text": l.text, "bbox": l.bbox, "confidence": l.confidence}
            for l in ocr_res.lines
        ]
        page = ExtractedPageData(
            page_number=1,
            extraction_method="ocr",
            text_content=ocr_res.text,
            blocks=blocks,
            tables=tables,
            confidence=ocr_res.mean_confidence,
            needs_review=needs_review,
            low_confidence_regions=ocr_res.low_confidence_regions,
            width=float(ocr_res.width),
            height=float(ocr_res.height),
            applied_rotation=ocr_res.applied_rotation,
        )
        del ocr_res
        yield page, True
        return

    if ext == ".pdf":
        try:
            doc = fitz.open(str(file_path))
        except Exception as exc:
            raise CorruptDocumentError("Failed to open PDF: file may be corrupted or truncated.") from exc

        try:
            if doc.page_count == 0:
                raise CorruptDocumentError("PDF contains zero pages.")
            if doc.page_count > settings.MAX_PAGES_PER_PDF:
                raise CorruptDocumentError(f"PDF exceeds maximum allowed page limit ({settings.MAX_PAGES_PER_PDF}).")

            for idx in range(doc.page_count):
                page_number = idx + 1
                fitz_page = doc[idx]
                rect = fitz_page.rect

                # Extract native text blocks in reading order
                raw_blocks = fitz_page.get_text("blocks") or []
                text_blocks = [b for b in raw_blocks if len(b) >= 7 and b[6] == 0 and str(b[4]).strip()]
                text_blocks.sort(key=lambda b: b[5])  # PyMuPDF block reading order

                native_text = "\n\n".join(str(b[4]).strip() for b in text_blocks)

                if _is_native_text_adequate(native_text):
                    tables = extract_tables_from_fitz_page(fitz_page, page_number=page_number)
                    blocks = [
                        {
                            "text": str(b[4]).strip(),
                            "bbox": [round(float(b[0]), 1), round(float(b[1]), 1), round(float(b[2]), 1), round(float(b[3]), 1)],
                            "confidence": 1.0,
                        }
                        for b in text_blocks
                    ]
                    page_data = ExtractedPageData(
                        page_number=page_number,
                        extraction_method="native_pdf",
                        text_content=native_text,
                        blocks=blocks,
                        tables=tables,
                        confidence=0.99,
                        needs_review=False,
                        width=float(rect.width),
                        height=float(rect.height),
                    )
                    del raw_blocks, text_blocks, native_text
                    yield page_data, False
                else:
                    if not settings.OCR_ENABLED:
                        page_data = ExtractedPageData(
                            page_number=page_number,
                            extraction_method="native_pdf",
                            text_content=native_text,
                            blocks=[],
                            tables=[],
                            confidence=0.0,
                            needs_review=True,
                            low_confidence_regions=[{"reason": "No selectable text and OCR disabled"}],
                            width=float(rect.width),
                            height=float(rect.height),
                        )
                        del raw_blocks, text_blocks, native_text
                        yield page_data, False
                        continue

                    # Scanned / image-only / sparse-text page -> render and invoke lazy OCR
                    mat = fitz.Matrix(200.0 / 72.0, 200.0 / 72.0)
                    pix = fitz_page.get_pixmap(matrix=mat, alpha=False)
                    try:
                        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                    finally:
                        del pix
                    try:
                        ocr_res = ocr_pil_image(img, try_rotations=True)
                    finally:
                        img.close()
                    tables = extract_tables_from_ocr_lines(ocr_res.lines, page_number=page_number)
                    needs_review = bool(
                        ocr_res.mean_confidence < 0.72
                        or len(ocr_res.low_confidence_regions) > 0
                        or len(ocr_res.text.strip()) < 15
                    )
                    blocks = [
                        {"text": l.text, "bbox": l.bbox, "confidence": l.confidence}
                        for l in ocr_res.lines
                    ]
                    page_data = ExtractedPageData(
                        page_number=page_number,
                        extraction_method="ocr",
                        text_content=ocr_res.text,
                        blocks=blocks,
                        tables=tables,
                        confidence=ocr_res.mean_confidence,
                        needs_review=needs_review,
                        low_confidence_regions=ocr_res.low_confidence_regions,
                        width=float(ocr_res.width),
                        height=float(ocr_res.height),
                        applied_rotation=ocr_res.applied_rotation,
                    )
                    del ocr_res, raw_blocks, text_blocks, native_text
                    yield page_data, True
        finally:
            doc.close()
        return

    raise CorruptDocumentError(f"Unsupported extension '{ext}'.")


def extract_document_pages(file_path: Path, extension: str) -> tuple[list[ExtractedPageData], bool]:
    """Compatibility wrapper for callers that require the complete page list."""
    pages: list[ExtractedPageData] = []
    ocr_used = False
    for page, page_used_ocr in iter_document_pages(file_path, extension):
        pages.append(page)
        ocr_used = ocr_used or page_used_ocr
    return pages, ocr_used
