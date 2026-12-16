import { useEffect, useState } from "react";
import { X, FileText, ExternalLink } from "lucide-react";
import { apiFetch, fetchAuthorizedBlobUrl } from "../api/client";
import type { EvidenceItem } from "../types";

interface EvidenceModalProps {
  firmId: string;
  clientId: string;
  evidence: EvidenceItem | null;
  onClose: () => void;
}

interface CitationDetailResponse {
  citation_id: string;
  document_id: string;
  document_name: string;
  page: number;
  section: string | null;
  passage: string;
  anchor: string;
  page_image_path: string;
  download_path: string;
}

export function EvidenceModal({ firmId, clientId, evidence, onClose }: EvidenceModalProps) {
  const [imgUrl, setImgUrl] = useState<string | null>(null);
  const [detail, setDetail] = useState<CitationDetailResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!evidence) return;
    let revoked = false;
    let createdUrl: string | null = null;

    async function load() {
      if (!evidence) return;
      setLoading(true);
      setError(null);
      setImgUrl(null);
      try {
        let imagePath = `/api/firms/${firmId}/clients/${clientId}/documents/${evidence.document_id}/pages/${evidence.page}/image`;
        if (evidence.citation_id) {
          const cit = await apiFetch<CitationDetailResponse>(
            `/api/firms/${firmId}/clients/${clientId}/citations/${evidence.citation_id}`
          );
          if (!revoked) {
            setDetail(cit);
          }
          imagePath = cit.page_image_path;
        }
        const blobUrl = await fetchAuthorizedBlobUrl(imagePath);
        if (revoked) {
          URL.revokeObjectURL(blobUrl);
        } else {
          createdUrl = blobUrl;
          setImgUrl(blobUrl);
        }
      } catch (err) {
        if (!revoked) {
          setError(err instanceof Error ? err.message : "Failed to load evidence");
        }
      } finally {
        if (!revoked) setLoading(false);
      }
    }

    load();
    return () => {
      revoked = true;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [firmId, clientId, evidence]);

  if (!evidence) return null;

  async function handleDownloadOriginal() {
    if (!evidence) return;
    try {
      const path =
        detail?.download_path ||
        `/api/firms/${firmId}/clients/${clientId}/documents/${evidence.document_id}/download`;
      const url = await fetchAuthorizedBlobUrl(path);
      const a = document.createElement("a");
      a.href = url;
      a.download = evidence.document_name;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 3000);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Download failed");
    }
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card evidence-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div className="row-gap">
            <FileText size={18} />
            <strong>
              {evidence.document_name} — Page {evidence.page}
            </strong>
            {evidence.section && <span className="pill">{evidence.section}</span>}
          </div>
          <div className="row-gap">
            <button type="button" className="btn-secondary small" onClick={handleDownloadOriginal}>
              <ExternalLink size={14} /> Open Original
            </button>
            <button type="button" className="btn-icon" onClick={onClose} aria-label="Close">
              <X size={18} />
            </button>
          </div>
        </div>

        <div className="evidence-split">
          <div className="evidence-passage">
            <h4>Cited Passage</h4>
            <p className="anchor-text">Anchor: {evidence.anchor}</p>
            <pre className="passage-box">{detail?.passage || evidence.passage}</pre>
          </div>

          <div className="evidence-preview">
            <h4>Authorized Page Render (Page {evidence.page})</h4>
            {loading && <div className="muted">Loading page image...</div>}
            {error && <div className="alert error">{error}</div>}
            {imgUrl && <img src={imgUrl} alt={`Page ${evidence.page}`} className="page-render-img" />}
          </div>
        </div>
      </div>
    </div>
  );
}
