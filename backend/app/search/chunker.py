from dataclasses import dataclass
import re

from app.models.documents import Document, DocumentPage

HEADING_RE = re.compile(
    r"^(?:(?:CLAUSE|SECTION|ARTICLE|SCHEDULE|ANNEX|APPENDIX|PART)\s+[\dA-ZIVX.]+|"
    r"\d+(?:\.\d+){0,3}[\.)]\s+[A-Z][A-Za-z0-9 ,/&()-]{2,}|"
    r"[A-Z][A-Z0-9 /&,-]{4,60})$"
)


@dataclass
class ChunkDraft:
    chunk_index: int
    page_start: int
    page_end: int
    section_title: str | None
    chunk_type: str  # narrative | clause | table
    content: str
    anchor: str
    provenance_json: dict


def _detect_heading(text: str) -> str | None:
    for line in text.splitlines():
        s = line.strip()
        if 3 <= len(s) <= 110 and HEADING_RE.match(s):
            return s
    return None


def chunk_document_pages(document: Document, pages: list[DocumentPage]) -> list[ChunkDraft]:
    """
    Structure-aware chunker:
    - Preserves headings/clauses and keeps surrounding context across page paragraphs.
    - Keeps structured tables as table chunks with repeated headers across large registers.
    """
    chunks: list[ChunkDraft] = []
    current_section: str | None = None

    for page in sorted(pages, key=lambda p: p.page_number):
        pnum = page.page_number
        blocks = page.blocks_json or []

        # 1. Narrative / clause blocks on page
        page_segments: list[tuple[str, str | None, list[float] | None]] = []
        if blocks:
            for b in blocks:
                btext = str(b.get("text", "")).strip()
                if not btext:
                    continue
                heading = _detect_heading(btext)
                if heading:
                    current_section = heading
                page_segments.append((btext, current_section, b.get("bbox")))
        elif page.text_content.strip():
            for para in page.text_content.split("\n\n"):
                ptext = para.strip()
                if not ptext:
                    continue
                heading = _detect_heading(ptext)
                if heading:
                    current_section = heading
                page_segments.append((ptext, current_section, None))

        # Group segments into ~1200-char chunks with ~200-char trailing overlap on same page
        buf: list[str] = []
        buf_len = 0
        buf_section: str | None = current_section
        buf_bbox: list[float] | None = None
        part_idx = 0

        def _flush_buf():
            nonlocal part_idx, buf, buf_len, buf_bbox
            if not buf:
                return
            joined = "\n\n".join(buf).strip()
            if len(joined) < 10:
                buf = []
                buf_len = 0
                return
            prefix = f"[{document.original_filename} | Page {pnum}" + (f" | {buf_section}]" if buf_section else "]")
            content = f"{prefix}\n{joined}"
            chunks.append(
                ChunkDraft(
                    chunk_index=len(chunks),
                    page_start=pnum,
                    page_end=pnum,
                    section_title=buf_section,
                    chunk_type="clause" if (buf_section and any(k in buf_section.lower() for k in ("clause", "section", "article", "notice", "deadline", "claim"))) else "narrative",
                    content=content,
                    anchor=f"doc:{document.id}:p{pnum}:c{part_idx}",
                    provenance_json={
                        "document_id": document.id,
                        "page_number": pnum,
                        "section": buf_section,
                        "bbox": buf_bbox,
                        "extraction_method": page.extraction_method,
                        "confidence": page.confidence,
                    },
                )
            )
            part_idx += 1
            # Keep last segment as context overlap if > 1 segment
            if len(buf) > 1 and len(buf[-1]) < 400:
                overlap = buf[-1]
                buf = [overlap]
                buf_len = len(overlap)
            else:
                buf = []
                buf_len = 0
            buf_bbox = None

        for seg_text, seg_section, seg_bbox in page_segments:
            # Flush before a new major heading if buffer already substantial
            if seg_section != buf_section and buf_len >= 400:
                _flush_buf()
                buf_section = seg_section
            if buf_section is None:
                buf_section = seg_section
            if buf_bbox is None and seg_bbox:
                buf_bbox = seg_bbox

            if buf_len + len(seg_text) > 1350 and buf:
                _flush_buf()
                buf_section = seg_section
                buf_bbox = seg_bbox

            buf.append(seg_text)
            buf_len += len(seg_text)

        _flush_buf()

        # 2. Structured table chunks (preserve headers on every chunk slice)
        for t_idx, tbl in enumerate(page.tables_json or []):
            headers = tbl.get("headers") or []
            rows = tbl.get("rows") or []
            if not headers and not rows:
                continue
            header_line = " | ".join(headers)
            batch_size = 15
            for start in range(0, max(1, len(rows)), batch_size):
                row_slice = rows[start : start + batch_size]
                body_lines = [" | ".join(r) for r in row_slice]
                table_text = (
                    f"[{document.original_filename} | Page {pnum} | Table {t_idx + 1} rows {start + 1}-{start + len(row_slice)}]\n"
                    f"Headers: {header_line}\n" + "\n".join(body_lines)
                )
                chunks.append(
                    ChunkDraft(
                        chunk_index=len(chunks),
                        page_start=pnum,
                        page_end=pnum,
                        section_title=f"Table {t_idx + 1}",
                        chunk_type="table",
                        content=table_text,
                        anchor=f"doc:{document.id}:p{pnum}:tbl{t_idx}:s{start}",
                        provenance_json={
                            "document_id": document.id,
                            "page_number": pnum,
                            "bbox": tbl.get("bbox"),
                            "extraction_method": page.extraction_method,
                            "confidence": page.confidence,
                        },
                    )
                )

    return chunks
