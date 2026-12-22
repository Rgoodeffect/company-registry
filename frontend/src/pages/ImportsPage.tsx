import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { ImportBatchT, ImportRowT, Page } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge, Empty, ErrorBox, Field, KV, Loading, PageHeader, Pagination } from "../components/ui";
import { fmtDateTime } from "../lib/format";
import { IMPORT_OUTCOME, outcomeTone, RECORD_STATUS } from "../lib/labels";
import { useApi } from "../lib/useApi";
import { useParamsState } from "../lib/useParamsState";

export function OutcomeBadge({ outcome }: { outcome: string }) {
  return <span className={`badge badge-${outcomeTone(outcome)}`}>{IMPORT_OUTCOME[outcome] ?? outcome}</span>;
}

export function CountsRow({ counts }: { counts: ImportBatchT["counts"] }) {
  const items: [string, number | undefined, string][] = [
    ["أسطر الملف", counts.total, ""], ["تُنشأ منها شركات", counts.imported, "imported"],
    ["مشطوبة في الأصل", counts.skipped_struck, "skipped_struck"],
    ["قائمة غير المسجلة (بانتظار قرار)", counts.skipped_unregistered, "skipped_unregistered"],
    ["مستوردة سابقاً", counts.skipped_already_imported, "skipped_already_imported"], ["أخطاء", counts.error, "error"],
  ];
  if (counts.duplicate_candidates !== undefined) items.push(["اشتباهات تكرار سُجّلت", counts.duplicate_candidates, ""]);
  if (counts.with_category !== undefined) items.push(["بتصنيف معتمد", counts.with_category, ""]);
  return (
    <div className="grid grid-4" style={{ marginBottom: "1rem" }}>
      {items.map(([label, n, o]) => (
        <div key={label} className="stat"><div className="num" style={o === "error" && n ? { color: "var(--bad)" } : undefined}>{n ?? 0}</div><div className="lbl">{label}</div></div>
      ))}
    </div>
  );
}

