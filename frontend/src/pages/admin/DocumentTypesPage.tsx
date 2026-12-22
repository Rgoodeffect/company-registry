import { useState } from "react";
import { api, ApiError } from "../../api/client";
import type { DocumentType } from "../../api/types";
import { Badge, ErrorBox, Field, Loading, Modal, PageHeader, useToast } from "../../components/ui";
import { useDocumentTypes } from "../../lib/useCategories";

const MIMES: [string, string][] = [["application/pdf", "PDF"], ["image/jpeg", "JPEG"], ["image/png", "PNG"]];

function TypeDialog({ t, onClose, onSaved }: { t?: DocumentType; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState({
    code: t?.code ?? "", name_ar: t?.name_ar ?? "", description_ar: t?.description_ar ?? "", has_expiry: t?.has_expiry ?? true,
    has_number: t?.has_number ?? true, allowed_mime: t?.allowed_mime ?? ["application/pdf"], max_size_mb: t?.max_size_mb ? String(t.max_size_mb) : "",
    sort_order: String(t?.sort_order ?? 100), is_active: t?.is_active ?? true,
  });
  const [error, setError] = useState<ApiError>();
  const save = async () => {
    try {
      const body = { name_ar: f.name_ar, description_ar: f.description_ar || null, has_expiry: f.has_expiry, has_number: f.has_number,
        allowed_mime: f.allowed_mime, max_size_mb: f.max_size_mb ? Number(f.max_size_mb) : null, sort_order: Number(f.sort_order) };
      if (t) await api(`/document-types/${t.id}`, { method: "PATCH", body: { ...body, is_active: f.is_active } });
      else await api("/document-types", { body: { ...body, code: f.code } });
      onSaved();
      onClose();
    } catch (e) {
      setError(e as ApiError);
    }
  };
  return (
    <Modal title={t ? `تعديل: ${t.name_ar}` : "إضافة نوع مستند"} onClose={onClose} footer={<>
      <button className="btn btn-primary" onClick={save}>حفظ</button><button className="btn" onClick={onClose}>إلغاء</button>
    </>}>
      {!t && <Field label="الرمز" required hint="حروف لاتينية صغيرة وأرقام و _"><input dir="ltr" value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} /></Field>}
      <Field label="الاسم" required><input value={f.name_ar} onChange={(e) => setF({ ...f, name_ar: e.target.value })} /></Field>
      <Field label="الوصف"><input value={f.description_ar} onChange={(e) => setF({ ...f, description_ar: e.target.value })} /></Field>
      <div className="actions" style={{ marginBottom: ".8rem" }}>
        <label className="check"><input type="checkbox" checked={f.has_expiry} onChange={(e) => setF({ ...f, has_expiry: e.target.checked })} /> له تاريخ انتهاء</label>
        <label className="check"><input type="checkbox" checked={f.has_number} onChange={(e) => setF({ ...f, has_number: e.target.checked })} /> له رقم</label>
      </div>
      <Field label="أنواع الملفات المسموحة">
        <div className="actions">
          {MIMES.map(([m, l]) => (
            <label key={m} className="check"><input type="checkbox" checked={f.allowed_mime.includes(m)} onChange={(e) => setF({ ...f, allowed_mime: e.target.checked ? [...f.allowed_mime, m] : f.allowed_mime.filter((x) => x !== m) })} />{l}</label>
          ))}
        </div>
      </Field>
      <Field label="الحد الأقصى للحجم (م.ب)" hint="فارغ = الحد العام"><input type="number" min={1} value={f.max_size_mb} onChange={(e) => setF({ ...f, max_size_mb: e.target.value })} /></Field>
      <Field label="الترتيب"><input type="number" value={f.sort_order} onChange={(e) => setF({ ...f, sort_order: e.target.value })} /></Field>
      {t && <label className="check"><input type="checkbox" checked={f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> فعّال</label>}
      <ErrorBox error={error} />
    </Modal>
  );
}

export function DocumentTypesPage() {
  const toast = useToast();
  const { data, error, loading, reload } = useDocumentTypes();
  const [dialog, setDialog] = useState<{ t?: DocumentType } | null>(null);
  return (
    <>
      <PageHeader title="أنواع المستندات" sub="الأنواع الأولية فقط ما ذُكر صراحة في الجرد؛ تسمية بقية الأنواع قرار إداري."
        actions={<button className="btn btn-primary" onClick={() => setDialog({})}>+ نوع مستند</button>} />
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Loading />}
      {data && (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>النوع</th><th>الرمز</th><th>انتهاء</th><th>رقم</th><th>الملفات</th><th>الحالة</th><th></th></tr></thead>
            <tbody>
              {data.map((t) => (
                <tr key={t.id}>
                  <td><strong>{t.name_ar}</strong>{t.description_ar && <div className="muted">{t.description_ar}</div>}</td>
                  <td className="mono">{t.code}</td>
                  <td>{t.has_expiry ? "نعم" : "لا"}</td><td>{t.has_number ? "نعم" : "لا"}</td>
                  <td>{t.allowed_mime.map((m) => MIMES.find(([x]) => x === m)?.[1] ?? m).join("، ")}{t.max_size_mb && ` (حتى ${t.max_size_mb} م.ب)`}</td>
                  <td><Badge status={t.is_active ? "valid" : "rejected"}>{t.is_active ? "فعّال" : "معطّل"}</Badge></td>
                  <td><button className="btn btn-sm" onClick={() => setDialog({ t })}>تعديل</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {dialog && <TypeDialog t={dialog.t} onClose={() => setDialog(null)} onSaved={() => { toast("حُفظ النوع"); void reload(); }} />}
    </>
  );
}
