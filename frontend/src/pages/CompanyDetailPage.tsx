import { useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { CertificateSummary, Company, Duplicate, Page, RegRequest, RequestSummary } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { DocumentsPanel } from "../components/DocumentsPanel";
import { DuplicateList } from "../components/DuplicateList";
import { Badge, Empty, ErrorBox, Field, KV, Loading, Modal, Notice, PageHeader, ReasonDialog, Tabs, useToast } from "../components/ui";
import { ApiError } from "../api/client";
import { daysLabel, fmtDate, fmtDateTime } from "../lib/format";
import { DUP_REASON, RECORD_STATUS, REQUEST_TYPE } from "../lib/labels";
import { useApi } from "../lib/useApi";

type Tab = "data" | "documents" | "requests" | "certificates" | "duplicates";
const TABS: Tab[] = ["data", "documents", "requests", "certificates", "duplicates"];

function NewRequestDialog({ company, onClose }: { company: Company; onClose: () => void }) {
  const nav = useNavigate();
  const [type, setType] = useState("new");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<ApiError>();
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true);
    try {
      const r = await api<RegRequest>("/requests", { body: { company_id: company.id, request_type: type, notes: notes.trim() || null } });
      nav(`/requests/${r.id}`);
    } catch (e) {
      setError(e as ApiError);
      setBusy(false);
    }
  };
  return (
    <Modal title={`طلب تسجيل: ${company.legal_name}`} onClose={onClose} footer={<>
      <button className="btn btn-primary" disabled={busy} onClick={submit}>إنشاء الطلب</button>
      <button className="btn" onClick={onClose}>إلغاء</button>
    </>}>
      <Field label="نوع الطلب">
        <select value={type} onChange={(e) => setType(e.target.value)}>
          {Object.entries(REQUEST_TYPE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </Field>
      <Field label="ملاحظات"><textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
      <ErrorBox error={error} />
    </Modal>
  );
}

function RequestsTab({ companyId }: { companyId: string }) {
  const { data, error } = useApi(() => api<Page<RequestSummary>>("/requests", { query: { company_id: companyId, page_size: 100 } }), [companyId]);
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading />;
  if (!data.items.length) return <Empty>لا طلبات</Empty>;
  return (
    <div className="table-wrap"><table className="table">
      <thead><tr><th>رقم الطلب</th><th>النوع</th><th>الحالة</th><th>تاريخ الإنشاء</th></tr></thead>
      <tbody>{data.items.map((r) => (
        <tr key={r.id}><td><Link to={`/requests/${r.id}`} className="mono">{r.request_no}</Link></td><td>{REQUEST_TYPE[r.request_type]}</td>
          <td><Badge status={r.status}>{r.status_ar}</Badge></td><td>{fmtDateTime(r.created_at)}</td></tr>
      ))}</tbody>
    </table></div>
  );
}

function CertificatesTab({ companyId }: { companyId: string }) {
  const { data, error } = useApi(() => api<Page<CertificateSummary>>("/certificates", { query: { company_id: companyId, page_size: 100 } }), [companyId]);
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading />;
  if (!data.items.length) return <Empty>لا شهادات</Empty>;
  return (
    <div className="table-wrap"><table className="table">
      <thead><tr><th>رقم الشهادة</th><th>الإصدار</th><th>الانتهاء</th><th>الحالة</th></tr></thead>
      <tbody>{data.items.map((c) => (
        <tr key={c.id}><td><Link to={`/certificates/${c.id}`} className="mono">{c.serial_no}</Link></td><td>{fmtDate(c.issue_date)}</td>
          <td>{fmtDate(c.expiry_date)} {c.days_left !== null && <span className="muted">({daysLabel(c.days_left)})</span>}</td>
          <td><Badge status={c.display_status}>{c.display_status_ar}</Badge></td></tr>
      ))}</tbody>
    </table></div>
  );
}

export function CompanyDetailPage() {
  const { id = "" } = useParams();
  const { can, user } = useAuth();
  const toast = useToast();
  const nav = useNavigate();
  const loc = useLocation();
  const state = loc.state as { duplicateWarnings?: Duplicate[]; saved?: boolean } | null;
  const initialTab = new URLSearchParams(loc.search).get("tab");
  const [tab, setTab] = useState<Tab>(TABS.includes(initialTab as Tab) ? (initialTab as Tab) : "data");
  const [dialog, setDialog] = useState<"verify" | "delete" | "restore" | "request" | null>(null);
  const { data: c, error, loading, reload } = useApi(() => api<Company>(`/companies/${id}`), [id]);
  const dups = useApi(() => api<Duplicate[]>(`/companies/${id}/duplicates`), [id]);

  if (loading && !c) return <Loading />;
  if (error && !c) return <ErrorBox error={error} onRetry={reload} />;
  if (!c) return null;
  const openDups = dups.data?.filter((d) => d.status === "open").length ?? 0;
  const ownEdit = !!user && [c.created_by, c.updated_by].includes(user.id);
  const deleted = Boolean(c.deleted_at);
  const close = () => setDialog(null);
  const afterAction = (msg: string) => { toast(msg); void reload(); void dups.reload(); };

  return (
    <>
      <PageHeader
        title={<>{c.legal_name} {deleted && <Badge status="rejected">محذوفة</Badge>}</>}
        sub={<>{c.file_no ? `رقم الملف ${c.file_no} · ` : ""}<Badge status={c.record_status}>{RECORD_STATUS[c.record_status] ?? c.record_status}</Badge>
          {c.needs_human_review && <> <Badge status="pending_review">بحاجة إلى مراجعة بشرية</Badge></>}</>}
        actions={<>
          {!deleted && can("companies.update") && <Link className="btn" to={`/companies/${c.id}/edit`}>تعديل</Link>}
          {!deleted && can("companies.verify") && c.record_status !== "verified" && (
            <button className="btn btn-primary" disabled={ownEdit || openDups > 0}
              title={ownEdit ? "لا يجوز اعتماد بيانات أدخلتها أو عدّلتها بنفسك" : openDups ? "يجب البت في اشتباهات التكرار أولاً" : undefined}
              onClick={() => setDialog("verify")}>اعتماد البيانات</button>
          )}
          {!deleted && can("requests.create") && <button className="btn" onClick={() => setDialog("request")}>+ طلب تسجيل</button>}
          {can("companies.delete") && (deleted
            ? <button className="btn" onClick={() => setDialog("restore")}>استعادة</button>
            : <button className="btn btn-danger" onClick={() => setDialog("delete")}>حذف</button>)}
        </>} />
      {state?.saved && <Notice kind="ok">حُفظت البيانات.</Notice>}
      {state?.duplicateWarnings && state.duplicateWarnings.length > 0 && (
        <Notice kind="warn">
          <strong>اشتباه تكرار — لم يُدمج أي سجل:</strong>
          <ul>{state.duplicateWarnings.map((d) => <li key={d.id}>{DUP_REASON[d.reason] ?? d.reason}: {d.company_a_id === c.id ? d.company_b_name : d.company_a_name}</li>)}</ul>
          يبت فيه مراجع البيانات من تبويب «اشتباهات التكرار».
        </Notice>
      )}
      <Tabs<Tab> value={tab} onChange={setTab} tabs={[
        ["data", "البيانات"],
        ...(can("documents.view") ? [["documents", "المستندات"] as [Tab, string]] : []),
        ...(can("requests.view") ? [["requests", "الطلبات"] as [Tab, string]] : []),
        ...(can("certificates.view") ? [["certificates", "الشهادات"] as [Tab, string]] : []),
        ["duplicates", `اشتباهات التكرار${openDups ? ` (${openDups})` : ""}`],
      ]} />
      {tab === "data" && (
        <>
          <div className="card">
            <KV rows={[
              ["الاسم القانوني", c.legal_name], ["الاسم التجاري", c.trade_name], ["الاسم كما ورد في المصدر", c.name_as_source],
              ["رقم الملف", c.file_no], ["رقم السجل التجاري", c.commercial_reg_no], ["الرقم الضريبي", c.tax_no],
              ["الشكل القانوني", c.legal_form], ["النشاط", c.activity],
              ["التصنيفات", c.categories.map((x) => x.name_ar + (x.id === c.primary_category_id ? " (رئيسي)" : "")).join("، ")],
              ["المدينة", c.city], ["العنوان", c.address],
              ["الهاتف", c.phones.length ? c.phones.map((p) => (
                <div key={p.number_raw}><span className="ltr">{p.number_raw}</span>{!p.is_valid_libyan && <span className="muted"> (صيغة غير معتادة)</span>}</div>
              )) : null],
              ["البريد", c.email && <span className="ltr">{c.email}</span>], ["المفوض", c.authorized_person],
            ]} />
          </div>
          <div className="card">
            <h2>المصدر والمراجعة</h2>
            <KV rows={[
              ["المستند المصدر", c.source_document], ["الصفحة", c.source_page], ["المرجع", c.source_ref],
              ["أسباب المراجعة", c.review_reasons?.length ? <ul style={{ margin: 0, paddingInlineStart: "1rem" }}>{c.review_reasons.map((r, i) => <li key={i}>{r}</li>)}</ul> : null],
              ["ملاحظة تاريخية", c.historical_note], ["ملاحظات", c.notes],
              ["اعتُمدت في", fmtDateTime(c.verified_at)], ["أُنشئت في", fmtDateTime(c.created_at)], ["آخر تعديل", fmtDateTime(c.updated_at)],
            ]} />
          </div>
        </>
      )}
      {tab === "documents" && <DocumentsPanel companyId={c.id} />}
      {tab === "requests" && <RequestsTab companyId={c.id} />}
      {tab === "certificates" && <CertificatesTab companyId={c.id} />}
      {tab === "duplicates" && (dups.data ? <DuplicateList items={dups.data} reload={() => { void dups.reload(); void reload(); }} currentId={c.id} /> : <Loading />)}

      {dialog === "verify" && (
        <ReasonDialog title="اعتماد بيانات الشركة" label="ملاحظة (اختيارية)" optional minLength={1} confirmLabel="اعتماد"
          intro={<p>بالاعتماد تؤكد أنك راجعت البيانات مقابل المستندات والمصدر.</p>}
          onConfirm={(note) => api(`/companies/${c.id}/verify`, { body: { version: c.version, note: note || null } }).then(() => afterAction("اعتُمدت بيانات الشركة"))}
          onClose={close} />
      )}
      {dialog === "delete" && (
        <ReasonDialog title="حذف الشركة" label="سبب الحذف" danger confirmLabel="حذف"
          intro={<p className="muted">حذف منطقي يمكن التراجع عنه، ويُسجَّل في التدقيق.</p>}
          onConfirm={(reason) => api(`/companies/${c.id}`, { method: "DELETE", body: { version: c.version, reason } }).then(() => { toast("حُذفت الشركة"); nav("/companies"); })}
          onClose={close} />
      )}
      {dialog === "restore" && (
        <ReasonDialog title="استعادة الشركة" label="ملاحظة (اختيارية)" optional minLength={1} confirmLabel="استعادة"
          onConfirm={(note) => api(`/companies/${c.id}/restore`, { body: { version: c.version, note: note || null } }).then(() => afterAction("استُعيدت الشركة"))}
          onClose={close} />
      )}
      {dialog === "request" && <NewRequestDialog company={c} onClose={close} />}
    </>
  );
}
