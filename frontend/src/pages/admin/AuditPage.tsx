import { useState } from "react";
import { api, ApiError } from "../../api/client";
import type { AuditEntry } from "../../api/types";
import { Badge, Empty, ErrorBox, Field, Loading, Modal, PageHeader } from "../../components/ui";
import { fmtDateTime } from "../../lib/format";
import { useApi } from "../../lib/useApi";
import { useParamsState } from "../../lib/useParamsState";

const KEYS = ["action", "entity_type", "entity_id", "outcome", "date_from", "date_to"] as const;
const LIMIT = 100;

export function AuditPage() {
  const { values: f, set } = useParamsState(KEYS);
  const [before, setBefore] = useState<number[]>([]);
  const cursor = before.at(-1);
  const { data, error, loading, reload } = useApi(
    () => api<AuditEntry[]>("/audit-logs", { query: {
      ...f, limit: LIMIT, before_id: cursor,
      // اليوم كاملاً بتوقيت طرابلس (UTC+2 طوال السنة)
      date_from: f.date_from ? `${f.date_from}T00:00:00+02:00` : undefined,
      date_to: f.date_to ? `${f.date_to}T23:59:59+02:00` : undefined,
    } }), [JSON.stringify(f), cursor]);
  const [chain, setChain] = useState<{ ok: boolean; checked: number; broken_at_id: number | null; reason: string | null }>();
  const [chainErr, setChainErr] = useState<ApiError>();
  const [shown, setShown] = useState<AuditEntry | null>(null);
  const setF = (p: Partial<Record<(typeof KEYS)[number], string>>) => { setBefore([]); set(p); };

  return (
    <>
      <PageHeader title="سجل التدقيق" sub="للإضافة فقط، ومحمي بسلسلة بصمات تكشف أي تعديل أو حذف."
        actions={<button className="btn" onClick={() => api<typeof chain>("/audit-logs/verify").then(setChain).catch(setChainErr)}>التحقق من سلامة السلسلة</button>} />
      {chain && (chain.ok
        ? <div className="alert alert-ok">السلسلة سليمة: فُحص {chain.checked} قيداً.</div>
        : <div className="alert alert-bad">السلسلة مكسورة عند القيد {chain.broken_at_id} ({chain.reason}). أبلغ مدير النظام فوراً.</div>)}
      <ErrorBox error={chainErr} />
      <div className="card">
        <div className="filters">
          <Field label="الإجراء"><input dir="ltr" value={f.action} onChange={(e) => setF({ action: e.target.value })} placeholder="company.update" /></Field>
          <Field label="نوع الكيان"><input dir="ltr" value={f.entity_type} onChange={(e) => setF({ entity_type: e.target.value })} placeholder="company" /></Field>
          <Field label="معرّف الكيان"><input dir="ltr" value={f.entity_id} onChange={(e) => setF({ entity_id: e.target.value })} /></Field>
          <Field label="النتيجة">
            <select value={f.outcome} onChange={(e) => setF({ outcome: e.target.value })}>
              <option value="">الكل</option><option value="success">نجاح</option><option value="failure">فشل</option><option value="denied">مرفوض</option>
            </select>
          </Field>
          <Field label="من"><input type="date" value={f.date_from} onChange={(e) => setF({ date_from: e.target.value })} /></Field>
          <Field label="إلى"><input type="date" value={f.date_to} onChange={(e) => setF({ date_to: e.target.value })} /></Field>
        </div>
        <ErrorBox error={error} onRetry={reload} />
        {loading && !data && <Loading />}
        {data && data.length === 0 && <Empty />}
        {data && data.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>#</th><th>الوقت</th><th>المستخدم</th><th>الإجراء</th><th>الكيان</th><th>النتيجة</th><th>IP</th><th></th></tr></thead>
              <tbody>
                {data.map((e) => (
                  <tr key={e.id}>
                    <td className="num">{e.id}</td>
                    <td>{fmtDateTime(e.at)}</td>
                    <td>{e.actor_username ?? "—"}</td>
                    <td className="mono">{e.action}</td>
                    <td><span className="mono">{e.entity_type}</span>{e.entity_id && <div className="mono muted" style={{ fontSize: ".72rem" }}>{e.entity_id}</div>}</td>
                    <td><Badge status={e.outcome === "success" ? "valid" : "rejected"}>{e.outcome === "success" ? "نجاح" : e.outcome === "denied" ? "مرفوض" : "فشل"}</Badge></td>
                    <td className="mono">{e.ip ?? "—"}</td>
                    <td>{e.details && <button className="btn btn-sm" onClick={() => setShown(e)}>التفاصيل</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="pagination">
          <button className="btn btn-sm" disabled={!before.length} onClick={() => setBefore(before.slice(0, -1))}>الأحدث</button>
          <button className="btn btn-sm" disabled={!data || data.length < LIMIT} onClick={() => data && setBefore([...before, data[data.length - 1].id])}>الأقدم</button>
        </div>
      </div>
      {shown && (
        <Modal title={`القيد ${shown.id}: ${shown.action}`} onClose={() => setShown(null)} wide>
          <pre className="mono" style={{ whiteSpace: "pre-wrap", direction: "ltr", textAlign: "left", background: "#f6f8fa", padding: ".75rem", borderRadius: 6 }}>
            {JSON.stringify(shown.details, null, 2)}
          </pre>
          <div className="muted mono" style={{ fontSize: ".72rem" }}>hash: {shown.hash}</div>
        </Modal>
      )}
    </>
  );
}
