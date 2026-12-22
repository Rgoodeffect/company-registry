import { useState, type FormEvent } from "react";
import { api, ApiError } from "../api/client";
import type { CompanyDocuments, Doc, DocumentType } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { daysLabel, fmtDate, fmtDateTime, fmtSize } from "../lib/format";
import { SCAN_STATUS } from "../lib/labels";
import { useApi } from "../lib/useApi";
import { useDocumentTypes } from "../lib/useCategories";
import { Badge, Empty, ErrorBox, Field, KV, Loading, Modal, ReasonDialog, useToast } from "./ui";

interface Meta { doc_no: string; issuer: string; issue_date: string; expiry_date: string; notes: string }
const emptyMeta: Meta = { doc_no: "", issuer: "", issue_date: "", expiry_date: "", notes: "" };

function MetaFields({ meta, set, type }: { meta: Meta; set: (m: Meta) => void; type?: DocumentType }) {
  return (
    <div className="form-grid">
      {(type?.has_number ?? true) && <Field label="رقم المستند"><input value={meta.doc_no} onChange={(e) => set({ ...meta, doc_no: e.target.value })} maxLength={100} /></Field>}
      <Field label="جهة الإصدار"><input value={meta.issuer} onChange={(e) => set({ ...meta, issuer: e.target.value })} maxLength={200} /></Field>
      <Field label="تاريخ الإصدار"><input type="date" value={meta.issue_date} onChange={(e) => set({ ...meta, issue_date: e.target.value })} /></Field>
      {(type?.has_expiry ?? true) && <Field label="تاريخ الانتهاء" hint="كما هو مكتوب في المستند"><input type="date" value={meta.expiry_date} onChange={(e) => set({ ...meta, expiry_date: e.target.value })} /></Field>}
      <Field label="ملاحظات"><input value={meta.notes} onChange={(e) => set({ ...meta, notes: e.target.value })} maxLength={2000} /></Field>
    </div>
  );
}

function UploadDialog({ companyId, types, presetType, onDone, onClose }: { companyId: string; types: DocumentType[]; presetType?: string; onDone: () => void; onClose: () => void }) {
  const [typeId, setTypeId] = useState(presetType ?? "");
  const [meta, setMeta] = useState<Meta>(emptyMeta);
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError>();
  const type = types.find((t) => t.id === typeId);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const form = new FormData();
    form.append("document_type_id", typeId);
    for (const [k, v] of Object.entries(meta)) if (v) form.append(k, v);
    if (file) form.append("file", file);
    setBusy(true);
    setError(undefined);
    try {
      await api(`/companies/${companyId}/documents`, { form });
      onDone();
      onClose();
    } catch (err) {
      setError(err as ApiError);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title="إضافة مستند" onClose={onClose} wide footer={<>
      <button className="btn btn-primary" form="upload-doc" disabled={busy || !typeId}>{busy ? "جارٍ الرفع والفحص…" : "رفع"}</button>
      <button className="btn" onClick={onClose}>إلغاء</button>
    </>}>
      <form id="upload-doc" onSubmit={submit}>
        <Field label="نوع المستند" required>
          <select value={typeId} onChange={(e) => setTypeId(e.target.value)} required>
            <option value="">اختر…</option>
            {types.filter((t) => t.is_active).map((t) => <option key={t.id} value={t.id}>{t.name_ar}</option>)}
          </select>
        </Field>
        <MetaFields meta={meta} set={setMeta} type={type} />
        <Field label="الملف" hint={type ? `الأنواع المسموحة: ${type.allowed_mime.join("، ")}. يُفحص الملف من الفيروسات والمحتوى الخطر قبل قبوله.` : undefined}>
          <input type="file" accept={type?.allowed_mime.join(",")} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </Field>
        {!file && <div className="hint">يمكن حفظ بيانات المستند دون ملف، وتبقى حالته «غير مرفق» حتى يُرفع الملف.</div>}
        <ErrorBox error={error} />
      </form>
    </Modal>
  );
}

