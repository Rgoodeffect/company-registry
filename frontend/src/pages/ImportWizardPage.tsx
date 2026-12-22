import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { ImportBatchT, ImportPreview } from "../api/types";
import { Empty, ErrorBox, Field, Notice, PageHeader, useToast } from "../components/ui";
import { IMPORT_OUTCOME } from "../lib/labels";
import { useCategories } from "../lib/useCategories";
import { CountsRow, OutcomeBadge } from "./ImportsPage";

const MIN_REASON = 10;

export function ImportWizardPage() {
  const nav = useNavigate();
  const toast = useToast();
  const cats = useCategories();
  const [staging, setStaging] = useState<File | null>(null);
  const [review, setReview] = useState<File | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [mappingReason, setMappingReason] = useState("");
  const [includeUnregistered, setIncludeUnregistered] = useState(false);
  const [unregisteredReason, setUnregisteredReason] = useState("");
  const [note, setNote] = useState("");
  const [preview, setPreview] = useState<ImportPreview>();
  const [stale, setStale] = useState(false);
  const [error, setError] = useState<ApiError>();
  const [busy, setBusy] = useState<"preview" | "run" | null>(null);
  const [filter, setFilter] = useState("");

  const activeCats = cats.data?.filter((c) => c.is_active) ?? [];
  const chosen = Object.fromEntries(Object.entries(mapping).filter(([, v]) => v));
  const mapped = Object.keys(chosen).length > 0;
  const reasonsOk = (!mapped || mappingReason.trim().length >= MIN_REASON)
    && (!includeUnregistered || unregisteredReason.trim().length >= MIN_REASON);
  const changed = () => setStale(true);

  const form = () => {
    const f = new FormData();
    f.append("staging", staging!);
    if (review) f.append("review_sheet", review);
    f.append("options", JSON.stringify({
      category_mapping: chosen, mapping_reason: mapped ? mappingReason.trim() : null,
      include_unregistered: includeUnregistered, unregistered_reason: includeUnregistered ? unregisteredReason.trim() : null,
      note: note.trim() || null,
    }));
    return f;
  };
  const runPreview = async () => {
    setBusy("preview");
    setError(undefined);
    try {
      setPreview(await api<ImportPreview>("/imports/preview", { form: form() }));
      setStale(false);
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(null);
    }
  };
  const runImport = async () => {
    if (!preview) return;
    setBusy("run");
    setError(undefined);
    try {
      const f = form();
      f.append("expected_sha256", preview.file_sha256);
      const b = await api<ImportBatchT>("/imports", { form: f });
      toast(`استُوردت ${b.counts.imported} شركة بانتظار المراجعة`);
      nav(`/imports/${b.id}`);
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(null);
    }
  };
  const applySuggestions = () => {
    if (!preview) return;
    const next = { ...mapping };
    for (const h of preview.headings) if (h.suggested_category_id && !next[h.heading]) next[h.heading] = h.suggested_category_id;
    setMapping(next);
    changed();
  };
  const rows = useMemo(() => preview?.rows.filter((r) => !filter || r.outcome === filter) ?? [], [preview, filter]);
  const unregisteredCount = preview?.headings.filter((h) => h.list_type === "unregistered").reduce((a, h) => a + h.count, 0) ?? 0;
  const registeredHeadings = preview?.headings.filter((h) => h.list_type === "registered_inventory") ?? [];

  return (
    <>
      <PageHeader title="استيراد جديد من الجرد" sub={<><Link to="/imports">الاستيراد</Link> · المعاينة لا تكتب شيئاً؛ التنفيذ يحدث بعد مراجعتها فقط.</>} />
      <div className="card">
        <h2>1. الملفات</h2>
        <div className="form-grid">
          <Field label="ملف الجرد (inventory_staging.json)" required hint="يولّده tools/inventory/analyze_transcription.py من التفريغ المرجعي">
            <input type="file" accept=".json,application/json" onChange={(e) => { setStaging(e.target.files?.[0] ?? null); setPreview(undefined); }} />
          </Field>
          <Field label="ورقة المطابقة (اختيارية)" hint="inventory_review_sheet.csv بعد أن يملأ الموظف أعمدة المطابقة، محفوظة بصيغة CSV UTF-8">
            <input type="file" accept=".csv,text/csv" onChange={(e) => { setReview(e.target.files?.[0] ?? null); changed(); }} />
          </Field>
        </div>
        <button className="btn btn-primary" disabled={!staging || !!busy || !reasonsOk} onClick={runPreview}>{busy === "preview" ? "جارٍ…" : preview ? "إعادة المعاينة" : "معاينة"}</button>
      </div>

      {preview && (
        <>
          <div className="card">
            <h2>2. قرارات الإدارة</h2>
            <Notice>
              عناوين الأوراق لا تصير تصنيفات تلقائياً. اربط ما اعتمدته الإدارة فقط، واذكر مرجع القرار. ما لا يُربط يُستورد بلا تصنيف
              ويُعلَّم للمراجعة. ولا يُختار تصنيف لسطر بعينه هنا؛ ذلك عمود «التصنيف المعتمد» في ورقة المطابقة.
            </Notice>
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>عنوان الورقة كما ورد</th><th>الصفحات</th><th>الأسطر</th><th>المقترح في تقرير الجرد</th><th>التصنيف المعتمد</th></tr></thead>
                <tbody>
                  {registeredHeadings.map((h) => (
                    <tr key={h.heading}>
                      <td>{h.heading || "—"}</td>
                      <td>{h.pages.join("، ")}</td>
                      <td className="num">{h.count}</td>
                      <td>{h.suggested_category ?? <span className="muted">لا اقتراح</span>}</td>
                      <td>
                        <select aria-label={`تصنيف ${h.heading}`} value={mapping[h.heading] ?? ""} onChange={(e) => { setMapping({ ...mapping, [h.heading]: e.target.value }); changed(); }}>
                          <option value="">— بلا تصنيف (للمراجعة) —</option>
                          {activeCats.map((c) => <option key={c.id} value={c.id}>{c.name_ar}</option>)}
                        </select>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="actions" style={{ margin: ".6rem 0" }}>
              <button className="btn btn-sm" onClick={applySuggestions}>ملء المقترحات للمراجعة</button>
              {mapped && <button className="btn btn-sm" onClick={() => { setMapping({}); changed(); }}>مسح الربط</button>}
            </div>
            {mapped && (
              <Field label="مرجع قرار اعتماد التصنيفات" required hint="رقم القرار أو المراسلة (10 أحرف على الأقل). يُحفظ مع الدفعة وفي سجل التدقيق.">
                <input value={mappingReason} onChange={(e) => { setMappingReason(e.target.value); changed(); }} maxLength={1000} />
              </Field>
            )}
            <hr />
            <label className="check">
              <input type="checkbox" checked={includeUnregistered} onChange={(e) => { setIncludeUnregistered(e.target.checked); changed(); }} />
              استيراد قائمة «شركات الغير مسجلة لدينا» ({unregisteredCount} سطراً)
            </label>
            <p className="muted" style={{ margin: ".3rem 0 .6rem" }}>قائمة مختلفة النوع: عمودها الأوسط هو النشاط. لا تُستورد إلا بقرار إداري (تقرير الجرد §8 بند 1).</p>
            {includeUnregistered && (
              <Field label="مرجع قرار استيراد قائمة غير المسجلين" required>
                <input value={unregisteredReason} onChange={(e) => { setUnregisteredReason(e.target.value); changed(); }} maxLength={1000} />
              </Field>
            )}
            <Field label="ملاحظة على الدفعة"><input value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} /></Field>
          </div>

          <div className="card">
            <h2>3. النتيجة المتوقعة</h2>
            {stale && <Notice kind="warn">غيّرت الخيارات بعد المعاينة. أعد المعاينة قبل التنفيذ.</Notice>}
            <CountsRow counts={preview.counts} />
            <div className="filters">
              <select aria-label="تصفية حسب النتيجة" value={filter} onChange={(e) => setFilter(e.target.value)}>
                <option value="">كل الأسطر ({preview.rows.length})</option>
                {Object.entries(IMPORT_OUTCOME).map(([k, v]) => <option key={k} value={k}>{v} ({preview.counts[k as keyof typeof preview.counts] ?? 0})</option>)}
              </select>
            </div>
            {rows.length === 0 ? <Empty /> : (
              <div className="table-wrap" style={{ maxHeight: "28rem", overflow: "auto" }}>
                <table className="table">
                  <thead><tr><th>المعرف</th><th>ص</th><th>الاسم كما ورد</th><th>الهاتف</th><th>الملاحظة التاريخية</th><th>النتيجة</th><th>أسباب المراجعة</th></tr></thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={r.position}>
                        <td className="mono">{r.key}</td>
                        <td className="num">{r.source_page ?? "—"}</td>
                        <td>{r.name_as_source ?? "—"}{r.legal_name && r.legal_name !== r.name_as_source && <div className="muted">بعد المطابقة: {r.legal_name}</div>}</td>
                        <td className="ltr">{r.phones.join("، ") || "—"}</td>
                        <td>{r.historical_note ?? "—"}</td>
                        <td><OutcomeBadge outcome={r.outcome} />{r.message && <div className="muted">{r.message}</div>}</td>
                        <td>{r.review_reasons.length ? <ul style={{ margin: 0, paddingInlineStart: "1rem" }}>{r.review_reasons.map((x, i) => <li key={i}>{x}</li>)}</ul> : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <ErrorBox error={error} />
            <div className="actions" style={{ marginTop: "1rem" }}>
              <button className="btn btn-primary" disabled={stale || !!busy || !reasonsOk || preview.counts.imported === 0} onClick={runImport}>
                {busy === "run" ? "جارٍ الاستيراد…" : `تنفيذ: إنشاء ${preview.counts.imported} شركة بانتظار المراجعة`}
              </button>
              <span className="muted">التنفيذ كله أو لا شيء، ولا يُستورد السطر الواحد مرتين.</span>
            </div>
          </div>
        </>
      )}
      {!preview && <ErrorBox error={error} />}
    </>
  );
}
