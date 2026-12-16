import re
from typing import Any


def _clean_cell(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def extract_tables_from_fitz_page(page: Any, page_number: int) -> list[dict]:
    """
    Extract structured tables from a PyMuPDF page using:
    1) Built-in bordered table detection (`find_tables()`), and
    2) Coordinate-clustered columnar table detection for borderless/whitespace-aligned PDFs.
    """
    tables: list[dict] = []

    # 1. Try PyMuPDF bordered tables first
    try:
        found = page.find_tables()
        for idx, tbl in enumerate(found.tables):
            raw_rows = tbl.extract() or []
            cleaned = [[_clean_cell(c or "") for c in row] for row in raw_rows if any((c or "").strip() for c in row)]
            if len(cleaned) >= 2:
                headers = cleaned[0]
                rows = cleaned[1:]
                tables.append(
                    {
                        "table_index": idx,
                        "page_number": page_number,
                        "headers": headers,
                        "rows": rows,
                        "bbox": [round(float(v), 1) for v in tbl.bbox],
                        "method": "fitz_bordered",
                    }
                )
    except Exception:
        pass

    if tables:
        return tables

    # 2. Coordinate-based columnar table detector from words
    words = page.get_text("words")  # (x0, y0, x1, y1, word, block_no, line_no, word_no)
    if not words:
        return tables

    # Cluster words into visual horizontal lines (tolerance ~3.5pt)
    lines: list[dict] = []
    for w in sorted(words, key=lambda item: ((item[1] + item[3]) / 2.0, item[0])):
        x0, y0, x1, y1, text = float(w[0]), float(w[1]), float(w[2]), float(w[3]), w[4]
        cy = (y0 + y1) / 2.0
        if lines and abs(cy - lines[-1]["cy"]) <= 4.0:
            lines[-1]["words"].append((x0, y0, x1, y1, text))
            lines[-1]["y0"] = min(lines[-1]["y0"], y0)
            lines[-1]["y1"] = max(lines[-1]["y1"], y1)
        else:
            lines.append({"cy": cy, "y0": y0, "y1": y1, "words": [(x0, y0, x1, y1, text)]})

    # Segment each line into column spans (gap >= 10pt separates distinct cells)
    for line in lines:
        sorted_words = sorted(line["words"], key=lambda item: item[0])
        cells: list[dict] = []
        for x0, y0, x1, y1, text in sorted_words:
            if cells and (x0 - cells[-1]["x1"]) < 10.0:
                cells[-1]["text"] += " " + text
                cells[-1]["x1"] = max(cells[-1]["x1"], x1)
            else:
                cells.append({"x0": x0, "x1": x1, "text": text})
        line["cells"] = cells

    # Detect contiguous runs of multi-cell lines sharing column anchors (>= 3 columns)
    i = 0
    while i < len(lines):
        if len(lines[i]["cells"]) < 3:
            i += 1
            continue

        # Check if this looks like a table header + rows (at least 2 consecutive multi-cell lines
        # with compatible column x0 positions, and not a 2-column form block)
        header_cells = lines[i]["cells"]
        if len(header_cells) < 4:
            # Allow 3-column table only if next >= 2 lines align closely with same 3 x0 anchors
            if i + 2 >= len(lines):
                i += 1
                continue

        col_anchors = [c["x0"] for c in header_cells]
        # Avoid false positives on metadata lines containing ':' in key-value blocks
        header_text_joined = " ".join(c["text"] for c in header_cells)
        if header_text_joined.count(":") >= 2 and not any(
            kw in header_text_joined.lower() for kw in ("qty", "rate", "amount", "gst", "tax", "hsn", "description", "section")
        ):
            i += 1
            continue

        matched_rows: list[dict] = [lines[i]]
        j = i + 1
        while j < len(lines):
            row_cells = lines[j]["cells"]
            # Allow sparse rows with >= 2 cells aligning to known column anchors
            if len(row_cells) < 2:
                break
            # Check vertical gap (large gap > 28pt usually ends table)
            if (lines[j]["y0"] - lines[j - 1]["y1"]) > 28.0:
                break
            # Check alignment: majority of cells align within 25pt of an anchor (or right-aligned inside col span)
            aligned = 0
            for c in row_cells:
                if any(abs(c["x0"] - ax) <= 28.0 for ax in col_anchors) or c["x0"] >= col_anchors[0] - 5:
                    aligned += 1
            if aligned == len(row_cells) and not ("subtotal" in row_cells[0]["text"].lower() and len(row_cells) <= 2):
                matched_rows.append(lines[j])
                j += 1
            else:
                break

        if len(matched_rows) >= 3 and len(col_anchors) >= 4:
            # Build column boundaries from midpoints between adjacent header anchors
            # Refine column anchors using observed cell starts across all matched rows
            col_bounds: list[tuple[float, float]] = []
            for idx_c, ax in enumerate(col_anchors):
                left = 0.0 if idx_c == 0 else (col_anchors[idx_c - 1] + ax) / 2.0 - 8.0
                # Wait: better midpoint split without overlap
                left = -1e6 if idx_c == 0 else (col_anchors[idx_c - 1] + ax) / 2.0
                right = 1e6 if idx_c == len(col_anchors) - 1 else (ax + col_anchors[idx_c + 1]) / 2.0
                col_bounds.append((left, right))

            grid: list[list[str]] = []
            for r in matched_rows:
                row_vals = [""] * len(col_anchors)
                for c in r["cells"]:
                    # Assign to column whose anchor is closest to cell's x0 (or within bounds)
                    best_col = min(range(len(col_anchors)), key=lambda k: abs(c["x0"] - col_anchors[k]))
                    if row_vals[best_col]:
                        row_vals[best_col] += " " + c["text"]
                    else:
                        row_vals[best_col] = c["text"]
                grid.append([_clean_cell(v) for v in row_vals])

            bbox = [
                round(min(c["x0"] for r in matched_rows for c in r["cells"]), 1),
                round(matched_rows[0]["y0"], 1),
                round(max(c["x1"] for r in matched_rows for c in r["cells"]), 1),
                round(matched_rows[-1]["y1"], 1),
            ]
            tables.append(
                {
                    "table_index": len(tables),
                    "page_number": page_number,
                    "headers": grid[0],
                    "rows": grid[1:],
                    "bbox": bbox,
                    "method": "coordinate_columnar",
                }
            )
            i = j
        else:
            i += 1

    return tables


def extract_tables_from_ocr_lines(ocr_lines: list[Any], page_number: int) -> list[dict]:
    """Group OCR lines into tabular structure when multiple columns repeat across >= 3 consecutive rows."""
    if not ocr_lines:
        return []

    rows: list[list[Any]] = []
    for line in sorted(ocr_lines, key=lambda l: ((l.bbox[1] + l.bbox[3]) / 2.0, l.bbox[0])):
        cy = (line.bbox[1] + line.bbox[3]) / 2.0
        placed = False
        for row in rows:
            ref_cy = (row[0].bbox[1] + row[0].bbox[3]) / 2.0
            ref_h = max(10.0, row[0].bbox[3] - row[0].bbox[1])
            if abs(cy - ref_cy) <= max(12.0, ref_h * 0.65):
                row.append(line)
                placed = True
                break
        if not placed:
            rows.append([line])

    for r in rows:
        r.sort(key=lambda l: l.bbox[0])

    tables: list[dict] = []
    i = 0
    while i < len(rows):
        if len(rows[i]) >= 4:
            header = rows[i]
            col_anchors = [l.bbox[0] for l in header]
            matched = [header]
            j = i + 1
            while j < len(rows) and len(rows[j]) >= 2:
                matched.append(rows[j])
                j += 1
            if len(matched) >= 3:
                grid = []
                for r in matched:
                    vals = [""] * len(col_anchors)
                    for cell in r:
                        best_col = min(range(len(col_anchors)), key=lambda k: abs(cell.bbox[0] - col_anchors[k]))
                        vals[best_col] = (vals[best_col] + " " + cell.text).strip()
                    grid.append(vals)
                tables.append(
                    {
                        "table_index": len(tables),
                        "page_number": page_number,
                        "headers": grid[0],
                        "rows": grid[1:],
                        "bbox": [
                            round(min(l.bbox[0] for r in matched for l in r), 1),
                            round(min(l.bbox[1] for r in matched for l in r), 1),
                            round(max(l.bbox[2] for r in matched for l in r), 1),
                            round(max(l.bbox[3] for r in matched for l in r), 1),
                        ],
                        "method": "ocr_columnar",
                    }
                )
                i = j
                continue
        i += 1
    return tables
