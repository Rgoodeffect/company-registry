import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { Duplicate } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { fmtDateTime } from "../lib/format";
import { DUP_REASON, DUP_STATUS } from "../lib/labels";
import { Badge, Empty, Field, Modal, ErrorBox, useToast } from "./ui";
import { ApiError } from "../api/client";

function ResolveDialog({ dup, onDone, onClose }: { dup: Duplicate; onDone: () => void; onClose: () => void }) {
  const [status, setStatus] = useState<"not_duplicate" | "confirmed_duplicate">("not_duplicate");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError>();
  const submit = async () => {
    setBusy(true);
    try {
      await api(`/duplicates/${dup.id}/resolve`, { body: { status, note: note.trim() } });
      onDone();
      onClose();
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title="البت في اشتباه التكرار" onClose={onClose} footer={<>
      <button className="btn btn-primary" disabled={busy || note.trim().length < 3} onClick={submit}>حفظ القرار</button>
      <button className="btn" onClick={onClose}>إلغاء</button>
    </>}>
      <p><strong>{dup.company_a_name}</strong> ↔ <strong>{dup.company_b_name}</strong></p>
      <p className="muted">السبب: {DUP_REASON[dup.reason] ?? dup.reason}{dup.detail && ` — ${dup.detail}`}</p>
      <div className="alert alert-info">لا يوجد دمج تلقائي. «تكرار مؤكد» يوثّق القرار فقط؛ معالجة السجل المكرر (حذفه منطقياً مثلاً) تتم يدوياً بعد المراجعة.</div>
      <Field label="القرار">
        <select value={status} onChange={(e) => setStatus(e.target.value as typeof status)}>
          <option value="not_duplicate">ليس تكراراً (شركتان مختلفتان)</option>
          <option value="confirmed_duplicate">تكرار مؤكد</option>
        </select>
      </Field>
      <Field label="التعليل" required hint="3 أحرف على الأقل"><textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} /></Field>
      <ErrorBox error={error} />
    </Modal>
  );
}

export function DuplicateList({ items, reload, currentId }: { items: Duplicate[]; reload: () => void; currentId?: string }) {
  const { can } = useAuth();
  const toast = useToast();
  const [resolving, setResolving] = useState<Duplicate | null>(null);
  if (items.length === 0) return <Empty>لا اشتباهات تكرار</Empty>;
  const link = (id: string, name: string) => (id === currentId ? <strong>{name}</strong> : <Link to={`/companies/${id}`}>{name}</Link>);
  return (
    <div className="table-wrap">
      <table className="table">
        <thead><tr><th>الشركة الأولى</th><th>الشركة الثانية</th><th>السبب</th><th>الحالة</th><th>التاريخ</th><th></th></tr></thead>
        <tbody>
          {items.map((d) => (
            <tr key={d.id}>
              <td>{link(d.company_a_id, d.company_a_name)}</td>
              <td>{link(d.company_b_id, d.company_b_name)}</td>
              <td>{DUP_REASON[d.reason] ?? d.reason}{d.detail && <div className="muted">{d.detail}</div>}</td>
              <td><Badge status={d.status}>{DUP_STATUS[d.status] ?? d.status}</Badge>{d.resolution_note && <div className="muted">{d.resolution_note}</div>}</td>
              <td>{fmtDateTime(d.resolved_at ?? d.created_at)}</td>
              <td>{d.status === "open" && can("companies.verify") && <button className="btn btn-sm" onClick={() => setResolving(d)}>البت</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {resolving && <ResolveDialog dup={resolving} onDone={() => { toast("حُفظ القرار"); reload(); }} onClose={() => setResolving(null)} />}
    </div>
  );
}
