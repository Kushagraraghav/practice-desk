import { ChangeEvent, useState } from "react";
import { Upload, RefreshCw, Trash2, FileSearch, AlertTriangle, Search, FileText, X } from "lucide-react";
import { apiFetch } from "../api/client";
import type { DocumentItem, FirmRole } from "../types";
import { PageHeader, StatusBadge, EmptyState } from "./ui";

interface DocumentsPanelProps {
  firmId: string;
  clientId: string;
  role: FirmRole;
  documents: DocumentItem[];
  onRefresh: () => Promise<void>;
  onInspect: (docId: string) => void;
}

export function DocumentsPanel({ firmId, clientId, role, documents, onRefresh, onInspect }: DocumentsPanelProps) {
  const [uploading, setUploading] = useState(false);
  const [uploadSummary, setUploadSummary] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>("ALL");
  const [search, setSearch] = useState("");
  const [dragging, setDragging] = useState(false);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);

  async function handleFileChange(e: ChangeEvent<HTMLInputElement>) {
    const files = e.target.files;
    if (!files || files.length === 0) return;
    setSelectedFiles(Array.from(files));
  }

  async function submitSelectedFiles() {
    if (selectedFiles.length === 0) return;
    setError(null);
    setUploadSummary(null);
    setUploading(true);
    try {
      const form = new FormData();
      for (const f of selectedFiles) {
        form.append("files", f);
      }
      const res = await apiFetch<{
        items: Array<{ original_filename: string; deduplicated: boolean; status: string }>;
        errors: Array<{ filename: string; detail: string }>;
      }>(`/api/firms/${firmId}/clients/${clientId}/documents/upload`, {
        method: "POST",
        body: form,
      });
      const dedupCount = res.items.filter((i) => i.deduplicated).length;
      const queuedCount = res.items.length - dedupCount;
      const errText = res.errors.length ? ` | ${res.errors.length} rejected (${res.errors.map((x) => `${x.filename}: ${x.detail}`).join("; ")})` : "";
      setUploadSummary(`Queued ${queuedCount} file(s), deduplicated ${dedupCount} existing file(s).${errText}`);
      setSelectedFiles([]);
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  }

  async function handleRetry(docId: string) {
    setError(null);
    try {
      await apiFetch(`/api/firms/${firmId}/clients/${clientId}/documents/${docId}/retry`, { method: "POST" });
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Retry failed");
    }
  }

  async function handleDelete(docId: string) {
    setError(null);
    try {
      await apiFetch(`/api/firms/${firmId}/clients/${clientId}/documents/${docId}`, { method: "DELETE" });
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delete failed");
    }
  }

  const filtered = documents
    .filter((d) => statusFilter === "ALL" || d.status === statusFilter)
    .filter((d) => d.original_filename.toLowerCase().includes(search.toLowerCase()));
  const canManage = role !== "CLIENT_USER";

  const counts = {
    total: documents.length,
    ready: documents.filter((d) => d.status === "READY").length,
    active: documents.filter((d) => d.status === "QUEUED" || d.status === "PROCESSING").length,
    failed: documents.filter((d) => d.status === "FAILED").length,
  };

  return (
    <div className="panel-stack">
      <PageHeader
        title="Documents"
        subtitle="Upload, process and review client evidence."
        actions={
          <button type="button" className="btn-secondary" onClick={onRefresh}>
            <RefreshCw size={14} /> Refresh
          </button>
        }
      />
      <div className="kpi-grid">
        <div className="kpi-card">
          <span className="kpi-label">Workspace Documents</span>
          <strong>{counts.total} / 50</strong>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Searchable (READY)</span>
          <strong className="text-green">{counts.ready}</strong>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Queued / Processing</span>
          <strong className="text-amber">{counts.active}</strong>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Failed</span>
          <strong className="text-red">{counts.failed}</strong>
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <div>
            <h3>Upload client documents</h3>
            <p className="muted">PDF, PNG or JPEG · batch upload · SHA-256 workspace deduplication</p>
          </div>
        </div>
        <label
          className={`upload-dropzone ${dragging ? "dragging" : ""}`}
          onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            setSelectedFiles(Array.from(e.dataTransfer.files));
          }}
        >
          <div className="upload-dropzone-icon"><Upload size={18} /></div>
          <strong>Drop accounting documents here</strong>
          <p className="muted">PDF, PNG or JPEG · browse to add files</p>
          <input type="file" multiple accept=".pdf,.png,.jpg,.jpeg" onChange={handleFileChange} disabled={uploading} hidden />
        </label>
        {selectedFiles.length > 0 && (
          <div className="selected-files">
            {selectedFiles.map((file) => (
              <div className="selected-file" key={`${file.name}-${file.size}`}>
                <div className="selected-file-main">
                  <FileText size={16} />
                  <div><strong>{file.name}</strong><small>{(file.size / 1024).toFixed(1)} KB · {file.type || "Document"}</small></div>
                </div>
                <button type="button" className="btn-icon" aria-label={`Remove ${file.name}`} onClick={() => setSelectedFiles((files) => files.filter((f) => f !== file))}>
                  <X size={15} />
                </button>
              </div>
            ))}
            <button type="button" className="btn-primary" onClick={submitSelectedFiles} disabled={uploading}>
              <Upload size={14} /> {uploading ? "Submitting..." : `Upload ${selectedFiles.length} file${selectedFiles.length === 1 ? "" : "s"}`}
            </button>
          </div>
        )}
        {uploadSummary && <div className="alert info">{uploadSummary}</div>}
        {error && <div className="alert error">{error}</div>}
      </div>

      <div className="card">
        <div className="card-header">
          <h3>Document &amp; Job Queue</h3>
          <div className="toolbar-filters">
            <div className="toolbar-search" style={{ width: 220 }}>
              <Search size={14} />
              <input aria-label="Search documents" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search documents..." />
            </div>
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
              <option value="ALL">All Statuses</option>
              <option value="READY">READY</option>
              <option value="PROCESSING">PROCESSING</option>
              <option value="QUEUED">QUEUED</option>
              <option value="FAILED">FAILED</option>
            </select>
            <button type="button" className="btn-secondary small" onClick={onRefresh}>
              <RefreshCw size={14} /> Refresh
            </button>
          </div>
        </div>

        {filtered.length === 0 ? (
          <EmptyState
            title="No documents found"
            description="Upload accounting documents or adjust the current filters."
            icon={<FileText size={24} />}
          />
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Document</th>
                  <th>Status / Stage</th>
                  <th>Pages</th>
                  <th>Size</th>
                  <th>SHA-256</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((doc) => {
                  const job = doc.latest_job;
                  return (
                    <tr key={doc.id}>
                      <td>
                        <div className="doc-name">{doc.original_filename}</div>
                        {job?.error_message && (
                          <div className="error-note">
                            <AlertTriangle size={12} /> {job.failure_stage ? `${job.failure_stage} FAILED: ` : ""}
                            {job.error_message}
                          </div>
                        )}
                      </td>
                      <td>
                        <StatusBadge status={doc.status} />
                        {job && doc.status === "PROCESSING" && <span className="stage-tag">{job.current_stage}</span>}
                        {job && doc.status === "FAILED" && job.failure_stage && (
                          <span className="stage-tag failed">{job.failure_stage} Failed</span>
                        )}
                        {job?.ocr_used && <span className="stage-tag">OCR</span>}
                      </td>
                      <td>{doc.page_count ?? "—"}</td>
                      <td>{(doc.size_bytes / 1024).toFixed(1)} KB</td>
                      <td>
                        <code className="hash-code">{doc.sha256.slice(0, 12)}…</code>
                      </td>
                      <td>
                        <div className="row-gap">
                          <button
                            type="button"
                            className="btn-secondary small"
                            onClick={() => onInspect(doc.id)}
                            disabled={doc.status !== "READY"}
                          >
                            <FileSearch size={14} /> Inspect
                          </button>
                          {canManage && doc.status === "FAILED" && (
                            <button type="button" className="btn-secondary small" onClick={() => handleRetry(doc.id)}>
                              <RefreshCw size={14} /> Retry
                            </button>
                          )}
                          {canManage && (
                            <button type="button" className="btn-danger small" onClick={() => handleDelete(doc.id)}>
                              <Trash2 size={14} />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
