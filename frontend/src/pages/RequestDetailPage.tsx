import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { Certificate, ChecklistItem, RegRequest, Role, User } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge, Empty, ErrorBox, Field, KV, Loading, Modal, Notice, PageHeader, ReasonDialog, useToast } from "../components/ui";
import { fmtDateTime } from "../lib/format";
import { ACTION_DANGER, ACTION_LABEL, ACTION_NEEDS_COMMENT, REQUEST_STATUS, REQUEST_TYPE } from "../lib/labels";
import { useApi } from "../lib/useApi";

const STAGE_DUTY: Record<string, string> = { under_review: "review", complete: "approve", approved: "issue" };
const STAGE_PERMISSION: Record<string, string> = { review: "requests.review", approve: "requests.approve", issue: "certificates.issue" };
const STAGE_LABEL: Record<string, string> = { review: "المراجعة", approve: "الاعتماد", issue: "الإصدار" };

function AssignDialog({ req, onDone, onClose }: { req: RegRequest; onDone: (r: RegRequest) => void; onClose: () => void }) {
  const duty = STAGE_DUTY[req.status];
  const perm = duty ? STAGE_PERMISSION[duty] : undefined;
  const users = useApi(() => api<User[]>("/users"), []);
  const roles = useApi(() => api<Role[]>("/roles"), []);
  const [userId, setUserId] = useState(req.assigned_to ?? "");
  const [error, setError] = useState<ApiError>();
  const roleCodes = new Set(roles.data?.filter((r) => r.permissions.some((p) => p.code === perm)).map((r) => r.code));
  const candidates = users.data?.filter((u) => u.is_active && u.role_codes.some((c) => roleCodes.has(c))) ?? [];
  const submit = async () => {
    try {
      onDone(await api<RegRequest>(`/requests/${req.id}/assign`, { body: { version: req.version, user_id: userId || null } }));
      onClose();
    } catch (e) {
      setError(e as ApiError);
    }
  };
  return (
    <Modal title={`إسناد مرحلة ${duty ? STAGE_LABEL[duty] : ""}`} onClose={onClose} footer={<>
      <button className="btn btn-primary" onClick={submit}>حفظ</button>
      <button className="btn" onClick={onClose}>إلغاء</button>
    </>}>
      {!perm ? <Notice kind="warn">يُسند الطلب في مرحلة المراجعة أو الاعتماد أو الإصدار فقط.</Notice> : (
        <Field label="المستخدم" hint="يظهر من يملك صلاحية هذه المرحلة. فصل المهام يُتحقق منه عند الحفظ.">
          <select value={userId} onChange={(e) => setUserId(e.target.value)}>
            <option value="">— بلا إسناد —</option>
            {candidates.map((u) => <option key={u.id} value={u.id}>{u.full_name} ({u.username})</option>)}
          </select>
        </Field>
      )}
      <ErrorBox error={error ?? users.error} />
    </Modal>
  );
}

function ChecklistRow({ item, editable, req, onChange }: { item: ChecklistItem; editable: boolean; req: RegRequest; onChange: (r: RegRequest) => void }) {
  const [note, setNote] = useState(item.note ?? "");
  const [error, setError] = useState<ApiError>();
  const toggle = async (value: boolean) => {
    setError(undefined);
    try {
      onChange(await api<RegRequest>(`/requests/${req.id}/checklist/${item.id}`, {
        method: "PATCH", body: { version: req.version, is_satisfied: value, note: note.trim() || null },
      }));
    } catch (e) {
      setError(e as ApiError);
    }
  };
  return (
    <tr>
      <td>
        {item.label} {item.is_mandatory ? <Badge status="info">إلزامي</Badge> : <span className="muted">(اختياري)</span>}
        {item.origin === "custom" && <span className="muted"> — أضافه المراجع</span>}
      </td>
      <td>{item.document_type_id ? <Badge status={item.document_status ?? "not_attached"}>{item.document_status_ar}</Badge> : "—"}</td>
      <td>
        {editable
          ? <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="ملاحظة" maxLength={1000} aria-label={`ملاحظة ${item.label}`} />
          : item.note ?? "—"}
        {error && <div className="alert alert-bad" style={{ margin: ".3rem 0 0" }}>{error.message}</div>}
      </td>
      <td>
        {editable
          ? <label className="check"><input type="checkbox" checked={item.is_satisfied} onChange={(e) => void toggle(e.target.checked)} aria-label={`مستوفٍ: ${item.label}`} /> مستوفٍ</label>
          : <Badge status={item.is_satisfied ? "valid" : "pending_review"}>{item.is_satisfied ? "مستوفٍ" : "غير مستوفٍ"}</Badge>}
      </td>
    </tr>
  );
}