function VersionDialog({ doc, onDone, onClose }: { doc: Doc; onDone: () => void; onClose: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError>();
  const submit = async () => {
    if (!file) return;
    const form = new FormData();
    form.append("version", String(doc.version));
    form.append("file", file);
    setBusy(true);
    try {
      await api(`/documents/${doc.id}/versions`, { form });
      onDone();
      onClose();
    } catch (err) {
      setError(err as ApiError);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title={`رفع إصدار جديد: ${doc.document_type.name_ar}`} onClose={onClose} footer={<>
      <button className="btn btn-primary" disabled={!file || busy} onClick={submit}>{busy ? "جارٍ الرفع…" : "رفع"}</button>
      <button className="btn" onClick={onClose}>إلغاء</button>
    </>}>
      <p className="muted">الإصدارات السابقة تبقى محفوظة ولا تُحذف. يعود المستند إلى «قيد المراجعة».</p>
      <Field label="الملف"><input type="file" accept={doc.document_type.allowed_mime.join(",")} onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></Field>
      <ErrorBox error={error} />
    </Modal>
  );
}

function EditDialog({ doc, onDone, onClose }: { doc: Doc; onDone: () => void; onClose: () => void }) {
  const [meta, setMeta] = useState<Meta>({
    doc_no: doc.doc_no ?? "", issuer: doc.issuer ?? "", issue_date: doc.issue_date ?? "", expiry_date: doc.expiry_date ?? "", notes: doc.notes ?? "",
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError>();
  const submit = async () => {
    const body: Record<string, unknown> = { version: doc.version };
    for (const [k, v] of Object.entries(meta)) body[k] = v.trim() || null;
    setBusy(true);
    try {
      await api(`/documents/${doc.id}`, { method: "PATCH", body });
      onDone();
      onClose();
    } catch (err) {
      setError(err as ApiError);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title={`تعديل بيانات: ${doc.document_type.name_ar}`} wide onClose={onClose} footer={<>
      <button className="btn btn-primary" disabled={busy} onClick={submit}>حفظ</button>
      <button className="btn" onClick={onClose}>إلغاء</button>
    </>}>
      {doc.verification_status === "verified" && <div className="alert alert-warn">المستند متحقق منه؛ تعديل بياناته يعيده إلى «قيد المراجعة».</div>}
      <MetaFields meta={meta} set={setMeta} type={doc.document_type} />
      <ErrorBox error={error} />
    </Modal>
  );
}

function DocCard({ doc, reload }: { doc: Doc; reload: () => void }) {
  const { can, user } = useAuth();
  const toast = useToast();
  const [dialog, setDialog] = useState<"version" | "edit" | "verify" | "reject" | "delete" | null>(null);
  const close = () => setDialog(null);
  const done = (msg: string) => () => { toast(msg); reload(); };
  const reviewable = doc.versions.length > 0 && doc.verification_status === "pending";
  // فصل المهام كما في الخادم: من أدخل المستند أو عدّله أو رفع ملفه الحالي لا يراجعه
  const ownUpload = !!user && [doc.created_by, doc.updated_by, doc.versions.at(-1)?.uploaded_by].includes(user.id);
  return (
    <div className="card">
      <div className="card-head">
        <h3 style={{ margin: 0 }}>{doc.document_type.name_ar} {doc.doc_no && <span className="muted">رقم {doc.doc_no}</span>}</h3>
        <div className="actions">
          <Badge status={doc.status}>{doc.status_ar}</Badge>
          {doc.expiry_date && <span className="muted">{daysLabel(doc.days_left)}</span>}
        </div>
      </div>
      <KV rows={[
        ["جهة الإصدار", doc.issuer], ["تاريخ الإصدار", fmtDate(doc.issue_date)], ["تاريخ الانتهاء", fmtDate(doc.expiry_date)],
        ["ملاحظات", doc.notes], ...(doc.rejection_reason ? [["سبب الرفض", doc.rejection_reason] as [string, string]] : []),
      ]} />
      {doc.versions.length > 0 && (
        <div className="table-wrap" style={{ marginTop: ".75rem" }}>
          <table className="table">
            <thead><tr><th>الإصدار</th><th>الملف</th><th>الحجم</th><th>الفحص</th><th>تاريخ الرفع</th><th></th></tr></thead>
            <tbody>
              {[...doc.versions].reverse().map((v) => (
                <tr key={v.id}>
                  <td className="num">{v.version_no}</td>
                  <td>{v.original_filename}</td>
                  <td>{fmtSize(v.size_bytes)}</td>
                  <td><Badge status={v.scan_status === "clean" ? "valid" : "pending_review"}>{SCAN_STATUS[v.scan_status] ?? v.scan_status}</Badge></td>
                  <td>{fmtDateTime(v.uploaded_at)}</td>
                  <td><a className="btn btn-sm" href={`/api/documents/${doc.id}/versions/${v.id}/download`}>تنزيل</a></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="actions" style={{ marginTop: ".75rem" }}>
        {can("documents.upload") && <button className="btn btn-sm" onClick={() => setDialog("version")}>رفع إصدار جديد</button>}
        {can("documents.upload") && <button className="btn btn-sm" onClick={() => setDialog("edit")}>تعديل البيانات</button>}
        {can("documents.verify") && reviewable && (
          <>
            <button className="btn btn-sm btn-primary" disabled={ownUpload} title={ownUpload ? "لا يجوز مراجعة مستند رفعته بنفسك" : undefined} onClick={() => setDialog("verify")}>تحقق</button>
            <button className="btn btn-sm btn-danger" disabled={ownUpload} title={ownUpload ? "لا يجوز مراجعة مستند رفعته بنفسك" : undefined} onClick={() => setDialog("reject")}>رفض</button>
          </>
        )}
        {can("documents.delete") && <button className="btn btn-sm" onClick={() => setDialog("delete")}>حذف</button>}
      </div>
      {dialog === "version" && <VersionDialog doc={doc} onDone={done("رُفع الإصدار الجديد")} onClose={close} />}
      {dialog === "edit" && <EditDialog doc={doc} onDone={done("حُفظت البيانات")} onClose={close} />}
      {dialog === "verify" && (
        <ReasonDialog title="التحقق من المستند" label="ملاحظة (اختيارية)" optional minLength={1} confirmLabel="تحقق"
          intro={<p>تأكد من مطابقة الملف للبيانات المدخلة، ومنها تاريخ الانتهاء {fmtDate(doc.expiry_date)}.</p>}
          onConfirm={(note) => api(`/documents/${doc.id}/verify`, { body: { version: doc.version, note: note || null } }).then(done("تم التحقق من المستند"))}
          onClose={close} />
      )}
      {dialog === "reject" && (
        <ReasonDialog title="رفض المستند" label="سبب الرفض" danger confirmLabel="رفض"
          onConfirm={(reason) => api(`/documents/${doc.id}/reject`, { body: { version: doc.version, reason } }).then(done("رُفض المستند"))} onClose={close} />
      )}
      {dialog === "delete" && (
        <ReasonDialog title="حذف المستند" label="سبب الحذف" danger confirmLabel="حذف" intro={<p className="muted">حذف منطقي: الملفات المرفوعة لا تُحذف وتبقى في سجل التدقيق.</p>}
          onConfirm={(reason) => api(`/documents/${doc.id}`, { method: "DELETE", body: { version: doc.version, reason } }).then(done("حُذف المستند"))} onClose={close} />
      )}
    </div>
  );
}

export function DocumentsPanel({ companyId }: { companyId: string }) {
  const { can } = useAuth();
  const { data, error, loading, reload } = useApi(() => api<CompanyDocuments>(`/companies/${companyId}/documents`), [companyId]);
  const types = useDocumentTypes();
  const [upload, setUpload] = useState<string | null>(null);
  if (loading && !data) return <Loading />;
  return (
    <>
      <ErrorBox error={error} onRetry={reload} />
      {data && (
        <>
          <div className="card">
            <div className="card-head">
              <h2>المستندات المطلوبة حسب التصنيف</h2>
              {can("documents.upload") && <button className="btn btn-primary" onClick={() => setUpload("")}>+ إضافة مستند</button>}
            </div>
            {data.requirements.length === 0
              ? <Empty>لم تحدد الإدارة بعد مستندات مطلوبة لتصنيفات هذه الشركة.</Empty>
              : (
                <div className="table-wrap">
                  <table className="table">
                    <thead><tr><th>المستند</th><th>إلزامي</th><th>مطلوب لتصنيف</th><th>الحالة</th><th></th></tr></thead>
                    <tbody>
                      {data.requirements.map((r) => (
                        <tr key={r.document_type.id}>
                          <td>{r.document_type.name_ar}</td>
                          <td>{r.is_mandatory ? "نعم" : "لا"}</td>
                          <td>{r.required_by.join("، ")}</td>
                          <td><Badge status={r.status}>{r.status_ar}</Badge></td>
                          <td>{!r.document_id && can("documents.upload") && <button className="btn btn-sm" onClick={() => setUpload(r.document_type.id)}>إضافة</button>}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            {data.missing_mandatory > 0 && <div className="alert alert-warn" style={{ marginTop: ".75rem" }}>ينقص {data.missing_mandatory} مستند إلزامي ساري.</div>}
          </div>
          {data.documents.length === 0 && <Empty>لا مستندات مضافة</Empty>}
          {data.documents.map((d) => <DocCard key={d.id} doc={d} reload={reload} />)}
        </>
      )}
      {upload !== null && types.data && (
        <UploadDialog companyId={companyId} types={types.data} presetType={upload || undefined} onDone={reload} onClose={() => setUpload(null)} />
      )}
    </>
  );
}
