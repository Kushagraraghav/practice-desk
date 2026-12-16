import hashlib
from pathlib import Path
import re
import uuid

from fastapi import HTTPException, status

from app.config import get_settings

ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}
ALLOWED_MIMES = {
    ".pdf": {"application/pdf", "application/x-pdf", "application/octet-stream"},
    ".png": {"image/png", "application/octet-stream"},
    ".jpg": {"image/jpeg", "image/jpg", "application/octet-stream"},
    ".jpeg": {"image/jpeg", "image/jpg", "application/octet-stream"},
}


class CorruptDocumentError(Exception):
    """Raised when an input file cannot be parsed or is structurally damaged."""


def sanitize_filename(raw_filename: str | None) -> str:
    name = Path(raw_filename or "document").name
    # Strip control characters and dangerous characters while keeping readable filename
    cleaned = re.sub(r"[\x00-\x1f<>:\"/\\|?*]+", "_", name).strip()
    return cleaned[:240] or "document"


def validate_upload_bytes(filename: str, content_type: str | None, data: bytes) -> tuple[str, str, str]:
    """Validate extension, MIME type, size, and magic header. Returns (safe_name, ext, canonical_mime)."""
    settings = get_settings()
    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()

    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file extension '{ext or 'none'}'. Allowed: PDF, PNG, JPEG.",
        )

    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")

    if len(data) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds maximum allowed size of {settings.MAX_UPLOAD_MB} MB.",
        )

    mime = (content_type or "application/octet-stream").split(";")[0].strip().lower()
    if mime and mime not in ALLOWED_MIMES[ext]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"MIME type '{mime}' does not match extension '{ext}'.",
        )

    # Magic bytes check
    if ext == ".pdf":
        if not data[:1024].lstrip().startswith(b"%PDF-"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File does not have a valid PDF header (%PDF-).",
            )
        canonical_mime = "application/pdf"
    elif ext == ".png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File does not have a valid PNG signature.",
            )
        canonical_mime = "image/png"
    else:
        if not data.startswith(b"\xff\xd8\xff"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File does not have a valid JPEG signature.",
            )
        canonical_mime = "image/jpeg"

    return safe_name, ext, canonical_mime


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_storage_key(firm_id: str, client_workspace_id: str, ext: str) -> str:
    return f"{firm_id}/{client_workspace_id}/{uuid.uuid4()}{ext}"


def resolve_storage_path(storage_key: str) -> Path:
    root = Path(get_settings().STORAGE_ROOT).resolve()
    target = (root / storage_key).resolve()
    if not str(target).startswith(str(root)):
        raise ValueError("Invalid storage path traversal attempt")
    return target


def write_storage_bytes(storage_key: str, data: bytes) -> Path:
    path = resolve_storage_path(storage_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def delete_storage_file(storage_key: str) -> None:
    try:
        path = resolve_storage_path(storage_key)
        if path.exists():
            path.unlink()
    except Exception:
        pass
