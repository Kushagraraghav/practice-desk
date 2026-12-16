export type FirmRole = "OWNER" | "ADMIN" | "ACCOUNTANT" | "CLIENT_USER";
export type DocumentStatus = "QUEUED" | "PROCESSING" | "READY" | "FAILED";
export type JobStage = "EXTRACTION" | "STRUCTURING" | "INDEXING";

export interface User {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  created_at: string;
}

export interface Firm {
  id: string;
  name: string;
  slug: string;
  role: FirmRole;
  created_at: string;
}

export interface ClientWorkspace {
  id: string;
  firm_id: string;
  name: string;
  code: string | null;
  index_version: number;
  created_at: string;
}

export interface Member {
  membership_id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: FirmRole;
  assigned_client_ids: string[];
  created_at: string;
}

export interface DocumentJob {
  id: string;
  document_id: string;
  status: DocumentStatus;
  current_stage: JobStage;
  failure_stage: JobStage | null;
  error_message: string | null;
  retry_count: number;
  max_retries: number;
  extraction_duration_ms: number | null;
  ocr_used: boolean;
  indexing_duration_ms: number | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface DocumentItem {
  id: string;
  firm_id: string;
  client_workspace_id: string;
  original_filename: string;
  mime_type: string;
  extension: string;
  size_bytes: number;
  sha256: string;
  status: DocumentStatus;
  page_count: number | null;
  created_at: string;
  ready_at: string | null;
  latest_job: DocumentJob | null;
}

export interface EvidenceItem {
  citation_id: string | null;
  document_id: string;
  document_name: string;
  page: number;
  section: string | null;
  passage: string;
  anchor: string;
  bbox: number[] | null;
  score?: number | null;
}

export interface ChatMessage {
  id: string;
  session_id: string;
  role: "user" | "assistant";
  content: string;
  cache_status: string | null;
  index_version: number | null;
  llm_status: string | null;
  llm_error: string | null;
  evidence: EvidenceItem[];
  created_at: string;
}

export interface ChatSession {
  id: string;
  firm_id: string;
  client_workspace_id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ExtractionDetail {
  document: {
    id: string;
    firm_id: string;
    client_workspace_id: string;
    original_filename: string;
    status: DocumentStatus;
    page_count: number | null;
    sha256: string;
  };
  extraction: {
    document_type: string | null;
    summary: Record<string, unknown> | null;
    tables: Array<{
      table_index: number;
      page_number: number;
      headers: string[];
      rows: string[][];
      method?: string;
    }>;
    extraction_version: string | null;
  };
  pages: Array<{
    page_number: number;
    extraction_method: string;
    confidence: number | null;
    needs_review: boolean;
    applied_rotation: number;
    text_content: string;
    tables: Array<{
      table_index: number;
      page_number: number;
      headers: string[];
      rows: string[][];
    }>;
  }>;
  invoices: Array<{
    id: string;
    vendor_name: string | null;
    vendor_gstin: string | null;
    supplier_name: string | null;
    manufacturer_name: string | null;
    manufacturer_gstin: string | null;
    bill_to_name: string | null;
    invoice_number: string | null;
    invoice_date: string | null;
    currency: string | null;
    displayed_total: string | null;
    calculated_row_total: string | null;
    has_mismatch: boolean;
    line_items: Array<{
      id: string;
      line_index: number;
      description: string | null;
      quantity: string | null;
      unit_price: string | null;
      tax_amount: string | null;
      amount: string | null;
      page_number: number;
    }>;
  }>;
  warnings: Array<{
    id: string;
    document_id: string;
    page: number | null;
    warning_type: string;
    status: string;
    reason: string;
    details: Record<string, unknown> | null;
  }>;
}
