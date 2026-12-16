import type { ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Clock3, FileWarning, LoaderCircle } from "lucide-react";

export function PageHeader({
  title,
  subtitle,
  actions,
}: {
  title: string;
  subtitle?: string;
  actions?: ReactNode;
}) {
  return (
    <header className="page-header">
      <div>
        <h1>{title}</h1>
        {subtitle && <p>{subtitle}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </header>
  );
}

export function StatusBadge({ status }: { status: "QUEUED" | "PROCESSING" | "READY" | "FAILED" }) {
  const Icon =
    status === "READY"
      ? CheckCircle2
      : status === "FAILED"
        ? FileWarning
        : status === "PROCESSING"
          ? LoaderCircle
          : Clock3;
  return (
    <span className={`status-pill status-${status.toLowerCase()}`}>
      <Icon size={12} />
      {status}
    </span>
  );
}

export function LoadingSkeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="panel-stack" aria-label="Loading">
      {Array.from({ length: rows }).map((_, i) => (
        <div className="skeleton" key={i} style={{ height: i === 0 ? 44 : 70 }} />
      ))}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  icon,
}: {
  title: string;
  description: string;
  icon?: ReactNode;
}) {
  return (
    <div className="empty-state">
      {icon}
      <strong>{title}</strong>
      <p className="muted">{description}</p>
    </div>
  );
}

export function RoleBadge({ role }: { role: "OWNER" | "ADMIN" | "ACCOUNTANT" | "CLIENT_USER" }) {
  return <span className={`role-badge ${role.toLowerCase()}`}>{role.replace("_", " ")}</span>;
}

export function HumanWarning({ title, detail, page }: { title: string; detail: string; page?: number | null }) {
  return (
    <div className="warning-card">
      <div className="warning-card-icon"><AlertTriangle size={17} /></div>
      <div>
        <strong>{title}</strong>
        <p>{detail}</p>
        {page !== undefined && page !== null && <p>Source: Page {page}</p>}
      </div>
    </div>
  );
}
