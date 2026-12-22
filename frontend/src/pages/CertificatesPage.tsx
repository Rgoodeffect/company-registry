import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { CertificateSummary, Page } from "../api/types";
import { Badge, Empty, ErrorBox, Field, Loading, PageHeader, Pagination } from "../components/ui";
import { daysLabel, fmtDate } from "../lib/format";
import { CERT_STATUS } from "../lib/labels";
import { useApi } from "../lib/useApi";
import { useParamsState } from "../lib/useParamsState";

const KEYS = ["status", "q", "expiring_within_days"] as const;
const PAGE_SIZE = 25;

export function CertificatesPage() {
  const nav = useNavigate();
  const { values: f, set, page } = useParamsState(KEYS);
  const [q, setQ] = useState(f.q);
  useEffect(() => setQ(f.q), [f.q]);
  useEffect(() => {
    const t = setTimeout(() => q !== f.q && set({ q }), 450);
    return () => clearTimeout(t);
  }, [q, f.q, set]);
  const { data, error, loading, reload } = useApi(
    () => api<Page<CertificateSummary>>("/certificates", { query: { ...f, page, page_size: PAGE_SIZE } }),
    [JSON.stringify(f), page],
  );
  return (
    <>
      <PageHeader title="الشهادات" sub="تصدر الشهادة من صفحة الطلب المعتمد. الشهادة الصادرة لا تُعدَّل." />
      <div className="card">
        <div className="filters">
          <Field label="بحث"><input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="رقم الشهادة، اسم الشركة، رقم الملف" /></Field>
          <Field label="الحالة">
            <select value={f.status} onChange={(e) => set({ status: e.target.value })}>
              <option value="">الكل</option>
              {Object.entries(CERT_STATUS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Field>
          <Field label="تنتهي خلال (يوم)"><input type="number" min={0} max={3650} value={f.expiring_within_days} onChange={(e) => set({ expiring_within_days: e.target.value })} /></Field>
        </div>
        <ErrorBox error={error} onRetry={reload} />
        {loading && !data && <Loading />}
        {data && data.items.length === 0 && <Empty>لا شهادات مطابقة</Empty>}
        {data && data.items.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>رقم الشهادة</th><th>الشركة (كما في الشهادة)</th><th>رقم الملف</th><th>الإصدار</th><th>الانتهاء</th><th>الحالة</th></tr></thead>
              <tbody>
                {data.items.map((c) => (
                  <tr key={c.id} className="clickable" onClick={() => nav(`/certificates/${c.id}`)}>
                    <td><Link to={`/certificates/${c.id}`} className="mono" onClick={(e) => e.stopPropagation()}>{c.serial_no}</Link></td>
                    <td>{c.company_name_snapshot}</td>
                    <td>{c.file_no_snapshot ?? "—"}</td>
                    <td>{fmtDate(c.issue_date)}</td>
                    <td>{fmtDate(c.expiry_date)}{c.days_left !== null && <div className="muted">{daysLabel(c.days_left)}</div>}</td>
                    <td><Badge status={c.display_status}>{c.display_status_ar}</Badge></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && <Pagination page={page} pageSize={PAGE_SIZE} total={data.total} onPage={(p) => set({ page: String(p) })} />}
      </div>
    </>
  );
}
