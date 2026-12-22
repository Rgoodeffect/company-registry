import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { Doc, Page } from "../api/types";
import { Badge, Empty, ErrorBox, Field, Loading, PageHeader, Pagination } from "../components/ui";
import { daysLabel, fmtDate } from "../lib/format";
import { DOC_STATUS } from "../lib/labels";
import { useApi } from "../lib/useApi";
import { useDocumentTypes } from "../lib/useCategories";
import { useParamsState } from "../lib/useParamsState";

const KEYS = ["status", "document_type_id", "expiring_within_days"] as const;
const PAGE_SIZE = 50;

export function DocumentsPage() {
  const { values: f, set, page } = useParamsState(KEYS);
  const types = useDocumentTypes();
  const { data, error, loading, reload } = useApi(
    () => api<Page<Doc> & { today: string }>("/documents", { query: { ...f, page, page_size: PAGE_SIZE } }),
    [JSON.stringify(f), page],
  );
  return (
    <>
      <PageHeader title="متابعة المستندات" sub={data ? `الحالات محسوبة ليوم ${fmtDate(data.today)} بتوقيت طرابلس، والأقرب انتهاءً أولاً` : undefined} />
      <div className="card">
        <div className="filters">
          <Field label="الحالة">
            <select value={f.status} onChange={(e) => set({ status: e.target.value })}>
              <option value="">الكل</option>
              {Object.entries(DOC_STATUS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Field>
          <Field label="نوع المستند">
            <select value={f.document_type_id} onChange={(e) => set({ document_type_id: e.target.value })}>
              <option value="">الكل</option>
              {types.data?.map((t) => <option key={t.id} value={t.id}>{t.name_ar}</option>)}
            </select>
          </Field>
          <Field label="ينتهي خلال (يوم)">
            <input type="number" min={0} max={3650} value={f.expiring_within_days} onChange={(e) => set({ expiring_within_days: e.target.value })} />
          </Field>
        </div>
        <ErrorBox error={error} onRetry={reload} />
        {loading && !data && <Loading />}
        {data && data.items.length === 0 && <Empty>لا مستندات مطابقة</Empty>}
        {data && data.items.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>الشركة</th><th>المستند</th><th>الرقم</th><th>تاريخ الانتهاء</th><th>المتبقي</th><th>الحالة</th></tr></thead>
              <tbody>
                {data.items.map((d) => (
                  <tr key={d.id}>
                    <td><Link to={`/companies/${d.company_id}`}>{d.company_name ?? "—"}</Link>{d.company_file_no && <div className="muted">ملف {d.company_file_no}</div>}</td>
                    <td>{d.document_type.name_ar}</td>
                    <td>{d.doc_no ?? "—"}</td>
                    <td>{fmtDate(d.expiry_date)}</td>
                    <td>{daysLabel(d.days_left)}</td>
                    <td><Badge status={d.status}>{d.status_ar}</Badge></td>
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