export function RequestDetailPage() {
  const { id = "" } = useParams();
  const { can, user } = useAuth();
  const toast = useToast();
  const nav = useNavigate();
  const { data: req, error, loading, reload, setData } = useApi(() => api<RegRequest>(`/requests/${id}`), [id]);
  const [action, setAction] = useState<string | null>(null);
  const [dialog, setDialog] = useState<"assign" | "add" | "notes" | "issue" | null>(null);
  const [newItem, setNewItem] = useState({ label: "", mandatory: true });
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [dialogError, setDialogError] = useState<ApiError>();

  if (loading && !req) return <Loading />;
  if (error && !req) return <ErrorBox error={error} onRetry={reload} />;
  if (!req) return null;

  const set = (r: RegRequest) => setData(r);
  const editable = can("requests.review") && req.status === "under_review";
  const workflowActions = req.allowed_actions.filter((a) => a !== "issue_certificate");
  const canIssue = req.allowed_actions.includes("issue_certificate");
  const assignedToOther = req.assigned_to && req.assigned_to !== user?.id;

  const runAction = (a: string) => async (comment: string) => {
    const r = await api<RegRequest>(`/requests/${req.id}/actions/${a}`, { body: { version: req.version, comment: comment || null } });
    set(r);
    toast(`تم: ${ACTION_LABEL[a]}`);
  };
  const issue = async () => {
    setBusy(true);
    setDialogError(undefined);
    try {
      const cert = await api<Certificate>("/certificates", { body: { request_id: req.id, version: req.version } });
      toast(`صدرت الشهادة ${cert.serial_no}`);
      nav(`/certificates/${cert.id}`);
    } catch (e) {
      setDialogError(e as ApiError);
    } finally {
      setBusy(false);
    }
  };
  const closeDialog = () => { setDialog(null); setDialogError(undefined); };

  return (
    <>
      <PageHeader
        title={<>طلب <span className="mono">{req.request_no}</span></>}
        sub={<><Link to={`/companies/${req.company_id}`}>{req.company_name}</Link> · {REQUEST_TYPE[req.request_type]} · <Badge status={req.status}>{req.status_ar}</Badge></>}
        actions={<>
          {workflowActions.map((a) => (
            <button key={a} className={`btn ${ACTION_DANGER.has(a) ? "btn-danger" : a === "approve" || a === "mark_complete" || a === "submit" ? "btn-primary" : ""}`} onClick={() => setAction(a)}>
              {ACTION_LABEL[a] ?? a}
            </button>
          ))}
          {canIssue && <button className="btn btn-primary" onClick={() => setDialog("issue")}>إصدار الشهادة</button>}
          {can("requests.assign") && STAGE_DUTY[req.status] && <button className="btn" onClick={() => setDialog("assign")}>إسناد</button>}
          {can("requests.create") && ["new", "deficient"].includes(req.status) && <button className="btn" onClick={() => { setNotes(req.notes ?? ""); setDialog("notes"); }}>تعديل الملاحظات</button>}
        </>} />

      {req.readiness_problems.length > 0 && (
        <Notice kind="warn">
          <strong>{req.status === "approved" ? "ما يمنع إصدار الشهادة الآن:" : "ما يمنع اعتبار الطلب مستوفياً أو اعتماده:"}</strong>
          <ul>{req.readiness_problems.map((p, i) => <li key={i}>{p}</li>)}</ul>
        </Notice>
      )}
      {assignedToOther && <Notice>الطلب مسند إلى {req.assigned_to_name}؛ إجراءات المرحلة متاحة له وحده.</Notice>}
      {!req.separation_enforced && <Notice kind="warn">فصل المهام معطّل حالياً بقرار إداري.</Notice>}

      <div className="grid grid-2">
        <div className="card">
          <h2>البيانات</h2>
          <KV rows={[
            ["الحالة", <Badge status={req.status}>{req.status_ar}</Badge>],
            ...(req.suspended_from ? [["موقوف من حالة", REQUEST_STATUS[req.suspended_from]] as [string, string]] : []),
            ["المسند إليه", req.assigned_to_name ? `${req.assigned_to_name} (${req.assigned_to_username})` : null],
            ["أُنشئ", fmtDateTime(req.created_at)], ["أُحيل للمراجعة", fmtDateTime(req.submitted_at)],
            ["تاريخ القرار", fmtDateTime(req.decided_at)], ["ملاحظة القرار", req.decision_note], ["ملاحظات", req.notes],
          ]} />
          {req.certificates.length > 0 && (
            <>
              <h3 style={{ marginTop: "1rem" }}>الشهادات الصادرة من هذا الطلب</h3>
              <ul>{req.certificates.map((c) => <li key={c.id}><Link to={`/certificates/${c.id}`} className="mono">{c.serial_no}</Link> <Badge status={c.status}>{c.status_ar}</Badge></li>)}</ul>
            </>
          )}
        </div>
        <div className="card">
          <h2>السجل الزمني</h2>
          <ol className="timeline">
            {req.events.map((e) => (
              <li key={e.id}>
                <strong>{ACTION_LABEL[e.action] ?? e.action}</strong>
                {e.to_status && e.to_status !== e.from_status && <> ← <Badge status={e.to_status}>{REQUEST_STATUS[e.to_status]}</Badge></>}
                <div className="muted">{fmtDateTime(e.at)} — {e.actor_username ?? "النظام"}</div>
                {e.comment && <div>«{e.comment}»</div>}
              </li>
            ))}
          </ol>
        </div>
      </div>

      <div className="card">
        <div className="card-head">
          <h2>قائمة التحقق</h2>
          {editable && <button className="btn btn-sm" onClick={() => setDialog("add")}>+ بند</button>}
        </div>
        {req.checklist.length === 0 ? <Empty>قائمة التحقق فارغة: تحدد الإدارة المستندات المطلوبة لتصنيف الشركة، أو يضيف المراجع بنوداً.</Empty> : (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>البند</th><th>حالة المستند</th><th>ملاحظة</th><th>الاستيفاء</th></tr></thead>
              <tbody>{req.checklist.map((i) => <ChecklistRow key={i.id + req.version} item={i} editable={editable} req={req} onChange={set} />)}</tbody>
            </table>
          </div>
        )}
      </div>

      {action && (
        <ReasonDialog title={ACTION_LABEL[action] ?? action} label={ACTION_NEEDS_COMMENT.has(action) ? "التعليل" : "تعليق (اختياري)"}
          optional={!ACTION_NEEDS_COMMENT.has(action)} minLength={ACTION_NEEDS_COMMENT.has(action) ? 3 : 1}
          danger={ACTION_DANGER.has(action)} confirmLabel={ACTION_LABEL[action]}
          intro={action === "approve" ? <p>الاعتماد يتحقق من اكتمال البيانات والمستندات المطلوبة إدارياً فقط.</p> : undefined}
          onConfirm={runAction(action)} onClose={() => setAction(null)} />
      )}
      {dialog === "assign" && <AssignDialog req={req} onDone={(r) => { set(r); toast("حُفظ الإسناد"); }} onClose={closeDialog} />}
      {dialog === "add" && (
        <Modal title="إضافة بند إلى قائمة التحقق" onClose={closeDialog} footer={<>
          <button className="btn btn-primary" disabled={newItem.label.trim().length < 3} onClick={async () => {
            try {
              set(await api<RegRequest>(`/requests/${req.id}/checklist`, { body: { version: req.version, label: newItem.label.trim(), is_mandatory: newItem.mandatory } }));
              setNewItem({ label: "", mandatory: true });
              closeDialog();
            } catch (e) { setDialogError(e as ApiError); }
          }}>إضافة</button>
          <button className="btn" onClick={closeDialog}>إلغاء</button>
        </>}>
          <Field label="البند" required><input value={newItem.label} onChange={(e) => setNewItem({ ...newItem, label: e.target.value })} maxLength={300} /></Field>
          <label className="check"><input type="checkbox" checked={newItem.mandatory} onChange={(e) => setNewItem({ ...newItem, mandatory: e.target.checked })} /> إلزامي</label>
          <ErrorBox error={dialogError} />
        </Modal>
      )}
      {dialog === "notes" && (
        <Modal title="ملاحظات الطلب" onClose={closeDialog} footer={<>
          <button className="btn btn-primary" onClick={async () => {
            try {
              set(await api<RegRequest>(`/requests/${req.id}`, { method: "PATCH", body: { version: req.version, notes: notes.trim() || null } }));
              closeDialog();
            } catch (e) { setDialogError(e as ApiError); }
          }}>حفظ</button>
          <button className="btn" onClick={closeDialog}>إلغاء</button>
        </>}>
          <Field label="ملاحظات"><textarea rows={4} value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
          <ErrorBox error={dialogError} />
        </Modal>
      )}
      {dialog === "issue" && (
        <Modal title="إصدار شهادة التسجيل" onClose={closeDialog} footer={<>
          <button className="btn btn-primary" disabled={busy || req.readiness_problems.length > 0} onClick={issue}>{busy ? "جارٍ الإصدار…" : "إصدار"}</button>
          <button className="btn" onClick={closeDialog}>إلغاء</button>
        </>}>
          <p>ستصدر شهادة برقم متسلسل جديد لشركة <strong>{req.company_name}</strong>، بتاريخ اليوم وبمدة الصلاحية التي حددتها الإدارة.</p>
          <div className="alert alert-warn">الشهادة الصادرة لا تُعدَّل. أي تصحيح لاحق يكون بإلغائها أو استبدالها بسبب موثق.</div>
          <ErrorBox error={dialogError} />
        </Modal>
      )}
    </>
  );
}
