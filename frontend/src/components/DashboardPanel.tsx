import { Building2, FileCheck2, FileClock, FileWarning, Upload } from "lucide-react";
import type { ClientWorkspace, DocumentItem, FirmRole } from "../types";
import { PageHeader, StatusBadge } from "./ui";

interface DashboardPanelProps {
  firmName: string;
  firmRole: FirmRole;
  clientName: string;
  documents: DocumentItem[];
  clients: ClientWorkspace[];
  onOpenClient: (clientId: string) => void;
  onUpload: () => void;
  onChat: () => void;
}

export function DashboardPanel({
  firmName,
  firmRole,
  clientName,
  documents,
  clients,
  onOpenClient,
  onUpload,
  onChat,
}: DashboardPanelProps) {
  const ready = documents.filter((d) => d.status === "READY").length;
  const processing = documents.filter((d) => d.status === "QUEUED" || d.status === "PROCESSING").length;
  const failed = documents.filter((d) => d.status === "FAILED").length;

  return (
    <div className="panel-stack">
      <PageHeader
        title={clientName}
        subtitle={`Document intelligence workspace · ${firmName} · ${firmRole}`}
        actions={
          <>
            <button type="button" className="btn-secondary" onClick={onChat}>Ask Practice Desk</button>
            <button type="button" className="btn-primary" onClick={onUpload}>
              <Upload size={15} /> Upload Documents
            </button>
          </>
        }
      />

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-card-copy"><span className="kpi-label">Documents</span><strong>{documents.length}</strong></div>
          <div className="kpi-icon primary"><Building2 size={16} /></div>
        </div>
        <div className="kpi-card">
          <div className="kpi-card-copy"><span className="kpi-label">Ready</span><strong className="text-green">{ready}</strong></div>
          <div className="kpi-icon success"><FileCheck2 size={16} /></div>
        </div>
        <div className="kpi-card">
          <div className="kpi-card-copy"><span className="kpi-label">Processing</span><strong className="text-amber">{processing}</strong></div>
          <div className="kpi-icon warning"><FileClock size={16} /></div>
        </div>
        <div className="kpi-card">
          <div className="kpi-card-copy"><span className="kpi-label">Failed</span><strong className="text-red">{failed}</strong></div>
          <div className="kpi-icon danger"><FileWarning size={16} /></div>
        </div>
      </div>

      <div className="dashboard-grid">
        <div className="card">
          <div className="card-header">
            <h3>Client Workspaces</h3>
          </div>
          {clients.length === 0 ? (
            <p className="muted">No client workspaces are assigned to this account.</p>
          ) : (
            <div className="workspace-card-grid">
              {clients.map((client) => (
                <button
                  type="button"
                  className="workspace-card"
                  key={client.id}
                  onClick={() => onOpenClient(client.id)}
                >
                  <span className="workspace-icon"><Building2 size={18} /></span>
                  <span>
                    <strong>{client.name}</strong>
                    <small>{client.code || "Client workspace"} · Search index v{client.index_version}</small>
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-header">
            <h3>Recent Documents</h3>
          </div>
          {documents.length === 0 ? (
            <div className="empty-state">
              <FileCheck2 size={24} />
              <strong>No documents yet</strong>
              <p className="muted">Upload invoices, registrations, notices, or agreements to begin.</p>
            </div>
          ) : (
            <div className="recent-list">
              {documents.slice(0, 6).map((doc) => (
                <div className="recent-row" key={doc.id}>
                  <span>
                    <strong>{doc.original_filename}</strong>
                    <small>{doc.page_count ? `${doc.page_count} pages` : "Page count pending"}</small>
                  </span>
                  <StatusBadge status={doc.status} />
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
