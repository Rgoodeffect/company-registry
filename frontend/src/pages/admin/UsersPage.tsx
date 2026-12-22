import { useState } from "react";
import { api, ApiError } from "../../api/client";
import type { Role, User } from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { Badge, ErrorBox, Field, Loading, Modal, PageHeader, useToast } from "../../components/ui";
import { fmtDateTime } from "../../lib/format";
import { useApi } from "../../lib/useApi";

function UserDialog({ user, roles, onClose, onSaved }: { user?: User; roles: Role[]; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState({
    username: user?.username ?? "", full_name: user?.full_name ?? "", email: user?.email ?? "", temporary_password: "",
    roles: user?.role_codes ?? [], is_active: user?.is_active ?? true,
  });
  const [error, setError] = useState<ApiError>();
  const save = async () => {
    setError(undefined);
    try {
      if (user) await api(`/users/${user.id}`, { method: "PATCH", body: { full_name: f.full_name, email: f.email, roles: f.roles, is_active: f.is_active } });
      else await api("/users", { body: { username: f.username, full_name: f.full_name, email: f.email, temporary_password: f.temporary_password, roles: f.roles } });
      onSaved();
      onClose();
    } catch (e) {
      setError(e as ApiError);
    }
  };
  return (
    <Modal title={user ? `تعديل: ${user.username}` : "إضافة مستخدم"} onClose={onClose} wide footer={<>
      <button className="btn btn-primary" onClick={save}>حفظ</button>
      <button className="btn" onClick={onClose}>إلغاء</button>
    </>}>
      <div className="form-grid">
        {!user && <Field label="اسم المستخدم" required><input dir="ltr" value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} /></Field>}
        <Field label="الاسم الكامل" required><input value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
        <Field label="البريد الإلكتروني" required><input dir="ltr" type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
        {!user && (
          <Field label="كلمة مرور مؤقتة" required hint="يُطلب من المستخدم تغييرها عند أول دخول">
            <input dir="ltr" type="password" autoComplete="new-password" value={f.temporary_password} onChange={(e) => setF({ ...f, temporary_password: e.target.value })} />
          </Field>
        )}
      </div>
      <Field label="الأدوار" hint="بعض الأدوار لا تُجمع لمستخدم واحد (فصل المهام)؛ يرفضها الخادم.">
        <div className="actions">
          {roles.map((r) => (
            <label key={r.code} className="check">
              <input type="checkbox" checked={f.roles.includes(r.code)} onChange={(e) => setF({ ...f, roles: e.target.checked ? [...f.roles, r.code] : f.roles.filter((x) => x !== r.code) })} />
              {r.name_ar}
            </label>
          ))}
        </div>
      </Field>
      {user && <label className="check"><input type="checkbox" checked={f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> الحساب فعّال</label>}
      <ErrorBox error={error} />
    </Modal>
  );
}

function ResetDialog({ user, onClose, onSaved }: { user: User; onClose: () => void; onSaved: () => void }) {
  const [pw, setPw] = useState("");
  const [error, setError] = useState<ApiError>();
  const save = async () => {
    try {
      await api(`/users/${user.id}/reset-password`, { body: { temporary_password: pw } });
      onSaved();
      onClose();
    } catch (e) {
      setError(e as ApiError);
    }
  };
  return (
    <Modal title={`إعادة تعيين كلمة مرور ${user.username}`} onClose={onClose} footer={<>
      <button className="btn btn-primary" disabled={pw.length < 12} onClick={save}>حفظ</button>
      <button className="btn" onClick={onClose}>إلغاء</button>
    </>}>
      <p className="muted">تُنهى جلسات المستخدم الحالية، ويُطلب منه تغيير كلمة المرور المؤقتة عند الدخول.</p>
      <Field label="كلمة مرور مؤقتة"><input dir="ltr" type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
      <ErrorBox error={error} />
    </Modal>
  );
}

export function UsersPage() {
  const { can, user: me } = useAuth();
  const toast = useToast();
  const [inactive, setInactive] = useState(false);
  const { data, error, loading, reload } = useApi(() => api<User[]>("/users", { query: { include_inactive: inactive || undefined } }), [inactive]);
  const roles = useApi(() => api<Role[]>("/roles"), []);
  const [dialog, setDialog] = useState<{ kind: "edit" | "new" | "reset"; user?: User } | null>(null);
  const manage = can("users.manage");
  const roleName = (c: string) => roles.data?.find((r) => r.code === c)?.name_ar ?? c;
  const act = (p: Promise<unknown>, msg: string) => p.then(() => { toast(msg); void reload(); }).catch((e: ApiError) => toast(e.message, "bad"));

  return (
    <>
      <PageHeader title="المستخدمون" actions={manage && <button className="btn btn-primary" onClick={() => setDialog({ kind: "new" })}>+ مستخدم</button>} />
      <label className="check" style={{ marginBottom: ".75rem" }}><input type="checkbox" checked={inactive} onChange={(e) => setInactive(e.target.checked)} /> إظهار غير الفعّالين</label>
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data && <Loading />}
      {data && (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>المستخدم</th><th>البريد</th><th>الأدوار</th><th>الحالة</th><th>آخر دخول</th><th></th></tr></thead>
            <tbody>
              {data.map((u) => {
                const locked = u.locked_until && new Date(u.locked_until) > new Date();
                return (
                  <tr key={u.id}>
                    <td><strong>{u.full_name}</strong><div className="muted ltr">{u.username}</div></td>
                    <td className="ltr">{u.email}</td>
                    <td>{u.role_codes.map(roleName).join("، ")}</td>
                    <td>
                      <Badge status={u.is_active ? "valid" : "rejected"}>{u.is_active ? "فعّال" : "معطّل"}</Badge>{" "}
                      {locked && <Badge status="expired">مقفل</Badge>} {u.must_change_password && <Badge status="pending_review">كلمة مرور مؤقتة</Badge>}
                    </td>
                    <td>{fmtDateTime(u.last_login_at)}</td>
                    <td>
                      {manage && (
                        <div className="actions">
                          <button className="btn btn-sm" onClick={() => setDialog({ kind: "edit", user: u })}>تعديل</button>
                          <button className="btn btn-sm" onClick={() => setDialog({ kind: "reset", user: u })}>كلمة المرور</button>
                          {locked && <button className="btn btn-sm" onClick={() => void act(api(`/users/${u.id}/unlock`, { method: "POST" }), "فُكّ القفل")}>فك القفل</button>}
                          {u.id !== me?.id && u.is_active && <button className="btn btn-sm btn-danger" onClick={() => window.confirm(`حذف المستخدم ${u.username}؟ يُعطَّل الحساب وتبقى سجلاته.`) && void act(api(`/users/${u.id}`, { method: "DELETE" }), "حُذف المستخدم")}>حذف</button>}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {(dialog?.kind === "new" || dialog?.kind === "edit") && roles.data && (
        <UserDialog user={dialog.user} roles={roles.data} onClose={() => setDialog(null)} onSaved={() => { toast("حُفظ المستخدم"); void reload(); }} />
      )}
      {dialog?.kind === "reset" && dialog.user && <ResetDialog user={dialog.user} onClose={() => setDialog(null)} onSaved={() => toast("أُعيد تعيين كلمة المرور")} />}
    </>
  );
}
