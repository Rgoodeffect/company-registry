import { Link, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { Page, RequestSummary } from "../api/types";
import { Badge, Empty, ErrorBox, Field, Loading, PageHeader, Pagination } from "../components/ui";
import { fmtDateTime } from "../lib/format";
import { REQUEST_STATUS, REQUEST_TYPE } from "../lib/labels";
import { useApi } from "../lib/useApi";
import { useParamsState } from "../lib/useParamsState";

const KEYS = ["status", "assigned_to_me", "unassigned"] as const;
const PAGE_SIZE = 25;

export function RequestsPage() {
  const nav = useNavigate();
  const { values: f, set, page } = useParamsState(KEYS);
  const { data, error, loading, reload } = useApi(
    () => api<Page<RequestSummary>>("/requests", { query: { ...f, page, page_size: PAGE_SIZE } }),
    [JSON.stringify(f), page],
  );
  return (
    <>
      <PageHeader title="طلبات التسجيل" sub="يُنشأ الطلب من صفحة الشركة. الأحدث تعديلاً أولاً." />
      <div className="card">
        <div className="filters">
          <Field label="الحالة">
            <select value={f.status} onChange={(e) => set({ status: e.target.value })}>
              <option value="">الكل</option>
              {Object.entries(REQUEST_STATUS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Field>
          <label className="check"><input type="checkbox" checked={f.assigned_to_me === "true"} onChange={(e) => set({ assigned_to_me: e.target.checked ? "true" : "", unassigned: "" })} /> المسندة إليّ</label>
          <label className="check"><input type="checkbox" checked={f.unassigned === "true"} onChange={(e) => set({ unassigned: e.target.checked ? "true" : "", assigned_to_me: "" })} /> غير المسندة</label>
        </div>
        <ErrorBox error={error} onRetry={reload} />
        {loading && !data && <Loading />}
        {data && data.items.length === 0 && <Empty>لا طلبات مطابقة</Empty>}
        {data && data.items.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>رقم الطلب</th><th>الشركة</th><th>النوع</th><th>الحالة</th><th>المسند إليه</th><th>آخر تحديث</th></tr></thead>
              <tbody>
                {data.items.map((r) => (
                  <tr key={r.id} className="clickable" onClick={() => nav(`/requests/${r.id}`)}>
                    <td><Link to={`/requests/${r.id}`} className="mono" onClick={(e) => e.stopPropagation()}>{r.request_no}</Link></td>
                    <td>{r.company_name}</td>
                    <td>{REQUEST_TYPE[r.request_type] ?? r.request_type}</td>
                    <td><Badge status={r.status}>{r.status_ar}</Badge></td>
                    <td>{r.assigned_to_name ?? "—"}</td>
                    <td>{fmtDateTime(r.updated_at)}</td>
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
