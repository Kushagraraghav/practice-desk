import { FormEvent, useEffect, useState } from "react";
import { Send, Plus, FileText, Search } from "lucide-react";
import { apiFetch } from "../api/client";
import type { ChatMessage, ChatSession, EvidenceItem } from "../types";
import { PageHeader } from "./ui";

interface ChatPanelProps {
  firmId: string;
  clientId: string;
  clientName: string;
  onOpenEvidence: (ev: EvidenceItem) => void;
}

export function ChatPanel({ firmId, clientId, clientName, onOpenEvidence }: ChatPanelProps) {
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Reset all chat context strictly whenever firm or client workspace switches
  useEffect(() => {
    setSessions([]);
    setActiveSessionId(null);
    setMessages([]);
    setQuery("");
    setError(null);

    let cancelled = false;
    apiFetch<ChatSession[]>(`/api/firms/${firmId}/clients/${clientId}/chat/sessions`)
      .then((list) => {
        if (!cancelled) {
          setSessions(list);
        }
      })
      .catch(() => {
        if (!cancelled) setSessions([]);
      });
    return () => {
      cancelled = true;
    };
  }, [firmId, clientId]);

  async function loadSession(sessionId: string) {
    setActiveSessionId(sessionId);
    setError(null);
    try {
      const msgs = await apiFetch<ChatMessage[]>(
        `/api/firms/${firmId}/clients/${clientId}/chat/sessions/${sessionId}/messages`
      );
      setMessages(msgs);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load chat history");
    }
  }

  async function handleSend(e: FormEvent) {
    e.preventDefault();
    const trimmed = query.trim();
    if (!trimmed || loading) return;
    setError(null);
    setLoading(true);
    try {
      const res = await apiFetch<ChatMessage>(`/api/firms/${firmId}/clients/${clientId}/chat`, {
        method: "POST",
        body: JSON.stringify({
          query: trimmed,
          session_id: activeSessionId,
        }),
      });
      setQuery("");
      if (!activeSessionId) {
        setActiveSessionId(res.session_id);
        const list = await apiFetch<ChatSession[]>(`/api/firms/${firmId}/clients/${clientId}/chat/sessions`);
        setSessions(list);
      }
      const msgs = await apiFetch<ChatMessage[]>(
        `/api/firms/${firmId}/clients/${clientId}/chat/sessions/${res.session_id}/messages`
      );
      setMessages(msgs);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Chat request failed");
    } finally {
      setLoading(false);
    }
  }

  function handleNewChat() {
    setActiveSessionId(null);
    setMessages([]);
    setError(null);
  }

  const suggestions =
    clientName === "Juniper Transit"
      ? [
          "Who supplied our steel stock, timber and safety shoes?",
          "What GSTIN is listed for the timber supplier?",
        ]
      : clientName === "Meridian Venue Works"
        ? ["Who supplied our steel, who manufactured it, and what GSTIN belongs to the manufacturer?"]
        : clientName === "Cedar Fulfilment"
          ? [
              "What is the claim deadline for a delayed temperature-controlled shipment?",
              "Does the service notice state a different deadline, or does the agreement supply it?",
            ]
          : ["Which READY document contains the most relevant evidence for this question?"];

  return (
    <div className="panel-stack">
      <PageHeader
        title="Ask Practice Desk"
        subtitle={`Ask evidence-backed questions about ${clientName}.`}
        actions={<button type="button" className="btn-primary" onClick={handleNewChat}><Plus size={14} /> New chat</button>}
      />
      <div className="chat-layout">
      <div className="card chat-sessions">
        <div className="card-header">
          <h4>Conversations</h4>
        </div>
        <div className="session-list">
          {sessions.length === 0 && <p className="muted">No saved sessions for {clientName}.</p>}
          {sessions.map((s) => (
            <button
              key={s.id}
              type="button"
              className={s.id === activeSessionId ? "session-item active" : "session-item"}
              onClick={() => loadSession(s.id)}
            >
              {s.title}
            </button>
          ))}
        </div>
        </div>
      </div>

      <div className="card chat-main">
        <div className="card-header">
          <div>
            <h3>{clientName}</h3>
            <p className="muted">All READY documents · evidence-grounded answers</p>
          </div>
        </div>

        <div className="messages-scroll">
          {messages.length === 0 && (
            <div className="empty-chat">
              <Search size={28} />
              <strong>Ask about {clientName}&apos;s READY documents</strong>
              <p className="muted">Answers are grounded in retrieved evidence and include source pages.</p>
              <div className="suggestion-list">
                {suggestions.map((suggestion) => (
                  <button
                    type="button"
                    className="suggestion-chip"
                    key={suggestion}
                    onClick={() => setQuery(suggestion)}
                  >
                    {suggestion}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((m) => (
            <div key={m.id} className={`msg-bubble msg-${m.role}`}>
              <div className="msg-header">
                <strong>{m.role === "user" ? "You" : "Practice Desk Assistant"}</strong>
                {m.role === "assistant" && (
                  <div className="row-gap">
                    {m.cache_status && (
                      <span className={`pill ${m.cache_status === "HIT" ? "pill-hit" : ""}`}>
                        CACHE {m.cache_status}
                      </span>
                    )}
                    {m.index_version !== null && <span className="pill">idx v{m.index_version}</span>}
                    {m.llm_status && m.llm_status !== "ok" && m.llm_status !== "no_evidence" && (
                      <span className="status-pill status-failed">LLM: {m.llm_status}</span>
                    )}
                  </div>
                )}
              </div>

              <div className="msg-body">{m.content}</div>

              {m.llm_error && <div className="error-note">{m.llm_error}</div>}

              {m.evidence.length > 0 && (
                <div className="citations-row">
                  <span className="meta-label">Cited Evidence ({m.evidence.length}):</span>
                  <div className="evidence-card-grid">
                    {m.evidence.map((ev, i) => (
                      <button
                        key={ev.citation_id || `${ev.anchor}-${i}`}
                        type="button"
                        className="evidence-card"
                        onClick={() => onOpenEvidence(ev)}
                      >
                        <span className="evidence-card-icon"><FileText size={16} /></span>
                        <span>
                          <strong>{ev.document_name}</strong>
                          <small>Page {ev.page}{ev.section ? ` · ${ev.section}` : ""}</small>
                          <em>{ev.passage.slice(0, 180)}{ev.passage.length > 180 ? "…" : ""}</em>
                        </span>
                        <span className="evidence-open">Open Evidence</span>
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>

        {error && <div className="alert error">{error}</div>}

        <form onSubmit={handleSend} className="chat-input-row">
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={`Ask about ${clientName}'s READY documents...`}
            disabled={loading}
          />
          <button type="submit" className="btn-primary" disabled={loading || !query.trim()}>
            <Send size={15} /> {loading ? "Searching..." : "Ask"}
          </button>
        </form>
      </div>
    </div>
  );
}
