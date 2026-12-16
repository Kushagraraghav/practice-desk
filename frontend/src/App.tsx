import { useCallback, useEffect, useState } from "react";
import {
  FileText,
  FileSearch,
  MessageSquare,
  Settings,
  Building2,
  LayoutDashboard,
  CircleHelp,
  LoaderCircle,
  ShieldX,
} from "lucide-react";
import { apiFetch, getStoredToken, setStoredToken } from "./api/client";
import { AuthPage } from "./components/AuthPage";
import { ChatPanel } from "./components/ChatPanel";
import { DocumentsPanel } from "./components/DocumentsPanel";
import { EvidenceModal } from "./components/EvidenceModal";
import { InspectorPanel } from "./components/InspectorPanel";
import { PracticeAdmin } from "./components/PracticeAdmin";
import { DashboardPanel } from "./components/DashboardPanel";
import type { ClientWorkspace, DocumentItem, EvidenceItem, Firm, User } from "./types";

type NavTab = "overview" | "documents" | "inspector" | "chat" | "admin";

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [firms, setFirms] = useState<Firm[]>([]);
  const [activeFirmId, setActiveFirmId] = useState<string | null>(null);
  const [clients, setClients] = useState<ClientWorkspace[]>([]);
  const [activeClientId, setActiveClientId] = useState<string | null>(null);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [activeTab, setActiveTab] = useState<NavTab>("overview");
  const [inspectedDocId, setInspectedDocId] = useState<string | null>(null);
  const [modalEvidence, setModalEvidence] = useState<EvidenceItem | null>(null);
  const [booting, setBooting] = useState(true);

  const activeFirm = firms.find((f) => f.id === activeFirmId) || null;
  const activeClient = clients.find((c) => c.id === activeClientId) || null;

  const loadFirmsAndProfile = useCallback(async () => {
    const me = await apiFetch<{ user: User; firms: Firm[] }>("/api/auth/me");
    setUser(me.user);
    setFirms(me.firms);
    setActiveFirmId((prev) => (prev && me.firms.some((f) => f.id === prev) ? prev : me.firms[0]?.id || null));
  }, []);

  useEffect(() => {
    if (!getStoredToken()) {
      setBooting(false);
      return;
    }
    loadFirmsAndProfile()
      .catch(() => {
        setStoredToken(null);
      })
      .finally(() => setBooting(false));
  }, [loadFirmsAndProfile]);

  const loadClients = useCallback(async () => {
    if (!activeFirmId) {
      setClients([]);
      setActiveClientId(null);
      return;
    }
    const list = await apiFetch<ClientWorkspace[]>(`/api/firms/${activeFirmId}/clients`);
    setClients(list);
    setActiveClientId((prev) => (prev && list.some((c) => c.id === prev) ? prev : list[0]?.id || null));
  }, [activeFirmId]);

  useEffect(() => {
    setDocuments([]);
    setInspectedDocId(null);
    setModalEvidence(null);
    loadClients().catch(() => setClients([]));
  }, [loadClients]);

  const loadDocuments = useCallback(async () => {
    if (!activeFirmId || !activeClientId) {
      setDocuments([]);
      return;
    }
    const list = await apiFetch<DocumentItem[]>(`/api/firms/${activeFirmId}/clients/${activeClientId}/documents`);
    setDocuments(list);
  }, [activeFirmId, activeClientId]);

  useEffect(() => {
    // Switching client clears inspector & modal evidence immediately
    setInspectedDocId(null);
    setModalEvidence(null);
    loadDocuments().catch(() => setDocuments([]));
  }, [loadDocuments]);

  // Poll automatically while any document is QUEUED or PROCESSING
  useEffect(() => {
    const hasActive = documents.some((d) => d.status === "QUEUED" || d.status === "PROCESSING");
    if (!hasActive || !activeFirmId || !activeClientId) return;
    const timer = window.setInterval(() => {
      loadDocuments().catch(() => undefined);
    }, 1500);
    return () => window.clearInterval(timer);
  }, [documents, activeFirmId, activeClientId, loadDocuments]);

  function handleLogout() {
    setStoredToken(null);
    setUser(null);
    setFirms([]);
    setClients([]);
    setDocuments([]);
    setActiveFirmId(null);
    setActiveClientId(null);
  }

  function handleFirmSwitch(newFirmId: string) {
    setActiveFirmId(newFirmId);
    setActiveClientId(null);
    setDocuments([]);
    setInspectedDocId(null);
    setModalEvidence(null);
  }

  function handleClientSwitch(newClientId: string) {
    setActiveClientId(newClientId);
    setDocuments([]);
    setInspectedDocId(null);
    setModalEvidence(null);
  }

  if (booting) {
    return (
      <div className="loading-screen">
        <div className="skeleton" style={{ width: 220, height: 12 }} />
      </div>
    );
  }

  if (!user) {
    return (
      <AuthPage
        onSuccess={(u, fs) => {
          setUser(u);
          setFirms(fs);
          setActiveFirmId(fs[0]?.id || null);
        }}
      />
    );
  }

  const isFirmAdmin = activeFirm?.role === "OWNER" || activeFirm?.role === "ADMIN";
  const activeProcessing = documents.filter((d) => d.status === "QUEUED" || d.status === "PROCESSING").length;

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="brand-badge">PD</div>
          <div className="brand-copy">
            <strong>Practice Desk</strong>
            <span>Accounting Intelligence</span>
          </div>
        </div>

        <div className="context-box">
          <label className="context-field">
            <span className="context-label">Firm</span>
            <select value={activeFirmId || ""} onChange={(e) => handleFirmSwitch(e.target.value)}>
              {firms.length === 0 && <option value="">No firms</option>}
              {firms.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.name} ({f.role})
                </option>
              ))}
            </select>
          </label>

          <label className="context-field">
            <span className="context-label">Client</span>
            <select
              value={activeClientId || ""}
              onChange={(e) => handleClientSwitch(e.target.value)}
              disabled={clients.length === 0}
            >
              {clients.length === 0 && <option value="">No clients assigned</option>}
              {clients.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
        </div>

        <nav className="nav-list">
          <button
            type="button"
            className={activeTab === "overview" ? "nav-item active" : "nav-item"}
            onClick={() => setActiveTab("overview")}
          >
            <LayoutDashboard size={16} /> Overview
          </button>
          <button
            type="button"
            className={activeTab === "documents" ? "nav-item active" : "nav-item"}
            onClick={() => setActiveTab("documents")}
          >
            <FileText size={16} /> Documents
          </button>
          <button
            type="button"
            className={activeTab === "inspector" ? "nav-item active" : "nav-item"}
            onClick={() => setActiveTab("inspector")}
          >
            <FileSearch size={16} /> Extraction
          </button>
          <button
            type="button"
            className={activeTab === "chat" ? "nav-item active" : "nav-item"}
            onClick={() => setActiveTab("chat")}
          >
            <MessageSquare size={16} /> Ask Practice Desk
          </button>
          {isFirmAdmin && (
            <button
              type="button"
              className={activeTab === "admin" ? "nav-item active" : "nav-item"}
              onClick={() => setActiveTab("admin")}
            >
              <Settings size={16} /> Members &amp; Access
            </button>
          )}
        </nav>

        <div className="sidebar-footer">
          <div className="profile-row">
            <div className="avatar">{user.full_name.split(" ").map((n) => n[0]).slice(0, 2).join("").toUpperCase()}</div>
            <div>
              <strong>{user.full_name}</strong>
              <span>{activeFirm?.role || "Member"} · <button type="button" onClick={handleLogout} style={{ border:0, background:"transparent", color:"#94a3b8", padding:0, cursor:"pointer" }}>Sign out</button></span>
            </div>
          </div>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div className="breadcrumb">
            <Building2 size={14} />
            <strong>{activeFirm ? activeFirm.name : "No Firm Selected"}</strong>
            <span className="breadcrumb-sep">/</span>
            <span>{activeClient ? activeClient.name : "No workspace"}</span>
          </div>
          <div className="topbar-actions">
            {activeProcessing > 0 && (
              <button type="button" className="processing-chip" onClick={() => setActiveTab("documents")}>
                <LoaderCircle size={12} /> {activeProcessing} processing
              </button>
            )}
            {activeClient && <span className="index-chip">Search index v{activeClient.index_version}</span>}
            <button type="button" className="btn-icon" aria-label="Help"><CircleHelp size={17} /></button>
            <span className="avatar" style={{ width:30,height:30,background:"#e2e8f0",color:"#334155" }}>
              {user.full_name.split(" ").map((n) => n[0]).slice(0,2).join("").toUpperCase()}
            </span>
          </div>
        </header>

        <div className="workspace-body">
          {activeTab === "admin" && activeFirm && isFirmAdmin ? (
            <PracticeAdmin
              firmId={activeFirm.id}
              firmName={activeFirm.name}
              clients={clients}
              onClientsUpdated={loadClients}
              onFirmCreated={loadFirmsAndProfile}
            />
          ) : !activeFirm || !activeClient ? (
            <div className="card" style={{ minHeight: 420, alignItems:"center", justifyContent:"center", textAlign:"center" }}>
              <div className="workspace-icon" style={{ width:44,height:44,background:"#fef2f2",color:"#b91c1c" }}><ShieldX size={20} /></div>
              <h2>Access denied</h2>
              <p className="muted" style={{ maxWidth:420 }}>
                You don't have access to this client workspace. {isFirmAdmin
                  ? "Create or select an available workspace from Members & Access."
                  : "Ask a firm administrator to assign you to a client workspace."}
              </p>
              {clients.length > 0 && (
                <button type="button" className="btn-primary" onClick={() => handleClientSwitch(clients[0].id)}>
                  Return to My Clients
                </button>
              )}
            </div>
          ) : (
            <>
              {activeTab === "overview" && (
                <DashboardPanel
                  firmName={activeFirm.name}
                  firmRole={activeFirm.role}
                  clientName={activeClient.name}
                  documents={documents}
                  clients={clients}
                  onOpenClient={(clientId) => {
                    handleClientSwitch(clientId);
                    setActiveTab("documents");
                  }}
                  onUpload={() => setActiveTab("documents")}
                  onChat={() => setActiveTab("chat")}
                />
              )}
              {activeTab === "documents" && (
                <DocumentsPanel
                  firmId={activeFirm.id}
                  clientId={activeClient.id}
                  role={activeFirm.role}
                  documents={documents}
                  onRefresh={loadDocuments}
                  onInspect={(docId) => {
                    setInspectedDocId(docId);
                    setActiveTab("inspector");
                  }}
                />
              )}
              {activeTab === "inspector" && (
                <InspectorPanel
                  firmId={activeFirm.id}
                  clientId={activeClient.id}
                  documents={documents}
                  selectedDocId={inspectedDocId}
                  onSelectDoc={setInspectedDocId}
                  onOpenEvidence={setModalEvidence}
                />
              )}
              {activeTab === "chat" && (
                <ChatPanel
                  firmId={activeFirm.id}
                  clientId={activeClient.id}
                  clientName={activeClient.name}
                  onOpenEvidence={setModalEvidence}
                />
              )}
            </>
          )}
        </div>
      </main>

      {activeFirm && activeClient && (
        <EvidenceModal
          firmId={activeFirm.id}
          clientId={activeClient.id}
          evidence={modalEvidence}
          onClose={() => setModalEvidence(null)}
        />
      )}
    </div>
  );
}
