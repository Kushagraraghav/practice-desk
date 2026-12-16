import { FormEvent, useState } from "react";
import { apiFetch, setStoredToken } from "../api/client";
import type { Firm, User } from "../types";
import { Building2, ShieldCheck, FileSearch, MessageSquareText } from "lucide-react";

interface AuthPayload {
  access_token: string;
  user: User;
  firms: Firm[];
}

interface AuthPageProps {
  onSuccess: (user: User, firms: Firm[]) => void;
}

export function AuthPage({ onSuccess }: AuthPageProps) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [firmName, setFirmName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [demoAccounts, setDemoAccounts] = useState<Array<{ label: string; email: string; firm: string }> | null>(null);
  const [demoInitialized, setDemoInitialized] = useState(false);

  async function initializeDemo() {
    setError(null);
    setLoading(true);
    try {
      const data = await apiFetch<{ initialized: boolean; password: string; accounts: Array<{ label: string; email: string; firm: string }> }>(
        "/api/auth/demo/initialize",
        { method: "POST" }
      );
      setDemoAccounts(data.accounts);
      setDemoInitialized(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to initialize demo environment");
    } finally {
      setLoading(false);
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const path = mode === "login" ? "/api/auth/login" : "/api/auth/register";
      const body =
        mode === "login"
          ? { email, password }
          : {
              email,
              password,
              full_name: fullName,
              firm_name: firmName.trim() || undefined,
            };
      const data = await apiFetch<AuthPayload>(path, {
        method: "POST",
        body: JSON.stringify(body),
      });
      setStoredToken(data.access_token);
      onSuccess(data.user, data.firms);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="auth-shell">
      <section className="auth-hero">
        <div className="brand-badge">PD</div>
        <h1>Evidence-backed document review for accounting practices.</h1>
        <p>Practice Desk brings client documents, extraction, provenance and trusted answers into one secure workspace.</p>
        <div className="feature-list">
          <div className="feature-row"><span className="feature-row-icon"><Building2 size={15} /></span>Secure client workspaces</div>
          <div className="feature-row"><span className="feature-row-icon"><FileSearch size={15} /></span>OCR and structured extraction</div>
          <div className="feature-row"><span className="feature-row-icon"><MessageSquareText size={15} /></span>Evidence-backed answers</div>
          <div className="feature-row"><span className="feature-row-icon"><ShieldCheck size={15} /></span>Traceable, authorized citations</div>
        </div>
      </section>
      <section className="auth-form-side">
      <div className="auth-card">
        <div>
          <h2>Welcome to Practice Desk</h2>
          <p className="muted" style={{ marginTop: 6 }}>Sign in to your accounting workspace.</p>
        </div>

        <div className="tab-row">
          <button
            type="button"
            className={mode === "login" ? "tab-btn active" : "tab-btn"}
            onClick={() => setMode("login")}
          >
            Sign In
          </button>
          <button
            type="button"
            className={mode === "register" ? "tab-btn active" : "tab-btn"}
            onClick={() => setMode("register")}
          >
            Create Practice Account
          </button>
        </div>

        <form onSubmit={handleSubmit} className="stack-form">
          {mode === "register" && (
            <>
              <label>
                Full Name
                <input
                  type="text"
                  required
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Priya Sharma"
                />
              </label>
              <label>
                Accounting Firm / Practice Name
                <input
                  type="text"
                  value={firmName}
                  onChange={(e) => setFirmName(e.target.value)}
                  placeholder="Sharma &amp; Associates LLP"
                />
              </label>
            </>
          )}
          <label>
            Work Email
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@firm.com"
            />
          </label>
          <label>
            Password
            <input
              type="password"
              required
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="At least 8 characters"
            />
          </label>

          {error && <div className="alert error">{error}</div>}

          <button type="submit" className="btn-primary" disabled={loading}>
            {loading ? "Please wait..." : mode === "login" ? "Sign In" : "Create Account & Practice"}
          </button>
        </form>

        {mode === "login" && (
          <div className="demo-access">
            <div className="demo-access-header">
              <div>
                <strong>Demo Access</strong>
                <p className="muted">Initialize synthetic firms and reviewer accounts.</p>
              </div>
              <button type="button" className="btn-secondary small" onClick={initializeDemo} disabled={loading}>
                {demoInitialized ? "Verify Demo Firms" : "Initialize Demo Firms"}
              </button>
            </div>
            {demoAccounts && (
              <div className="demo-account-list">
                {demoAccounts.map((account) => (
                  <button
                    type="button"
                    className="demo-account"
                    key={account.email}
                    onClick={() => setEmail(account.email)}
                  >
                    <span>
                      <strong>{account.label}</strong>
                      <small>{account.email}</small>
                    </span>
                    <span className="demo-password">Password: DemoPass123!</span>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
      </section>
    </div>
  );
}
