export type UUID = string;

export interface Me {
  id: UUID; username: string; full_name: string; email: string; is_active: boolean;
  must_change_password: boolean; role_codes: string[]; permissions: string[]; last_login_at: string | null;
}
export interface Page<T> { items: T[]; total: number; page: number; page_size: number }

export interface Category {
  id: UUID; code: string; name_ar: string; description_ar: string | null; is_active: boolean; sort_order: number;
  origin: string; companies_count?: number;
}
export interface Phone { number_raw: string; number_normalized: string; is_valid_libyan: boolean }
export interface CompanySummary {
  id: UUID; file_no: string | null; legal_name: string; trade_name: string | null; city: string | null;
  record_status: string; needs_human_review: boolean; phones: Phone[]; categories: Category[];
  primary_category_id: UUID | null; deleted_at: string | null; updated_at: string;
}
export interface Company extends CompanySummary {
  name_as_source: string | null; commercial_reg_no: string | null; tax_no: string | null; legal_form: string | null;
  activity: string | null; address: string | null; email: string | null; authorized_person: string | null;
  notes: string | null; historical_note: string | null; source_document: string | null; source_page: number | null;
  source_ref: string | null; review_reasons: string[] | null; verified_by: UUID | null; verified_at: string | null;
  created_by: UUID | null; updated_by: UUID | null;
  created_at: string; version: number;
}
export interface Duplicate {
  id: UUID; company_a_id: UUID; company_b_id: UUID; company_a_name: string; company_b_name: string; reason: string;
  detail: string | null; status: string; resolution_note: string | null; resolved_at: string | null; created_at: string;
}
export interface CompanyWrite { company: Company; duplicate_warnings: Duplicate[] }

export interface DocumentType {
  id: UUID; code: string; name_ar: string; description_ar: string | null; has_expiry: boolean; has_number: boolean;
  allowed_mime: string[]; max_size_mb: number | null; is_active: boolean; sort_order: number; origin: string;
}
export interface DocVersion {
  id: UUID; version_no: number; original_filename: string; mime: string; size_bytes: number; sha256: string;
  scan_status: string; scan_detail: string | null; uploaded_at: string; uploaded_by: UUID | null;
}
export interface Doc {
  id: UUID; company_id: UUID; document_type: DocumentType; doc_no: string | null; issuer: string | null;
  issue_date: string | null; expiry_date: string | null; notes: string | null; verification_status: string;
  rejection_reason: string | null; verified_at: string | null; created_at: string; updated_at: string; version: number;
  versions: DocVersion[]; status: string; status_ar: string; days_left: number | null; created_by: UUID | null;
  updated_by: UUID | null; company_name?: string | null; company_file_no?: string | null;
}
export interface RequirementStatus {
  document_type: DocumentType; is_mandatory: boolean; required_by: string[]; document_id: UUID | null;
  status: string; status_ar: string;
}
export interface CompanyDocuments { documents: Doc[]; requirements: RequirementStatus[]; missing_mandatory: number; today: string }
export interface Requirement { document_type: DocumentType; is_mandatory: boolean }

export interface ChecklistItem {
  id: UUID; document_type_id: UUID | null; label: string; is_mandatory: boolean; origin: string; is_satisfied: boolean;
  note: string | null; checked_at: string | null; document_id: UUID | null; document_status: string | null;
  document_status_ar: string | null;
}
export interface WfEvent {
  id: UUID; action: string; duty: string; from_status: string | null; to_status: string | null;
  actor_username: string | null; comment: string | null; details: Record<string, unknown> | null; at: string;
}
export interface CertificateRef { id: UUID; serial_no: string; status: string; status_ar: string }
export interface RequestSummary {
  id: UUID; request_no: string; company_id: UUID; company_name: string; request_type: string; status: string;
  status_ar: string; assigned_to: UUID | null; assigned_to_username: string | null; assigned_to_name: string | null;
  submitted_at: string | null; decided_at: string | null; created_at: string; updated_at: string; version: number;
}
export interface RegRequest extends RequestSummary {
  notes: string | null; decision_note: string | null; suspended_from: string | null; checklist: ChecklistItem[];
  events: WfEvent[]; allowed_actions: string[]; readiness_problems: string[]; separation_enforced: boolean;
  certificates: CertificateRef[];
}

export interface CertificateSummary {
  id: UUID; serial_no: string; company_id: UUID; request_id: UUID; company_name_snapshot: string;
  file_no_snapshot: string | null; issue_date: string; expiry_date: string; status: string; display_status: string;
  display_status_ar: string; days_left: number | null; replaces_id: UUID | null; replaced_by_id: UUID | null;
  issued_at: string;
}
export interface CertEvent { id: UUID; type: string; type_ar: string; reason: string | null; actor_username: string | null; at: string }
export interface Certificate extends CertificateSummary {
  data_snapshot: Record<string, unknown>; validity_months: number; status_reason: string | null;
  status_changed_at: string | null; pdf_sha256: string; pdf_size_bytes: number; version: number;
  events: CertEvent[]; allowed_actions: string[];
}
export interface Verification {
  serial_no: string; company_name: string; issue_date: string; expiry_date: string; status: string; status_ar: string;
  replaced_by_serial_no: string | null;
}

