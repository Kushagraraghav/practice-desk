import { useEffect, useState } from "react";
import { Download, AlertTriangle, Eye } from "lucide-react";
import { apiFetch, fetchAuthorizedBlobUrl } from "../api/client";
import type { DocumentItem, EvidenceItem, ExtractionDetail } from "../types";
import { HumanWarning, LoadingSkeleton, PageHeader, StatusBadge } from "./ui";

interface InspectorPanelProps {
  firmId: string;
  clientId: string;
  documents: DocumentItem[];
  selectedDocId: string | null;
  onSelectDoc: (docId: string) => void;
  onOpenEvidence: (ev: EvidenceItem) => void;
}

export function InspectorPanel({
  firmId,
  clientId,
  documents,
  selectedDocId,
  onSelectDoc,
  onOpenEvidence,
}: InspectorPanelProps) {
  const [detail, setDetail] = useState<ExtractionDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [subTab, setSubTab] = useState<"invoices" | "tables" | "pages" | "warnings">("invoices");
  const [pageNumber, setPageNumber] = useState(1);
  const [pageUrl, setPageUrl] = useState<string | null>(null);

  const readyDocs = documents.filter((d) => d.status === "READY");
  const activeId = selectedDocId && readyDocs.some((d) => d.id === selectedDocId) ? selectedDocId : readyDocs[0]?.id || null;

  useEffect(() => {
    if (!activeId) {
      setDetail(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    apiFetch<ExtractionDetail>(`/api/firms/${firmId}/clients/${clientId}/documents/${activeId}/extraction`)
      .then((d) => {
        if (!cancelled) setDetail(d);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to load extraction");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [firmId, clientId, activeId]);

  useEffect(() => {
    if (!activeId || !detail) {
      setPageUrl(null);
      return;
    }
    let cancelled = false;
    let createdUrl: string | null = null;
    fetchAuthorizedBlobUrl(
      `/api/firms/${firmId}/clients/${clientId}/documents/${activeId}/pages/${pageNumber}/image`
    )
      .then((url) => {
        if (cancelled) {
          URL.revokeObjectURL(url);
          return;
        }
        createdUrl = url;
        setPageUrl(url);
      })
      .catch(() => {
        if (!cancelled) setPageUrl(null);
      });
    return () => {
      cancelled = true;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [firmId, clientId, activeId, pageNumber, detail]);

  async function handleExportJson() {
    if (!activeId || !detail) return;
    const url = await fetchAuthorizedBlobUrl(
      `/api/firms/${firmId}/clients/${clientId}/documents/${activeId}/extraction?download=true`
    );
    const a = document.createElement("a");
    a.href = url;
    a.download = `${detail.document.original_filename}.extraction.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 3000);
  }

  return (
    <div className="panel-stack">
      <PageHeader
        title="Extraction"
        subtitle="Review the source and extracted evidence side by side."
      />
      <div className="card">
        <div className="card-header">
          <div className="row-gap">
            <label className="inline-label">
              Document:
              <select value={activeId || ""} onChange={(e) => onSelectDoc(e.target.value)} disabled={readyDocs.length === 0}>
                {readyDocs.length === 0 && <option value="">No READY documents</option>}
                {readyDocs.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.original_filename} ({d.page_count ?? 0}p)
                  </option>
                ))}
              </select>
            </label>
            {detail?.extraction.document_type && <span className="pill">{detail.extraction.document_type}</span>}
          </div>
          {activeId && (
            <button type="button" className="btn-secondary small" onClick={handleExportJson}>
              <Download size={14} /> Export JSON
            </button>
          )}
        </div>

        {loading && <LoadingSkeleton rows={3} />}
        {error && <div className="alert error">{error}</div>}

        {detail && !loading && (
          <div className="inspector-layout">
            <aside className="document-viewer">
              <div className="document-viewer-header">
                <strong style={{ fontSize: 12, maxWidth: 280, overflow:"hidden", textOverflow:"ellipsis", whiteSpace:"nowrap" }}>
                  {detail.document.original_filename}
                </strong>
                <StatusBadge status="READY" />
              </div>
              <div className="document-viewer-stage">
                {pageUrl ? (
                  <img src={pageUrl} alt={`${detail.document.original_filename}, page ${pageNumber}`} className="document-viewer-img" />
                ) : (
                  <p className="muted">Loading authorized page preview...</p>
                )}
              </div>
              <div className="page-controls">
                <button type="button" className="btn-secondary small" disabled={pageNumber <= 1} onClick={() => setPageNumber((p) => p - 1)}>Previous</button>
                <span>Page {pageNumber} of {detail.document.page_count || detail.pages.length}</span>
                <button type="button" className="btn-secondary small" disabled={pageNumber >= (detail.document.page_count || detail.pages.length)} onClick={() => setPageNumber((p) => p + 1)}>Next</button>
              </div>
            </aside>
            <section className="inspector-data">
            <div className="inspector-summary">
              <StatusBadge status="READY" />
              <span className="summary-item">{detail.document.page_count || detail.pages.length} pages</span>
              <span className="summary-item">{detail.pages.filter((p) => p.extraction_method === "ocr").length} OCR pages</span>
              <span className="summary-item">{detail.invoices.reduce((n, inv) => n + inv.line_items.length, 0)} line items</span>
              <span className="summary-item">{detail.warnings.length} warnings</span>
            </div>
            <div className="tab-row">
              <button
                type="button"
                className={subTab === "invoices" ? "tab-btn active" : "tab-btn"}
                onClick={() => setSubTab("invoices")}
              >
                Overview
              </button>
              <button
                type="button"
                className={subTab === "tables" ? "tab-btn active" : "tab-btn"}
                onClick={() => setSubTab("tables")}
              >
                Line Items
              </button>
              <button
                type="button"
                className={subTab === "pages" ? "tab-btn active" : "tab-btn"}
                onClick={() => setSubTab("pages")}
              >
                Transcription
              </button>
              <button
                type="button"
                className={subTab === "warnings" ? "tab-btn active" : "tab-btn"}
                onClick={() => setSubTab("warnings")}
              >
                Warnings
              </button>
            </div>

            {subTab === "invoices" && (
              <div className="panel-stack">
                {detail.invoices.length === 0 ? (
                  <p className="muted">No structured invoice records detected on this document.</p>
                ) : (
                  detail.invoices.map((inv) => (
                    <div key={inv.id} className="subcard">
                      {inv.has_mismatch && (
                        <div className="reconciliation">
                          <div className="reconciliation-row"><span className="meta-label">Calculated line total</span><strong>{inv.calculated_row_total ?? "null"}</strong></div>
                          <div className="reconciliation-row"><span className="meta-label">Printed amount due</span><strong>{inv.displayed_total ?? "null"}</strong></div>
                          <div className="reconciliation-row"><span className="meta-label">Difference</span><strong>{inv.calculated_row_total && inv.displayed_total ? (Number(inv.displayed_total) - Number(inv.calculated_row_total)).toFixed(2) : "null"}</strong></div>
                          <div className="reconciliation-alert"><AlertTriangle size={14} /> The printed total differs from the extracted calculation. Neither value has been changed.</div>
                        </div>
                      )}
                      <div className="meta-grid">
                        <div>
                          <span className="meta-label">Supplier / Vendor</span>
                          <strong>{inv.supplier_name || "null"}</strong>
                        </div>
                        <div>
                          <span className="meta-label">Supplier GSTIN</span>
                          <strong>{inv.vendor_gstin || "null"}</strong>
                        </div>
                        <div>
                          <span className="meta-label">Manufacturer</span>
                          <strong>{inv.manufacturer_name || "null"}</strong>
                        </div>
                        <div>
                          <span className="meta-label">Manufacturer GSTIN</span>
                          <strong>{inv.manufacturer_gstin || "null"}</strong>
                        </div>
                        <div>
                          <span className="meta-label">Bill To</span>
                          <strong>{inv.bill_to_name || "null"}</strong>
                        </div>
                        <div>
                          <span className="meta-label">Invoice # / Date</span>
                          <strong>
                            {inv.invoice_number || "null"} · {inv.invoice_date || "null"}
                          </strong>
                        </div>
                        <div>
                          <span className="meta-label">Displayed Total ({inv.currency || "—"})</span>
                          <strong>{inv.displayed_total ?? "null"}</strong>
                        </div>
                        <div>
                          <span className="meta-label">Calculated Row Total</span>
                          <strong>{inv.calculated_row_total ?? "null"}</strong>
                        </div>
                      </div>

                      <h4>Line Items ({inv.line_items.length})</h4>
                      <div className="table-wrap">
                        <table className="data-table">
                          <thead>
                            <tr>
                              <th>#</th>
                              <th>Description</th>
                              <th>Qty</th>
                              <th>Unit Price</th>
                              <th>Tax</th>
                              <th>Amount</th>
                              <th>Page</th>
                            </tr>
                          </thead>
                          <tbody>
                            {inv.line_items.map((li) => (
                              <tr key={li.id}>
                                <td>{li.line_index + 1}</td>
                                <td>{li.description ?? <span className="null-val">null</span>}</td>
                                <td>{li.quantity ?? <span className="null-val">null</span>}</td>
                                <td>{li.unit_price ?? <span className="null-val">null</span>}</td>
                                <td>{li.tax_amount ?? <span className="null-val">null</span>}</td>
                                <td>{li.amount ?? <span className="null-val">null</span>}</td>
                                <td>p.{li.page_number}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  ))
                )}
              </div>
            )}

            {subTab === "tables" && (
              <div className="panel-stack">
                {detail.extraction.tables.length === 0 ? (
                  <p className="muted">No structured tables detected.</p>
                ) : (
                  detail.extraction.tables.map((t, idx) => (
                    <div key={idx} className="subcard">
                      <div className="card-header">
                        <strong>
                          Page {t.page_number} — Table {t.table_index + 1} ({t.rows.length} rows)
                        </strong>
                        <span className="pill">{t.method || "table"}</span>
                      </div>
                      <div className="table-wrap">
                        <table className="data-table">
                          <thead>
                            <tr>
                              {t.headers.map((h, hi) => (
                                <th key={hi}>{h}</th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {t.rows.slice(0, 60).map((row, ri) => (
                              <tr key={ri}>
                                {row.map((cell, ci) => (
                                  <td key={ci}>{cell || <span className="null-val">—</span>}</td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      {t.rows.length > 60 && (
                        <p className="muted">Showing first 60 of {t.rows.length} rows. Use Export JSON for full table.</p>
                      )}
                    </div>
                  ))
                )}
              </div>
            )}

            {subTab === "pages" && (
              <div className="panel-stack">
                {detail.pages.map((p) => (
                  <div key={p.page_number} className="subcard">
                    <div className="card-header">
                      <div className="row-gap">
                        <strong>Page {p.page_number}</strong>
                        <span className="pill">{p.extraction_method}</span>
                        <span className="pill">
                          conf: {p.confidence !== null ? `${Math.round(p.confidence * 100)}%` : "n/a"}
                        </span>
                        {p.applied_rotation !== 0 && <span className="pill">rotated {p.applied_rotation}°</span>}
                        {p.needs_review && <span className="status-pill status-failed">needs_review</span>}
                      </div>
                      <button
                        type="button"
                        className="btn-secondary small"
                        onClick={() =>
                          onOpenEvidence({
                            citation_id: null,
                            document_id: detail.document.id,
                            document_name: detail.document.original_filename,
                            page: p.page_number,
                            section: `Page ${p.page_number}`,
                            passage: p.text_content,
                            anchor: `doc:${detail.document.id}:p${p.page_number}`,
                            bbox: null,
                          })
                        }
                      >
                        <Eye size={14} /> View Page Image
                      </button>
                    </div>
                    <pre className="transcription-box">{p.text_content || "(no readable text extracted)"}</pre>
                  </div>
                ))}
              </div>
            )}

            {subTab === "warnings" && (
              <div className="panel-stack">
                {detail.warnings.length === 0 ? (
                  <p className="muted">No extraction warnings or review flags.</p>
                ) : (
                  detail.warnings.map((w) => (
                    <HumanWarning
                      key={w.id}
                      title={w.warning_type === "ocr_handwriting" ? "Handwriting needs review" : w.status === "needs_review" ? "Needs review" : "Extraction warning"}
                      detail={w.reason}
                      page={w.page}
                    />
                  ))
                )}
              </div>
            )}
            </section>
          </div>
        )}
      </div>
    </div>
  );
}