export function ImportsPage() {
  const { can } = useAuth();
  const { data, error, loading, reload } = useApi(() => api<ImportBatchT[]>("/imports"), []);
  return (
    <>
      <PageHeader title="الاستيراد من الجرد" sub="كل سطر من الجرد يصبح شركة «بانتظار المراجعة» يطابقها موظف مخوّل مع الأصل الورقي ثم يعتمدها."
        actions={can("imports.run") && can("companies.create") && <Link className="btn btn-primary" to="/imports/new">استيراد جديد</Link>} />
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Loading />}
      {data && data.length === 0 && <Empty>لم يُستورد شيء بعد.</Empty>}
      {data && data.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>الوقت</th><th>الملف</th><th>المصدر</th><th>شركات</th><th>تُركت</th><th>اشتباهات</th><th>بواسطة</th></tr></thead>
            <tbody>
              {data.map((b) => (
                <tr key={b.id}>
                  <td><Link to={`/imports/${b.id}`}>{fmtDateTime(b.created_at)}</Link></td>
                  <td className="ltr">{b.file_name}{b.review_file_name && <div className="muted">+ {b.review_file_name}</div>}</td>
                  <td>{b.source_document}</td>
                  <td className="num">{b.counts.imported}</td>
                  <td className="num">{b.counts.total - b.counts.imported}</td>
                  <td className="num">{b.counts.duplicate_candidates ?? 0}</td>
                  <td>{b.created_by_name}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

const KEYS = ["outcome", "q", "queue"] as const;
const PAGE_SIZE = 50;

export function ImportBatchPage() {
  const { id = "" } = useParams();
  const batch = useApi(() => api<ImportBatchT>(`/imports/${id}`), [id]);
  const { values: f, set, page } = useParamsState(KEYS);
  const rows = useApi(() => api<Page<ImportRowT>>(`/imports/${id}/rows`, { query: { ...f, page, page_size: PAGE_SIZE } }),
    [id, JSON.stringify(f), page]);
  const b = batch.data;
  if (batch.loading && !b) return <Loading />;
  if (batch.error && !b) return <ErrorBox error={batch.error} onRetry={batch.reload} />;
  if (!b) return null;
  const mapping = Object.keys(b.options.category_mapping ?? {});
  return (
    <>
      <PageHeader title="دفعة استيراد" sub={<>{b.source_document} · {fmtDateTime(b.created_at)} · {b.created_by_name}</>} />
      <CountsRow counts={b.counts} />
      <div className="card">
        <KV rows={[
          ["ملف الجرد", <span className="ltr">{b.file_name}</span>],
          ["بصمة الملف (SHA-256)", <span className="mono" style={{ fontSize: ".72rem" }}>{b.file_sha256}</span>],
          ["ورقة المطابقة", b.review_file_name],
          ["ربط عناوين الأوراق بالتصنيفات", mapping.length ? `${mapping.join("، ")} — ${b.options.mapping_reason}` : "لا ربط (التصنيف يبقى للمراجعة)"],
          ["قائمة «غير المسجلة لدينا»", b.options.include_unregistered ? `استُوردت — ${b.options.unregistered_reason}` : "لم تُستورد (بانتظار قرار إداري)"],
          ["ملاحظة", b.note],
        ]} />
      </div>
      <div className="card">
        <div className="card-head"><h2>أسطر الدفعة</h2></div>
        <div className="filters">
          <Field label="بحث"><input type="search" value={f.q} onChange={(e) => set({ q: e.target.value })} placeholder="الاسم كما ورد أو المعرف" /></Field>
          <Field label="النتيجة">
            <select value={f.outcome} onChange={(e) => set({ outcome: e.target.value })}>
              <option value="">الكل</option>
              {Object.entries(IMPORT_OUTCOME).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Field>
          <label className="check"><input type="checkbox" checked={f.queue === "true"} onChange={(e) => set({ queue: e.target.checked ? "true" : "" })} /> طابور المراجعة (لم تُعتمد بعد)</label>
        </div>
        <ErrorBox error={rows.error} onRetry={rows.reload} />
        {rows.loading && !rows.data && <Loading />}
        {rows.data && rows.data.items.length === 0 && <Empty>لا أسطر مطابقة</Empty>}
        {rows.data && rows.data.items.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>المعرف</th><th>الصفحة</th><th>الاسم كما ورد</th><th>عنوان الورقة</th><th>النتيجة</th><th>الشركة</th></tr></thead>
              <tbody>
                {rows.data.items.map((r) => (
                  <tr key={r.id}>
                    <td className="mono">{r.key}</td>
                    <td className="num">{r.source_page ?? "—"}</td>
                    <td>{r.name_as_source ?? "—"}{r.list_type === "unregistered" && <div className="muted">{r.list_type_ar}</div>}</td>
                    <td>{r.sheet_heading ?? "—"}</td>
                    <td><OutcomeBadge outcome={r.outcome} />{r.message && <div className="muted">{r.message}</div>}</td>
                    <td>
                      {r.company_id && r.company ? (
                        <>
                          <Link to={`/companies/${r.company_id}`}>{r.company.legal_name}</Link>{" "}
                          {r.company.deleted ? <Badge status="rejected">محذوفة</Badge> : <Badge status={r.company.record_status}>{RECORD_STATUS[r.company.record_status]}</Badge>}
                          {r.company.open_duplicates > 0 && <> <Link to={`/companies/${r.company_id}?tab=duplicates`}><Badge status="open">{r.company.open_duplicates} اشتباه تكرار</Badge></Link></>}
                        </>
                      ) : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {rows.data && <Pagination page={page} pageSize={PAGE_SIZE} total={rows.data.total} onPage={(p) => set({ page: String(p) })} />}
      </div>
    </>
  );
}
