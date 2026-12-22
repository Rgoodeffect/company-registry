import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { Company, CompanyWrite } from "../api/types";
import { ErrorBox, Field, Loading, Notice, PageHeader } from "../components/ui";
import { useCategories } from "../lib/useCategories";

const TEXT_FIELDS: [keyof Company, string, string?][] = [
  ["legal_name", "الاسم القانوني"], ["trade_name", "الاسم التجاري"],
  ["name_as_source", "الاسم كما ورد في المصدر", "يُحفظ كما كُتب حرفياً دون تصحيح"],
  ["file_no", "رقم الملف الداخلي"], ["commercial_reg_no", "رقم السجل التجاري"], ["tax_no", "الرقم الضريبي"],
  ["legal_form", "الشكل القانوني"], ["activity", "النشاط"], ["city", "المدينة"], ["address", "العنوان"],
  ["email", "البريد الإلكتروني"], ["authorized_person", "المفوض بالتوقيع"],
  ["source_document", "المستند المصدر"], ["source_ref", "مرجع السطر/البند في المصدر"],
];

export interface Form { text: Record<string, string>; phones: string[]; category_ids: string[]; primary_category_id: string;
  needs_human_review: boolean; review_reasons: string; source_page: string; notes: string; historical_note: string }

export function toForm(c?: Company): Form {
  const text: Record<string, string> = {};
  for (const [k] of TEXT_FIELDS) text[k] = (c?.[k] as string | null) ?? "";
  return {
    text,
    phones: c?.phones.length ? c.phones.map((p) => p.number_raw) : [""],
    category_ids: c?.categories.map((x) => x.id) ?? [],
    primary_category_id: c?.primary_category_id ?? "",
    needs_human_review: c?.needs_human_review ?? true,
    review_reasons: (c?.review_reasons ?? []).join("\n"),
    source_page: c?.source_page ? String(c.source_page) : "",
    notes: c?.notes ?? "", historical_note: c?.historical_note ?? "",
  };
}

/** يبني جسم الطلب: النص الفارغ = null، وعند التعديل تُرسل الحقول المتغيرة فقط. */
export function buildPayload(f: Form, original?: Form): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  const put = (k: string, v: unknown, ov: unknown) => {
    if (!original || JSON.stringify(v) !== JSON.stringify(ov)) out[k] = v;
  };
  for (const [k] of TEXT_FIELDS) put(k, f.text[k].trim() || null, original ? original.text[k].trim() || null : undefined);
  for (const k of ["notes", "historical_note"] as const) put(k, f[k].trim() || null, original ? original[k].trim() || null : undefined);
  const phones = f.phones.map((p) => p.trim()).filter(Boolean);
  put("phones", phones, original?.phones.map((p) => p.trim()).filter(Boolean));
  put("category_ids", f.category_ids, original?.category_ids);
  put("primary_category_id", f.primary_category_id || null, original ? original.primary_category_id || null : undefined);
  put("needs_human_review", f.needs_human_review, original?.needs_human_review);
  const reasons = f.review_reasons.split("\n").map((x) => x.trim()).filter(Boolean);
  put("review_reasons", reasons, original?.review_reasons.split("\n").map((x) => x.trim()).filter(Boolean));
  put("source_page", f.source_page ? Number(f.source_page) : null, original ? (original.source_page ? Number(original.source_page) : null) : undefined);
  return out;
}

