import { FormEvent, useCallback, useEffect, useState } from "react";
import { UserPlus, Building2, Link2 } from "lucide-react";
import { apiFetch } from "../api/client";
import type { ClientWorkspace, FirmRole, Member } from "../types";
import { PageHeader, RoleBadge } from "./ui";

interface PracticeAdminProps {
  firmId: string;
  firmName: string;
  clients: ClientWorkspace[];
  onClientsUpdated: () => Promise<void>;
  onFirmCreated: () => Promise<void>;
}

export function PracticeAdmin({ firmId, firmName, clients, onClientsUpdated, onFirmCreated }: PracticeAdminProps) {
  const [members, setMembers] = useState<Member[]>([]);
  const [newFirmName, setNewFirmName] = useState("");
  const [newClientName, setNewClientName] = useState("");
  const [newClientCode, setNewClientCode] = useState("");
  const [memberEmail, setMemberEmail] = useState("");
  const [memberName, setMemberName] = useState("");
  const [memberPassword, setMemberPassword] = useState("");
  const [memberRole, setMemberRole] = useState<FirmRole>("ACCOUNTANT");
  const [assignClientId, setAssignClientId] = useState("");
  const [assignUserId, setAssignUserId] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadMembers = useCallback(async () => {
    try {
      const list = await apiFetch<Member[]>(`/api/firms/${firmId}/members`);
      setMembers(list);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load members");
    }
  }, [firmId]);

  useEffect(() => {
    loadMembers();
  }, [loadMembers]);

  async function handleCreateFirm(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setMsg(null);
    try {
      await apiFetch("/api/firms", { method: "POST", body: JSON.stringify({ name: newFirmName }) });
      setNewFirmName("");
      setMsg("Created new accounting firm.");
      await onFirmCreated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create firm");
    }
  }

  async function handleCreateClient(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/firms/${firmId}/clients`, {
        method: "POST",
        body: JSON.stringify({ name: newClientName, code: newClientCode.trim() || null }),
      });
      setNewClientName("");
      setNewClientCode("");
      setMsg("Created client workspace.");
      await onClientsUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create client");
    }
  }

  async function handleAddMember(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/firms/${firmId}/members`, {
        method: "POST",
        body: JSON.stringify({
          email: memberEmail,
          role: memberRole,
          full_name: memberName || undefined,
          password: memberPassword || undefined,
        }),
      });
      setMemberEmail("");
      setMemberName("");
      setMemberPassword("");
      setMsg("Added firm member.");
      await loadMembers();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add member");
    }
  }

  async function handleAssign(e: FormEvent) {
    e.preventDefault();
    if (!assignClientId || !assignUserId) return;
    setError(null);
    setMsg(null);
    try {
      await apiFetch(`/api/firms/${firmId}/clients/${assignClientId}/assignments`, {
        method: "POST",
        body: JSON.stringify({ user_id: assignUserId }),
      });
      setMsg("Assigned user to client workspace.");
      await loadMembers();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to assign user");
    }
  }

  return (
    <div className="panel-stack">
      <PageHeader
        title="Members & Access"
        subtitle={`Manage members and client assignments for ${firmName}.`}
      />
      {msg && <div className="alert info">{msg}</div>}
      {error && <div className="alert error">{error}</div>}

      <div className="admin-grid">
        <form onSubmit={handleCreateClient} className="card stack-form">
          <h3>
            <Building2 size={16} /> New Client Workspace ({firmName})
          </h3>
          <label>
            Client Name
            <input required value={newClientName} onChange={(e) => setNewClientName(e.target.value)} placeholder="Juniper Transit" />
          </label>
          <label>
            Client Code (Optional)
            <input value={newClientCode} onChange={(e) => setNewClientCode(e.target.value)} placeholder="JT-01" />
          </label>
          <button type="submit" className="btn-primary">
            Create Client Workspace
          </button>
        </form>

        <form onSubmit={handleAddMember} className="card stack-form">
          <h3>
            <UserPlus size={16} /> Add Firm Member
          </h3>
          <label>
            Email
            <input type="email" required value={memberEmail} onChange={(e) => setMemberEmail(e.target.value)} placeholder="accountant@firm.com" />
          </label>
          <label>
            Full Name (for new user)
            <input value={memberName} onChange={(e) => setMemberName(e.target.value)} placeholder="Asha Patel" />
          </label>
          <label>
            Initial Password (for new user)
            <input type="password" minLength={8} value={memberPassword} onChange={(e) => setMemberPassword(e.target.value)} placeholder="Min 8 chars" />
          </label>
          <label>
            Role
            <select value={memberRole} onChange={(e) => setMemberRole(e.target.value as FirmRole)}>
              <option value="ADMIN">ADMIN</option>
              <option value="ACCOUNTANT">ACCOUNTANT</option>
              <option value="CLIENT_USER">CLIENT_USER</option>
            </select>
          </label>
          <button type="submit" className="btn-primary">
            Add Member
          </button>
        </form>

        <form onSubmit={handleAssign} className="card stack-form">
          <h3>
            <Link2 size={16} /> Assign Accountant / Client User
          </h3>
          <label>
            Client Workspace
            <select required value={assignClientId} onChange={(e) => setAssignClientId(e.target.value)}>
              <option value="">Select client...</option>
              {clients.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Firm Member
            <select required value={assignUserId} onChange={(e) => setAssignUserId(e.target.value)}>
              <option value="">Select member...</option>
              {members.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.full_name} ({m.role})
                </option>
              ))}
            </select>
          </label>
          <button type="submit" className="btn-primary">
            Assign to Client
          </button>
        </form>

        <form onSubmit={handleCreateFirm} className="card stack-form">
          <h3>Create Another Practice / Firm</h3>
          <label>
            Firm Name
            <input required value={newFirmName} onChange={(e) => setNewFirmName(e.target.value)} placeholder="Northstar Audit LLP" />
          </label>
          <button type="submit" className="btn-secondary">
            Create Firm
          </button>
        </form>
      </div>

      <div className="card">
        <h3>Practice Members ({members.length})</h3>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Email</th>
                <th>Role</th>
                <th>Assigned Clients</th>
              </tr>
            </thead>
            <tbody>
              {members.map((m) => (
                <tr key={m.membership_id}>
                  <td>{m.full_name}</td>
                  <td>{m.email}</td>
                  <td>
                    <RoleBadge role={m.role} />
                  </td>
                  <td>
                    {m.role === "OWNER" || m.role === "ADMIN"
                      ? "All firm clients"
                      : m.assigned_client_ids
                          .map((cid) => clients.find((c) => c.id === cid)?.name || cid.slice(0, 8))
                          .join(", ") || "None"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
