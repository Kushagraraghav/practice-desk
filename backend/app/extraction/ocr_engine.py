from dataclasses import dataclass
import logging
import threading
from typing import Any

from PIL import Image, ImageOps

logger = logging.getLogger(__name__)

_ocr_lock = threading.Lock()
_ocr_engine: Any = None


@dataclass
class OcrLine:
    text: str
    confidence: float
    bbox: list[float]  # [x0, y0, x1, y1]


@dataclass
class OcrPageResult:
    text: str
    lines: list[OcrLine]
    mean_confidence: float
    applied_rotation: int
    low_confidence_regions: list[dict]
    width: int
    height: int


def get_ocr_engine():
    """Lazy-load RapidOCR only when OCR is genuinely required."""
    global _ocr_engine
    if _ocr_engine is None:
        with _ocr_lock:
            if _ocr_engine is None:
                logger.info("Lazy-loading RapidOCR engine")
                from rapidocr_onnxruntime import RapidOCR

                _ocr_engine = RapidOCR(
                    intra_op_num_threads=1,
                    inter_op_num_threads=1,
                    cls_batch_num=1,
                    rec_batch_num=1,
                )
    return _ocr_engine


def _run_raw_ocr(img: Image.Image) -> tuple[list[OcrLine], float]:
    import numpy as np

    engine = get_ocr_engine()
    arr = np.array(img)
    try:
        with _ocr_lock:
            result, _ = engine(arr)
    finally:
        del arr

    if not result:
        return [], 0.0

    lines: list[OcrLine] = []
    for item in result:
        pts, text, conf = item[0], str(item[1]).strip(), float(item[2])
        if not text:
            continue
        xs = [float(p[0]) for p in pts]
        ys = [float(p[1]) for p in pts]
        bbox = [round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1)]
        lines.append(OcrLine(text=text, confidence=round(conf, 4), bbox=bbox))

    if not lines:
        return [], 0.0

    # Sort into reading order: cluster rows by vertical overlap / 14px band, then left-to-right
    lines.sort(key=lambda l: (round(((l.bbox[1] + l.bbox[3]) / 2.0) / 14.0), l.bbox[0]))
    mean_conf = sum(l.confidence for l in lines) / len(lines)
    return lines, round(mean_conf, 4)


def _orientation_score(lines: list[OcrLine]) -> float:
    if not lines:
        return 0.0
    score = 0.0
    for l in lines:
        w = max(1.0, l.bbox[2] - l.bbox[0])
        h = max(1.0, l.bbox[3] - l.bbox[1])
        # Penalize sideways vertical text boxes
        horiz_bonus = 1.2 if w >= h else 0.4
        alnum_len = sum(1 for c in l.text if c.isalnum())
        score += alnum_len * l.confidence * horiz_bonus
    return score


def _group_lines_to_text(lines: list[OcrLine]) -> str:
    if not lines:
        return ""
    rows: list[list[OcrLine]] = []
    for line in lines:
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

    text_lines: list[str] = []
    for row in rows:
        row.sort(key=lambda l: l.bbox[0])
        text_lines.append("  ".join(l.text for l in row))
    return "\n".join(text_lines)


def _downscale_for_probe(img: Image.Image, max_dim: int = 800) -> Image.Image:
    w, h = img.size
    if max(w, h) <= max_dim:
        return img
    scale = max_dim / float(max(w, h))
    return img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.BILINEAR)


def ocr_pil_image(pil_image: Image.Image, try_rotations: bool = True) -> OcrPageResult:
    img = ImageOps.exif_transpose(pil_image).convert("RGB")
    best_angle = 0
    probe_img: Image.Image | None = None
    best_img: Image.Image | None = None
    try:
        # Check if image needs orientation probing (landscape scan or low initial score)
        probe_img = _downscale_for_probe(img, max_dim=850)
        probe_lines, probe_conf = _run_raw_ocr(probe_img)
        probe_score = _orientation_score(probe_lines)

        needs_rotation_check = try_rotations and (
            img.width > img.height * 1.1
            or len(probe_lines) < 12
            or probe_conf < 0.78
            or any((l.bbox[3] - l.bbox[1]) > (l.bbox[2] - l.bbox[0]) * 1.5 for l in probe_lines[:10])
        )

        if needs_rotation_check:
            best_probe_score = probe_score
            for angle in (90, 270, 180):
                rotated_probe = probe_img.rotate(-angle, expand=True)
                try:
                    cand_lines, cand_conf = _run_raw_ocr(rotated_probe)
                finally:
                    rotated_probe.close()
                cand_score = _orientation_score(cand_lines)
                if cand_score > best_probe_score * 1.12:
                    best_angle = angle
                    best_probe_score = cand_score
                    if cand_conf >= 0.80 and len(cand_lines) >= 12:
                        break

        best_img = img if best_angle == 0 else img.rotate(-best_angle, expand=True)
        # Run full-resolution OCR once on the winning orientation (reuse probe if already <= 850px and angle=0)
        if best_angle == 0 and max(img.size) <= 850:
            best_lines, best_conf = probe_lines, probe_conf
        else:
            best_lines, best_conf = _run_raw_ocr(best_img)

        low_regions = [
            {"text": l.text, "confidence": l.confidence, "bbox": l.bbox}
            for l in best_lines
            if l.confidence < 0.68
        ]

        return OcrPageResult(
            text=_group_lines_to_text(best_lines),
            lines=best_lines,
            mean_confidence=best_conf,
            applied_rotation=best_angle,
            low_confidence_regions=low_regions,
            width=best_img.width,
            height=best_img.height,
        )
    finally:
        if best_img is not None and best_img is not img:
            best_img.close()
        if probe_img is not None and probe_img is not img:
            probe_img.close()
        img.close()
