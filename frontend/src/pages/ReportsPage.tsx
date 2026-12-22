import { useEffect, useState } from "react";
import { api, ApiError, download } from "../api/client";
import type { JsonSchemaProp, ReportDef, ReportPreview } from "../api/types";
import { Empty, ErrorBox, Field, Loading, PageHeader, useToast } from "../components/ui";
import { fmtDate, fmtDateTime } from "../lib/format";
import { CERT_STATUS, DOC_STATUS, RECORD_STATUS, REQUEST_STATUS, REQUEST_TYPE } from "../lib/labels";
import { useApi } from "../lib/useApi";
import { useCategories, useDocumentTypes } from "../lib/useCategories";

type Kind = "enum" | "bool" | "int" | "date" | "uuid" | "text";
function kindOf(s: JsonSchemaProp): { kind: Kind; options?: string[] } {
  const parts = s.anyOf ? s.anyOf.filter((x) => x.type !== "null") : [s];
  const p = parts[0] ?? {};
  if (p.enum) return { kind: "enum", options: p.enum };
  if (p.type === "boolean") return { kind: "bool" };
  if (p.type === "integer") return { kind: "int" };
  if (p.format === "date") return { kind: "date" };
  if (p.format === "uuid") return { kind: "uuid" };
  return { kind: "text" };
}

const ENUM_LABELS: Record<string, Record<string, string>> = {
  "documents.status": DOC_STATUS, "certificates.status": CERT_STATUS, "requests.status": REQUEST_STATUS,
  record_status: RECORD_STATUS, request_type: REQUEST_TYPE,
  kind: { all: "المستندات والشهادات", documents: "المستندات", certificates: "الشهادات" },
};

function cell(v: unknown, type: string): string {
  if (v === null || v === undefined || v === "") return "—";
  if (type === "bool") return v ? "نعم" : "لا";
  if (type === "date") return fmtDate(String(v));
  if (type === "datetime") return fmtDateTime(String(v));
  return String(v);
}

export function ReportsPage() {
  const toast = useToast();
  const defs = useApi(() => api<ReportDef[]>("/reports"), []);
  const cats = useCategories();
  const types = useDocumentTypes();
  const [name, setName] = useState("");
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<ReportPreview>();
  const [error, setError] = useState<ApiError>();
  const [busy, setBusy] = useState<string | null>(null);
  const def = defs.data?.find((d) => d.name === name);

  useEffect(() => {
    if (!name && defs.data?.length) setName(defs.data[0].name);
  }, [defs.data, name]);
  useEffect(() => {
    setFilters({});
    setPreview(undefined);
  }, [name]);

  const query = () => Object.fromEntries(Object.entries(filters).filter(([, v]) => v !== ""));
  const run = async () => {
    setBusy("json");
    setError(undefined);
    try {
      setPreview(await api<ReportPreview>(`/reports/${name}`, { query: query() }));
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(null);
    }
  };
  const exportAs = async (format: "csv" | "xlsx" | "pdf") => {
    setBusy(format);
    setError(undefined);
    try {
      await download(`/reports/${name}`, { ...query(), format });
      toast("تم تنزيل التقرير");
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(null);
    }
  };

  const input = (f: ReportDef["filters"][number]) => {
    const { kind, options } = kindOf(f.schema);
    const v = filters[f.name] ?? "";
    const set = (x: string) => setFilters({ ...filters, [f.name]: x });
    if (f.name === "company_id") return null;
    let control;
    if (kind === "enum") {
      const labels = ENUM_LABELS[`${name}.${f.name}`] ?? ENUM_LABELS[f.name] ?? {};
      control = (
        <select value={v} onChange={(e) => set(e.target.value)}>
          <option value="">{f.schema.default ? `(الافتراضي: ${labels[String(f.schema.default)] ?? f.schema.default})` : "الكل"}</option>
          {options!.map((o) => <option key={o} value={o}>{labels[o] ?? o}</option>)}
        </select>
      );
    } else if (kind === "bool") {
      control = (
        <select value={v} onChange={(e) => set(e.target.value)}>
          <option value="">{f.schema.default === true ? "(الافتراضي: نعم)" : f.schema.default === false ? "(الافتراضي: لا)" : "الكل"}</option>
          <option value="true">نعم</option><option value="false">لا</option>
        </select>
      );
    } else if (kind === "uuid") {
      const list = f.name === "category_id" ? cats.data?.map((c) => [c.id, c.name_ar]) : types.data?.map((t) => [t.id, t.name_ar]);
      control = (
        <select value={v} onChange={(e) => set(e.target.value)}>
          <option value="">الكل</option>
          {list?.map(([id, n]) => <option key={id} value={id}>{n}</option>)}
        </select>
      );
    } else {
      control = <input type={kind === "int" ? "number" : kind === "date" ? "date" : "text"} value={v} onChange={(e) => set(e.target.value)} min={kind === "int" ? 0 : undefined} />;
    }
    return <Field key={f.name} label={f.label}>{control}</Field>;
  };

  return (
    <>
      <PageHeader title="التقارير" sub="معاينة أول 200 سجل، والتصدير الكامل بصيغة CSV أو Excel أو PDF. كل تصدير يُسجَّل في سجل التدقيق." />
      <ErrorBox error={defs.error} />
      {defs.loading && <Loading />}
      {defs.data && (
        <div className="card">
          <div className="filters">
            <Field label="التقرير">
              <select value={name} onChange={(e) => setName(e.target.value)}>
                {defs.data.map((d) => <option key={d.name} value={d.name}>{d.title}</option>)}
              </select>
            </Field>
            {def?.filters.map(input)}
          </div>
          {def?.description && <p className="muted">{def.description}</p>}
          <div className="actions">
            <button className="btn btn-primary" disabled={!!busy} onClick={run}>{busy === "json" ? "جارٍ…" : "معاينة"}</button>
            {def?.can_export && (["csv", "xlsx", "pdf"] as const).map((f) => (
              <button key={f} className="btn" disabled={!!busy} onClick={() => void exportAs(f)}>
                {busy === f ? "جارٍ التصدير…" : { csv: "تصدير CSV", xlsx: "تصدير Excel", pdf: "تصدير PDF" }[f]}
              </button>
            ))}
            {def && !def.can_export && <span className="muted">لا تملك صلاحية التصدير.</span>}
          </div>
          <ErrorBox error={error} />
        </div>
      )}
      {preview && (
        <div className="card">
          <div className="card-head">
            <h2>{preview.title}</h2>
            <span className="muted">{preview.total} سجل{preview.truncated && " — تُعرض أول 200 فقط، والتصدير يشمل الكل"} · بتاريخ {fmtDate(preview.today)}</span>
          </div>
          {preview.rows.length === 0 ? <Empty /> : (
            <div className="table-wrap">
              <table className="table">
                <thead><tr>{preview.columns.map((c) => <th key={c.key}>{c.header}</th>)}</tr></thead>
                <tbody>
                  {preview.rows.map((r, i) => (
                    <tr key={i}>{preview.columns.map((c) => <td key={c.key} className={c.type === "int" ? "num" : undefined}>{cell(r[c.key], c.type)}</td>)}</tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </>
  );
}
