import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { Certificate } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge, ErrorBox, KV, Loading, Notice, PageHeader, ReasonDialog, useToast } from "../components/ui";
import { daysLabel, fmtDate, fmtDateTime, fmtSize } from "../lib/format";
import { REQUEST_TYPE } from "../lib/labels";
import { useApi } from "../lib/useApi";

const SNAPSHOT_LABELS: [string, string][] = [
  ["legal_name", "الاسم القانوني"], ["trade_name", "الاسم التجاري"], ["file_no", "رقم الملف"],
  ["commercial_reg_no", "رقم السجل التجاري"], ["tax_no", "الرقم الضريبي"], ["legal_form", "الشكل القانوني"],
  ["activity", "النشاط"], ["city", "المدينة"], ["address", "العنوان"], ["request_no", "رقم الطلب"],
];

export function CertificateDetailPage() {
  const { id = "" } = useParams();
  const { can } = useAuth();
  const toast = useToast();
  const nav = useNavigate();
  const { data: c, error, loading, reload } = useApi(() => api<Certificate>(`/certificates/${id}`), [id]);
  const [dialog, setDialog] = useState<"revoke" | "replace" | null>(null);

  if (loading && !c) return <Loading />;
  if (error && !c) return <ErrorBox error={error} onRetry={reload} />;
  if (!c) return null;
  const s = c.data_snapshot as Record<string, unknown>;
  const cats = Array.isArray(s.categories) ? (s.categories as string[]).join("، ") : null;

  return (
    <>
      <PageHeader
        title={<>شهادة <span className="mono">{c.serial_no}</span></>}
        sub={<><Badge status={c.display_status}>{c.display_status_ar}</Badge> · <Link to={`/companies/${c.company_id}`}>{c.company_name_snapshot}</Link></>}
        actions={<>
          {c.allowed_actions.includes("download") && <a className="btn btn-primary" href={`/api/certificates/${c.id}/pdf`} onClick={() => setTimeout(reload, 1500)}>تنزيل PDF</a>}
          {c.allowed_actions.includes("replace") && <button className="btn" onClick={() => setDialog("replace")}>استبدال (تصحيح)</button>}
          {c.allowed_actions.includes("revoke") && <button className="btn btn-danger" onClick={() => setDialog("revoke")}>إلغاء الشهادة</button>}
        </>} />
      {c.status === "replaced" && c.replaced_by_id && <Notice kind="info">استُبدلت هذه الشهادة. <Link to={`/certificates/${c.replaced_by_id}`}>عرض الشهادة البديلة</Link></Notice>}
      {c.status === "revoked" && <Notice kind="bad">أُلغيت هذه الشهادة: {c.status_reason}</Notice>}
      {c.replaces_id && <Notice>تحل هذه الشهادة محل <Link to={`/certificates/${c.replaces_id}`}>شهادة سابقة</Link>.</Notice>}

      <div className="grid grid-2">
        <div className="card">
          <h2>الشهادة</h2>
          <KV rows={[
            ["رقم الشهادة", <span className="mono">{c.serial_no}</span>],
            ["تاريخ الإصدار", fmtDate(c.issue_date)],
            ["تاريخ الانتهاء", <>{fmtDate(c.expiry_date)} {c.display_status === "valid" && <span className="muted">({daysLabel(c.days_left)})</span>}</>],
            ["مدة الصلاحية", `${c.validity_months} شهراً`],
            ["صدرت في", fmtDateTime(c.issued_at)],
            ["الطلب", <Link to={`/requests/${c.request_id}`}>{String(s.request_no ?? "عرض الطلب")}</Link>],
            ["نوع الطلب", REQUEST_TYPE[String(s.request_type)] ?? null],
            ...(c.status_reason ? [["سبب تغيير الحالة", c.status_reason] as [string, string]] : []),
            ["حجم الملف", fmtSize(c.pdf_size_bytes)],
            ["بصمة الملف (SHA-256)", <span className="mono" style={{ fontSize: ".72rem" }}>{c.pdf_sha256}</span>],
          ]} />
        </div>
        <div className="card">
          <h2>بيانات الشركة كما طُبعت</h2>
          <p className="muted" style={{ marginTop: 0 }}>لقطة لحظة الإصدار؛ لا تتغير بتعديل سجل الشركة لاحقاً.</p>
          <KV rows={[...SNAPSHOT_LABELS.map(([k, l]) => [l, (s[k] as string) ?? null] as [string, string | null]), ["التصنيفات", cats]]} />
        </div>
      </div>
      {can("certificates.view") && (
        <div className="card">
          <h2>سجل الشهادة</h2>
          <ol className="timeline">
            {c.events.map((e) => (
              <li key={e.id}><strong>{e.type_ar || e.type}</strong><div className="muted">{fmtDateTime(e.at)} — {e.actor_username ?? "—"}</div>{e.reason && <div>«{e.reason}»</div>}</li>
            ))}
          </ol>
        </div>
      )}
      {dialog === "revoke" && (
        <ReasonDialog title="إلغاء الشهادة" label="السبب الموثق (رقم القرار أو المراسلة)" minLength={10} danger confirmLabel="إلغاء نهائي"
          intro={<div className="alert alert-warn">الإلغاء نهائي ولا يمكن التراجع عنه. ستظهر الشهادة «ملغاة» عند التحقق منها.</div>}
          onConfirm={(reason) => api(`/certificates/${c.id}/revoke`, { body: { version: c.version, reason } }).then(() => { toast("أُلغيت الشهادة"); void reload(); })}
          onClose={() => setDialog(null)} />
      )}
      {dialog === "replace" && (
        <ReasonDialog title="استبدال الشهادة لتصحيح بياناتها" label="السبب الموثق" minLength={10} confirmLabel="إصدار البديلة"
          intro={<div className="alert alert-info">
            صحّح سجل الشركة أولاً ثم اطلب اعتماده من مراجع البيانات. تصدر شهادة جديدة برقم جديد من البيانات المعتمدة الحالية،
            وبتاريخ الانتهاء نفسه ({fmtDate(c.expiry_date)}): الاستبدال لا يمدد الصلاحية. تبقى هذه الشهادة كما صدرت بحالة «مستبدلة».
          </div>}
          onConfirm={(reason) => api<Certificate>(`/certificates/${c.id}/replace`, { body: { version: c.version, reason } }).then((n) => { toast(`صدرت الشهادة البديلة ${n.serial_no}`); nav(`/certificates/${n.id}`); })}
          onClose={() => setDialog(null)} />
      )}
    </>
  );
}
