import { useState } from "react";
import { api, ApiError } from "../../api/client";
import type { Category, Requirement } from "../../api/types";
import { Badge, ErrorBox, Field, Loading, Modal, PageHeader, useToast } from "../../components/ui";
import { useApi } from "../../lib/useApi";
import { useCategories, useDocumentTypes } from "../../lib/useCategories";

function CategoryDialog({ cat, onClose, onSaved }: { cat?: Category; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState({ code: cat?.code ?? "", name_ar: cat?.name_ar ?? "", description_ar: cat?.description_ar ?? "", sort_order: String(cat?.sort_order ?? 100), is_active: cat?.is_active ?? true });
  const [error, setError] = useState<ApiError>();
  const save = async () => {
    try {
      const body = { name_ar: f.name_ar, description_ar: f.description_ar || null, sort_order: Number(f.sort_order) };
      if (cat) await api(`/categories/${cat.id}`, { method: "PATCH", body: { ...body, is_active: f.is_active } });
      else await api("/categories", { body: { ...body, code: f.code } });
      onSaved();
      onClose();
    } catch (e) {
      setError(e as ApiError);
    }
  };
  return (
    <Modal title={cat ? `تعديل: ${cat.name_ar}` : "إضافة تصنيف"} onClose={onClose} footer={<>
      <button className="btn btn-primary" onClick={save}>حفظ</button><button className="btn" onClick={onClose}>إلغاء</button>
    </>}>
      {!cat && <Field label="الرمز" hint="حروف لاتينية صغيرة وأرقام و _" required><input dir="ltr" value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} /></Field>}
      <Field label="الاسم" required><input value={f.name_ar} onChange={(e) => setF({ ...f, name_ar: e.target.value })} /></Field>
      <Field label="الوصف"><input value={f.description_ar} onChange={(e) => setF({ ...f, description_ar: e.target.value })} /></Field>
      <Field label="الترتيب"><input type="number" value={f.sort_order} onChange={(e) => setF({ ...f, sort_order: e.target.value })} /></Field>
      {cat && <label className="check"><input type="checkbox" checked={f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> فعّال</label>}
      <ErrorBox error={error} />
    </Modal>
  );
}

function RequirementsDialog({ cat, onClose }: { cat: Category; onClose: () => void }) {
  const toast = useToast();
  const types = useDocumentTypes();
  const current = useApi(() => api<Requirement[]>(`/categories/${cat.id}/requirements`), [cat.id]);
  const [sel, setSel] = useState<Record<string, "" | "mandatory" | "optional"> | null>(null);
  const [error, setError] = useState<ApiError>();
  const state = sel ?? Object.fromEntries((current.data ?? []).map((r) => [r.document_type.id, r.is_mandatory ? "mandatory" : "optional"]));
  const save = async () => {
    try {
      const body = Object.entries(state).filter(([, v]) => v).map(([id, v]) => ({ document_type_id: id, is_mandatory: v === "mandatory" }));
      await api(`/categories/${cat.id}/requirements`, { method: "PUT", body });
      toast("حُفظت المتطلبات");
      onClose();
    } catch (e) {
      setError(e as ApiError);
    }
  };
  return (
    <Modal title={`المستندات المطلوبة لتصنيف «${cat.name_ar}»`} onClose={onClose} wide footer={<>
      <button className="btn btn-primary" onClick={save}>حفظ</button><button className="btn" onClick={onClose}>إلغاء</button>
    </>}>
      <p className="muted">قرار إداري. الطلبات الجديدة تأخذ قائمة التحقق من هذه المتطلبات.</p>
      {(!types.data || !current.data) ? <Loading /> : (
        <table className="table">
          <thead><tr><th>نوع المستند</th><th>المتطلب</th></tr></thead>
          <tbody>
            {types.data.filter((t) => t.is_active).map((t) => (
              <tr key={t.id}>
                <td>{t.name_ar}</td>
                <td>
                  <select value={state[t.id] ?? ""} onChange={(e) => setSel({ ...state, [t.id]: e.target.value as "" | "mandatory" | "optional" })} aria-label={t.name_ar}>
                    <option value="">غير مطلوب</option><option value="mandatory">إلزامي</option><option value="optional">اختياري</option>
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <ErrorBox error={error ?? current.error} />
    </Modal>
  );
}

export function CategoriesPage() {
  const toast = useToast();
  const { data, error, loading, reload } = useCategories(true);
  const [dialog, setDialog] = useState<{ kind: "edit" | "new" | "req"; cat?: Category } | null>(null);
  return (
    <>
      <PageHeader title="التصنيفات والمستندات المطلوبة" sub="التصنيفات الأولية من عناوين أوراق الجرد؛ اعتمادها النهائي قرار إداري."
        actions={<button className="btn btn-primary" onClick={() => setDialog({ kind: "new" })}>+ تصنيف</button>} />
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Loading />}
      {data && (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>التصنيف</th><th>الرمز</th><th>المصدر</th><th>عدد الشركات</th><th>الحالة</th><th></th></tr></thead>
            <tbody>
              {data.map((c) => (
                <tr key={c.id}>
                  <td><strong>{c.name_ar}</strong>{c.description_ar && <div className="muted">{c.description_ar}</div>}</td>
                  <td className="mono">{c.code}</td>
                  <td>{c.origin === "inventory" ? "الجرد" : c.origin === "prompt" ? "المتطلبات" : "الإدارة"}</td>
                  <td className="num">{c.companies_count ?? 0}</td>
                  <td><Badge status={c.is_active ? "valid" : "rejected"}>{c.is_active ? "فعّال" : "معطّل"}</Badge></td>
                  <td className="actions">
                    <button className="btn btn-sm" onClick={() => setDialog({ kind: "req", cat: c })}>المستندات المطلوبة</button>
                    <button className="btn btn-sm" onClick={() => setDialog({ kind: "edit", cat: c })}>تعديل</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(dialog?.kind === "new" || dialog?.kind === "edit") && <CategoryDialog cat={dialog.cat} onClose={() => setDialog(null)} onSaved={() => { toast("حُفظ التصنيف"); void reload(); }} />}
      {dialog?.kind === "req" && dialog.cat && <RequirementsDialog cat={dialog.cat} onClose={() => setDialog(null)} />}
    </>
  );
}
