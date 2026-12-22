import { cloneElement, createContext, isValidElement, useCallback, useContext, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { ApiError } from "../api/client";
import { tone } from "../lib/labels";

export function Badge({ status, children }: { status: string; children: ReactNode }) {
  return <span className={`badge badge-${tone(status)}`}>{children}</span>;
}

export function Loading({ label = "جارٍ التحميل…" }: { label?: string }) {
  return <div className="loading" role="status">{label}</div>;
}

export function ErrorBox({ error, onRetry }: { error?: ApiError | string | null; onRetry?: () => void }) {
  if (!error) return null;
  const e = typeof error === "string" ? new ApiError(0, error) : error;
  return (
    <div className="alert alert-bad" role="alert">
      <strong>{e.message}</strong>
      {e.problems.length > 0 && (
        <ul>{e.problems.map((p, i) => <li key={i}>{p}</li>)}</ul>
      )}
      {onRetry && <button className="btn btn-link" onClick={onRetry}>إعادة المحاولة</button>}
    </div>
  );
}

export function Notice({ kind = "info", children }: { kind?: "info" | "warn" | "ok" | "bad"; children: ReactNode }) {
  return <div className={`alert alert-${kind}`}>{children}</div>;
}

export function Empty({ children = "لا توجد سجلات" }: { children?: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function PageHeader({ title, sub, actions }: { title: ReactNode; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-header">
      <div>
        <h1>{title}</h1>
        {sub && <div className="muted">{sub}</div>}
      </div>
      {actions && <div className="actions">{actions}</div>}
    </div>
  );
}

export function Pagination({ page, pageSize, total, onPage }: { page: number; pageSize: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  return (
    <div className="pagination">
      <span className="muted">العدد: {total}</span>
      <button className="btn btn-sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>السابق</button>
      <span>صفحة {page} من {pages}</span>
      <button className="btn btn-sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>التالي</button>
    </div>
  );
}

/** حقل بعنوان؛ التلميح خارج العنوان ومربوط بالعنصر عبر aria-describedby كي لا يطيل اسمه المقروء */
export function Field({ label, children, hint, required }: { label: string; children: ReactNode; hint?: ReactNode; required?: boolean }) {
  const hintId = useId();
  const child = hint && isValidElement<{ "aria-describedby"?: string }>(children)
    ? cloneElement(children, { "aria-describedby": hintId })
    : children;
  return (
    <div className="field">
      <label className="field">
        <span className="field-label">{label}{required && <span className="req" aria-hidden> *</span>}</span>
        {child}
      </label>
      {hint && <span className="hint" id={hintId}>{hint}</span>}
    </div>
  );
}

export function KV({ rows }: { rows: [ReactNode, ReactNode][] }) {
  return (
    <dl className="kv">
      {rows.map(([k, v], i) => (
        <div key={i}><dt>{k}</dt><dd>{v === null || v === undefined || v === "" ? "—" : v}</dd></div>
      ))}
    </dl>
  );
}

export function Modal({ title, onClose, children, footer, wide }: { title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  const id = useId();
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    ref.current?.querySelector<HTMLElement>("input, textarea, select, button")?.focus();
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal${wide ? " modal-wide" : ""}`} role="dialog" aria-modal="true" aria-labelledby={id} ref={ref}>
        <div className="modal-head">
          <h2 id={id}>{title}</h2>
          <button className="btn btn-icon" aria-label="إغلاق" onClick={onClose}>×</button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  );
}

/** نافذة تأكيد بنص تعليل إلزامي (حد أدنى للطول كما يشترط الخادم). */
export function ReasonDialog({ title, label = "السبب", minLength = 3, confirmLabel = "تأكيد", danger, intro, onConfirm, onClose, optional }: {
  title: string; label?: string; minLength?: number; confirmLabel?: string; danger?: boolean; intro?: ReactNode;
  optional?: boolean; onConfirm: (reason: string) => Promise<unknown>; onClose: () => void;
}) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError>();
  const ok = optional ? reason.trim().length === 0 || reason.trim().length >= minLength : reason.trim().length >= minLength;
  const submit = async () => {
    setBusy(true);
    setError(undefined);
    try {
      await onConfirm(reason.trim());
      onClose();
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title={title} onClose={onClose} footer={<>
      <button className={`btn ${danger ? "btn-danger" : "btn-primary"}`} disabled={!ok || busy} onClick={submit}>{busy ? "جارٍ التنفيذ…" : confirmLabel}</button>
      <button className="btn" onClick={onClose}>إلغاء</button>
    </>}>
      {intro}
      <Field label={label} required={!optional} hint={minLength > 1 ? `${minLength} أحرف على الأقل` : undefined}>
        <textarea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={2000} />
      </Field>
      <ErrorBox error={error} />
    </Modal>
  );
}

// ---------- إشعارات عابرة ----------
type Toast = { id: number; text: string; kind: "ok" | "bad" };
const ToastCtx = createContext<(text: string, kind?: "ok" | "bad") => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((text: string, kind: "ok" | "bad" = "ok") => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x, { id, text, kind }]);
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), 4500);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toasts" aria-live="polite">
        {items.map((t) => <div key={t.id} className={`toast toast-${t.kind}`}>{t.text}</div>)}
      </div>
    </ToastCtx.Provider>
  );
}
export const useToast = () => useContext(ToastCtx);

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: [T, ReactNode][]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map(([k, label]) => (
        <button key={k} role="tab" aria-selected={value === k} className={`tab${value === k ? " active" : ""}`} onClick={() => onChange(k)}>{label}</button>
      ))}
    </div>
  );
}