export function CompanyFormPage() {
  const { id } = useParams();
  const editing = Boolean(id);
  const nav = useNavigate();
  const cats = useCategories();
  const [company, setCompany] = useState<Company>();
  const [form, setForm] = useState<Form>(toForm());
  const [original, setOriginal] = useState<Form>();
  const [error, setError] = useState<ApiError>();
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!id) return;
    api<Company>(`/companies/${id}`).then((c) => {
      setCompany(c);
      setForm(toForm(c));
      setOriginal(toForm(c));
    }).catch(setError);
  }, [id]);

  const upd = (patch: Partial<Form>) => setForm((f) => ({ ...f, ...patch }));
  const toggleCat = (cid: string) => {
    const has = form.category_ids.includes(cid);
    const ids = has ? form.category_ids.filter((x) => x !== cid) : [...form.category_ids, cid];
    upd({ category_ids: ids, primary_category_id: ids.includes(form.primary_category_id) ? form.primary_category_id : ids[0] ?? "" });
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      const body = buildPayload(form, original);
      const res = editing
        ? await api<CompanyWrite>(`/companies/${id}`, { method: "PATCH", body: { ...body, version: company!.version } })
        : await api<CompanyWrite>("/companies", { body });
      nav(`/companies/${res.company.id}`, { state: { duplicateWarnings: res.duplicate_warnings, saved: true } });
    } catch (err) {
      setError(err as ApiError);
      window.scrollTo({ top: 0 });
    } finally {
      setBusy(false);
    }
  };

  if (editing && !company && !error) return <Loading />;
  const verified = company?.record_status === "verified";

  return (
    <form onSubmit={submit}>
      <PageHeader title={editing ? `تعديل: ${company?.legal_name ?? ""}` : "إضافة شركة"}
        actions={<>
          <button className="btn btn-primary" disabled={busy}>{busy ? "جارٍ الحفظ…" : "حفظ"}</button>
          <Link className="btn" to={editing ? `/companies/${id}` : "/companies"}>إلغاء</Link>
        </>} />
      <ErrorBox error={error} />
      {verified && <Notice kind="warn">بيانات هذه الشركة معتمدة. أي تعديل يعيدها إلى «بانتظار المراجعة» حتى يعتمدها مراجع البيانات من جديد.</Notice>}
      <Notice>أدخل الأسماء والأرقام كما وردت في المستندات تماماً دون تصحيح أو تخمين، والهاتف كما كُتب.</Notice>
      <div className="card">
        <h2>البيانات الأساسية</h2>
        <div className="form-grid">
          {TEXT_FIELDS.map(([k, label, hint]) => (
            <Field key={k} label={label} hint={hint} required={k === "legal_name"}>
              <input value={form.text[k]} onChange={(e) => upd({ text: { ...form.text, [k]: e.target.value } })} required={k === "legal_name"}
                minLength={k === "legal_name" ? 2 : undefined} type={k === "email" ? "email" : "text"}
                dir={["email", "file_no", "commercial_reg_no", "tax_no"].includes(k) ? "ltr" : undefined} />
            </Field>
          ))}
          <Field label="صفحة المصدر"><input type="number" min={1} value={form.source_page} onChange={(e) => upd({ source_page: e.target.value })} /></Field>
        </div>
      </div>
      <div className="card">
        <h2>الهواتف</h2>
        {form.phones.map((p, i) => (
          <div key={i} className="actions" style={{ marginBottom: ".4rem" }}>
            <input value={p} dir="ltr" aria-label={`هاتف ${i + 1}`} maxLength={40}
              onChange={(e) => upd({ phones: form.phones.map((x, j) => (j === i ? e.target.value : x)) })} />
            <button type="button" className="btn btn-sm" onClick={() => upd({ phones: form.phones.filter((_, j) => j !== i) })}>حذف</button>
          </div>
        ))}
        {form.phones.length < 10 && <button type="button" className="btn btn-sm" onClick={() => upd({ phones: [...form.phones, ""] })}>+ هاتف</button>}
      </div>
      <div className="card">
        <h2>التصنيفات</h2>
        <div className="actions">
          {cats.data?.map((c) => (
            <label key={c.id} className="check"><input type="checkbox" checked={form.category_ids.includes(c.id)} onChange={() => toggleCat(c.id)} />{c.name_ar}</label>
          ))}
        </div>
        {form.category_ids.length > 1 && (
          <Field label="التصنيف الرئيسي">
            <select value={form.primary_category_id} onChange={(e) => upd({ primary_category_id: e.target.value })}>
              {form.category_ids.map((cid) => <option key={cid} value={cid}>{cats.data?.find((c) => c.id === cid)?.name_ar}</option>)}
            </select>
          </Field>
        )}
      </div>
      <div className="card">
        <h2>المراجعة والملاحظات</h2>
        <label className="check" style={{ marginBottom: ".8rem" }}>
          <input type="checkbox" checked={form.needs_human_review} onChange={(e) => upd({ needs_human_review: e.target.checked })} /> بحاجة إلى مراجعة بشرية
        </label>
        <Field label="أسباب المراجعة" hint="سبب في كل سطر"><textarea rows={3} value={form.review_reasons} onChange={(e) => upd({ review_reasons: e.target.value })} /></Field>
        <Field label="ملاحظات"><textarea rows={3} value={form.notes} onChange={(e) => upd({ notes: e.target.value })} maxLength={5000} /></Field>
        <Field label="ملاحظة تاريخية" hint="عبارات الجرد العامة مثل «تجديد جميع المستندات» تُحفظ هنا فقط، ولا تُعتبر مستندات"><textarea rows={2} value={form.historical_note} onChange={(e) => upd({ historical_note: e.target.value })} maxLength={2000} /></Field>
      </div>
    </form>
  );
}