export interface Notification {
  id: UUID; kind: string; kind_ar: string; entity_type: string; entity_id: UUID; company_id: UUID | null;
  threshold_days: number; due_date: string; title: string; body: string; created_at: string; read_at: string | null;
  closed_at: string | null; closed_reason: string | null;
}
export interface NotificationPage extends Page<Notification> { unread: number }
export interface AlertRun {
  id: UUID; run_date: string; trigger: string; status: string; started_at: string; finished_at: string | null;
  thresholds: string | null; scanned_documents: number; scanned_certificates: number; created_count: number;
  closed_count: number; error: string | null;
}

export interface Count { status: string; label: string; count: number }
export interface Bucket { label: string; from_days: number | null; to_days: number; count: number }
export interface Dashboard {
  today: string; thresholds_days: number[];
  companies?: { total: number; by_status: Count[]; needs_human_review: number; open_duplicate_candidates: number;
    by_category: { category_id: UUID; name: string; count: number }[]; without_category: number };
  documents?: { total: number; by_status: Count[]; expiry_buckets: Bucket[] };
  requests?: { total: number; active: number; unassigned_active: number; by_status: Count[] };
  certificates?: { total: number; by_status: Count[]; issued_this_year: number; expiry_buckets: Bucket[] };
  alerts_last_run: { run_date: string; status: string; trigger: string; finished_at: string | null; created_count: number } | null;
}

export interface SearchItem { id: UUID; title: string; subtitle: string; status_ar: string | null; company_id?: UUID }
export interface SearchResult { q: string; results: Partial<Record<"companies" | "requests" | "certificates" | "documents", { total: number; items: SearchItem[] }>> }

export interface ReportColumn { key: string; header: string; type: "text" | "int" | "date" | "datetime" | "bool" }
export interface JsonSchemaProp { type?: string; enum?: string[]; anyOf?: JsonSchemaProp[]; format?: string; default?: unknown; minimum?: number; maximum?: number }
export interface ReportDef {
  name: string; title: string; description: string; columns: ReportColumn[];
  filters: { name: string; label: string; schema: JsonSchemaProp }[]; can_export: boolean;
}
export interface ReportPreview { name: string; title: string; today: string; total: number; columns: ReportColumn[]; rows: Record<string, unknown>[]; truncated: boolean }

export interface User {
  id: UUID; username: string; full_name: string; email: string; is_active: boolean; must_change_password: boolean;
  role_codes: string[]; last_login_at: string | null; locked_until: string | null; created_at: string;
}
export interface Role { code: string; name_ar: string; permissions: { code: string; name_ar: string }[] }
export interface Setting { key: string; value: unknown; scope: string; description_ar: string | null; updated_at: string }
export interface AuditEntry {
  id: number; at: string; actor_username: string | null; action: string; entity_type: string | null;
  entity_id: string | null; outcome: string; details: Record<string, unknown> | null; ip: string | null; hash: string;
}

// ---------- الاستيراد من الجرد ----------
export type ImportOutcome = "imported" | "skipped_struck" | "skipped_unregistered" | "skipped_already_imported" | "error";
export type ImportCounts = Record<ImportOutcome | "total", number> & { duplicate_candidates?: number; with_category?: number };
export interface ImportHeading {
  heading: string; count: number; suggested_category: string | null; suggested_category_id: string | null;
  list_type: string; pages: number[];
}
export interface ImportPreviewRow {
  position: number; key: string; outcome: ImportOutcome; outcome_ar: string; message: string | null;
  source_page: number | null; list_type: string | null; sheet_heading: string | null; name_as_source: string | null;
  legal_name: string | null; phones: string[]; historical_note: string | null; category_id: string | null;
  review_reasons: string[];
}
export interface ImportPreview {
  file_name: string; file_sha256: string; review_file_name: string | null; counts: ImportCounts;
  headings: ImportHeading[]; rows: ImportPreviewRow[];
}
export interface ImportBatchT {
  id: string; source_document: string; file_name: string; file_sha256: string; review_file_name: string | null;
  options: { category_mapping: Record<string, string>; mapping_reason: string | null; include_unregistered: boolean; unregistered_reason: string | null };
  counts: ImportCounts; note: string | null; created_at: string; created_by_username: string | null; created_by_name: string | null;
}
export interface ImportRowT {
  id: string; position: number; key: string; source_page: number | null; list_type: string | null; list_type_ar: string | null;
  sheet_heading: string | null; name_as_source: string | null; outcome: ImportOutcome; outcome_ar: string; message: string | null;
  review: Record<string, unknown> | null; company_id: string | null;
  company: { record_status: string; needs_human_review: boolean; legal_name: string; deleted: boolean; open_duplicates: number } | null;
}
