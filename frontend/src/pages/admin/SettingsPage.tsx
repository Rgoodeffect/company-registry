import { useState } from "react";
import { api, ApiError } from "../../api/client";
import type { Role, Setting } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { Badge, ErrorBox, Field, Loading, Modal, PageHeader, useToast } from "../../components/ui";
import { fmtDateTime } from "../../lib/format";
import { useApi } from "../../lib/useApi";

const TITLES: Record<string, string> = {
  "certificate.validity_months": "مدة صلاحية الشهادة (بالأشهر)",
  "certificate.serial_format": "صيغة الرقم المتسلسل للشهادة",
  "certificate.statement_ar": "النص الرسمي في متن الشهادة",
  "certificate.verification_scope": "نطاق صفحة التحقق عبر QR",
  "alerts.thresholds_days": "عتبات التنبيه (أيام قبل الانتهاء)",
  "alerts.recipient_roles": "مستلمو التنبيهات",
  "workflow.enforce_separation_of_duties": "فصل المهام في سير العمل",
  "uploads.max_size_mb": "الحد الأقصى لحجم الملف المرفوع (م.ب)",
};
/** يطابق REASON_REQUIRED في الخادم: قرارات إدارية تتطلب سبباً موثقاً */
const REASON_REQUIRED = new Set(["workflow.enforce_separation_of_duties", "certificate.validity_months",
  "certificate.serial_format", "certificate.statement_ar", "certificate.verification_scope"]);
const SCOPE_AR: Record<string, string> = { authenticated: "مستخدمو المنظومة فقط", anonymous: "أي حامل للرمز" };
const KIND_AR: Record<string, string> = { document_expiry: "انتهاء المستندات", certificate_expiry: "انتهاء الشهادات" };

export function display(s: Setting, roles?: Role[]): string {
  const v = s.value;
  if (v === null || v === undefined || v === "") return "غير مضبوط";
  if (s.key === "certificate.verification_scope") return SCOPE_AR[String(v)] ?? String(v);
  if (s.key === "workflow.enforce_separation_of_duties") return v ? "مفعّل" : "معطّل";
  if (s.key === "alerts.thresholds_days") return (v as number[]).join("، ");
  if (s.key === "alerts.recipient_roles") {
    const name = (c: string) => roles?.find((r) => r.code === c)?.name_ar ?? c;
    return Object.entries(v as Record<string, string[]>).map(([k, rs]) => `${KIND_AR[k] ?? k}: ${rs.map(name).join("، ") || "لا أحد"}`).join(" — ");
  }
  return String(v);
}

