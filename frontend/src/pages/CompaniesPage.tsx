import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { CompanySummary, Page } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge, Empty, ErrorBox, Field, Loading, PageHeader, Pagination } from "../components/ui";
import { RECORD_STATUS } from "../lib/labels";
import { useApi } from "../lib/useApi";
import { useCategories } from "../lib/useCategories";
import { useParamsState } from "../lib/useParamsState";

const KEYS = ["q", "category_id", "record_status", "needs_review", "city", "has_open_duplicates", "deleted", "sort"] as const;
const PAGE_SIZE = 25;

export function CompaniesPage() {
  const { can } = useAuth();
  const nav = useNavigate();
  const { values: f, set, page } = useParamsState(KEYS);
  const [q, setQ] = useState(f.q);
  const cats = useCategories();
  useEffect(() => setQ(f.q), [f.q]);
  // البحث بعد توقف الكتابة (يُسجَّل كل بحث في التدقيق، فلا نرسل مع كل حرف)
  useEffect(() => {
    const t = setTimeout(() => q !== f.q && set({ q }), 450);
    return () => clearTimeout(t);
  }, [q, f.q, set]);

  const { data, error, loading, reload } = useApi(
    () => api<Page<CompanySummary>>("/companies", { query: { ...f, page, page_size: PAGE_SIZE } }),
    [JSON.stringify(f), page],
  );
  const catName = (id: string | null) => cats.data?.find((c) => c.id === id)?.name_ar;

  return (
    <>
      <PageHeader title="الشركات" sub="البحث بالاسم (مع تطبيع الكتابة العربية) أو رقم الملف أو السجل التجاري أو الرقم الضريبي أو جزء من الهاتف"
        actions={can("companies.create") && <Link className="btn btn-primary" to="/companies/new">+ إضافة شركة</Link>} />
      <div className="card">
        <div className="filters">
          <Field label="بحث"><input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="اسم، رقم ملف، هاتف…" maxLength={200} /></Field>
          <Field label="التصنيف">
            <select value={f.category_id} onChange={(e) => set({ category_id: e.target.value })}>
              <option value="">الكل</option>
              {cats.data?.map((c) => <option key={c.id} value={c.id}>{c.name_ar}</option>)}
            </select>
          </Field>
          <Field label="حالة البيانات">
            <select value={f.record_status} onChange={(e) => set({ record_status: e.target.value })}>
              <option value="">الكل</option>
              {Object.entries(RECORD_STATUS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Field>
          <Field label="المراجعة البشرية">
            <select value={f.needs_review} onChange={(e) => set({ needs_review: e.target.value })}>
              <option value="">الكل</option><option value="true">بحاجة إلى مراجعة</option><option value="false">روجعت</option>
            </select>
          </Field>
          <Field label="اشتباه تكرار">
            <select value={f.has_open_duplicates} onChange={(e) => set({ has_open_duplicates: e.target.value })}>
              <option value="">الكل</option><option value="true">له اشتباه مفتوح</option><option value="false">لا</option>
            </select>
          </Field>
          <Field label="المدينة"><input value={f.city} onChange={(e) => set({ city: e.target.value })} maxLength={100} /></Field>
          <Field label="الترتيب">
            <select value={f.sort} onChange={(e) => set({ sort: e.target.value })}>
              <option value="">الاسم</option><option value="-updated">آخر تعديل</option><option value="file_no">رقم الملف</option>
            </select>
          </Field>
          {can("companies.delete") && (
            <label className="check"><input type="checkbox" checked={f.deleted === "true"} onChange={(e) => set({ deleted: e.target.checked ? "true" : "" })} /> المحذوفة فقط</label>
          )}
        </div>
        <ErrorBox error={error} onRetry={reload} />
        {loading && !data && <Loading />}
        {data && data.items.length === 0 && <Empty>لا توجد شركات مطابقة</Empty>}
        {data && data.items.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>رقم الملف</th><th>الاسم القانوني</th><th>التصنيف الرئيسي</th><th>المدينة</th><th>الهاتف</th><th>الحالة</th></tr></thead>
              <tbody>
                {data.items.map((c) => (
                  <tr key={c.id} className="clickable" onClick={() => nav(`/companies/${c.id}`)}>
                    <td>{c.file_no ?? "—"}</td>
                    <td>
                      <Link to={`/companies/${c.id}`} onClick={(e) => e.stopPropagation()}>{c.legal_name}</Link>
                      {c.trade_name && <div className="muted">{c.trade_name}</div>}
                    </td>
                    <td>{catName(c.primary_category_id) ?? c.categories[0]?.name_ar ?? "—"}</td>
                    <td>{c.city ?? "—"}</td>
                    <td>{c.phones.map((p) => <div key={p.number_raw} className="ltr">{p.number_raw}</div>)}</td>
                    <td>
                      <Badge status={c.record_status}>{RECORD_STATUS[c.record_status] ?? c.record_status}</Badge>{" "}
                      {c.needs_human_review && <Badge status="pending_review">بحاجة إلى مراجعة بشرية</Badge>}
                      {c.deleted_at && <Badge status="rejected">محذوفة</Badge>}
                    </td>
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