function Editor({ s, roles, onClose, onSaved }: { s: Setting; roles: Role[]; onClose: () => void; onSaved: () => void }) {
  const init = s.value;
  const [text, setText] = useState(() => {
    if (s.key === "alerts.thresholds_days") return (init as number[]).join(", ");
    return init === null || init === undefined ? "" : String(init);
  });
  const [bool, setBool] = useState(Boolean(init));
  const [recipients, setRecipients] = useState<Record<string, string[]>>(() => (s.key === "alerts.recipient_roles" ? { ...(init as Record<string, string[]>) } : {}));
  const [reason, setReason] = useState("");
  const [error, setError] = useState<ApiError>();
  const needsReason = REASON_REQUIRED.has(s.key);

  const value = (): unknown => {
    switch (s.key) {
      case "certificate.validity_months":
      case "uploads.max_size_mb":
        return text.trim() === "" ? null : Number(text);
      case "alerts.thresholds_days":
        return text.split(/[,،\s]+/).filter(Boolean).map(Number);
      case "workflow.enforce_separation_of_duties":
        return bool;
      case "alerts.recipient_roles":
        return recipients;
      default:
        return text.trim() === "" ? null : text;
    }
  };
  const save = async () => {
    setError(undefined);
    try {
      await api(`/settings/${s.key}`, { method: "PUT", body: { value: value(), reason: reason.trim() || null } });
      onSaved();
      onClose();
    } catch (e) {
      setError(e as ApiError);
    }
  };

  let control;
  if (s.key === "certificate.verification_scope") {
    control = <select value={text} onChange={(e) => setText(e.target.value)}>{Object.entries(SCOPE_AR).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>;
  } else if (s.key === "workflow.enforce_separation_of_duties") {
    control = <label className="check"><input type="checkbox" checked={bool} onChange={(e) => setBool(e.target.checked)} /> مفعّل</label>;
  } else if (s.key === "certificate.statement_ar") {
    control = <textarea rows={5} value={text} onChange={(e) => setText(e.target.value)} maxLength={1000} />;
  } else if (s.key === "alerts.recipient_roles") {
    control = Object.keys(recipients).map((kind) => (
      <fieldset key={kind} style={{ border: "1px solid var(--line)", borderRadius: 6, marginBottom: ".5rem" }}>
        <legend>{KIND_AR[kind] ?? kind}</legend>
        <div className="actions">
          {roles.map((r) => (
            <label key={r.code} className="check">
              <input type="checkbox" checked={recipients[kind].includes(r.code)} onChange={(e) => setRecipients({
                ...recipients, [kind]: e.target.checked ? [...recipients[kind], r.code] : recipients[kind].filter((x) => x !== r.code),
              })} />{r.name_ar}
            </label>
          ))}
        </div>
      </fieldset>
    ));
  } else {
    const numeric = ["certificate.validity_months", "uploads.max_size_mb"].includes(s.key);
    control = <input type={numeric ? "number" : "text"} dir={s.key === "certificate.serial_format" || s.key === "alerts.thresholds_days" ? "ltr" : undefined}
      value={text} onChange={(e) => setText(e.target.value)} placeholder={s.key === "certificate.serial_format" ? "LJOC-REG-{year}-{seq:06d}" : undefined} />;
  }
  return (
    <Modal title={TITLES[s.key] ?? s.key} onClose={onClose} wide footer={<>
      <button className="btn btn-primary" disabled={needsReason && reason.trim().length < 10} onClick={save}>حفظ</button>
      <button className="btn" onClick={onClose}>إلغاء</button>
    </>}>
      {s.description_ar && <p className="muted">{s.description_ar}</p>}
      <Field label="القيمة" hint={s.key === "alerts.thresholds_days" ? "أعداد مفصولة بفواصل، مثل 90, 60, 30, 15, 7" : undefined}>{control}</Field>
      {needsReason && (
        <Field label="السبب الموثق" required hint="قرار إداري: اذكر رقم القرار أو المراسلة (10 أحرف على الأقل). يُحفظ في سجل التدقيق.">
          <textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={1000} />
        </Field>
      )}
      <ErrorBox error={error} />
    </Modal>
  );
}

export function SettingsPage() {
  const { can } = useAuth();
  const toast = useToast();
  const { data, error, loading, reload } = useApi(() => api<Setting[]>("/settings"), []);
  const roles = useApi(() => api<Role[]>("/roles").catch(() => [] as Role[]), []);
  const [editing, setEditing] = useState<Setting | null>(null);
  return (
    <>
      <PageHeader title="الإعدادات" sub="الإعدادات التي قرارها إداري تتطلب سبباً موثقاً، وكل تغيير يُسجَّل في سجل التدقيق." />
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Loading />}
      {data && (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>الإعداد</th><th>القيمة الحالية</th><th>النطاق</th><th>آخر تعديل</th><th></th></tr></thead>
            <tbody>
              {data.map((s) => (
                <tr key={s.key}>
                  <td><strong>{TITLES[s.key] ?? s.key}</strong><div className="muted mono">{s.key}</div></td>
                  <td>{s.value === null ? <Badge status="pending_review">غير مضبوط</Badge> : display(s, roles.data)}</td>
                  <td>{s.scope === "business" ? "إعداد عمل" : "إعداد تقني"}</td>
                  <td>{fmtDateTime(s.updated_at)}</td>
                  <td>{can(`settings.${s.scope}`) && <button className="btn btn-sm" onClick={() => setEditing(s)}>تعديل</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && <Editor s={editing} roles={roles.data ?? []} onClose={() => setEditing(null)} onSaved={() => { toast("حُفظ الإعداد"); void reload(); }} />}
    </>
  );
}
