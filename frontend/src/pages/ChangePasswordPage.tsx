import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { Me } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { ErrorBox, Field, Notice, useToast } from "../components/ui";

export function ChangePasswordPage() {
  const { user, setUser, logout } = useAuth();
  const toast = useToast();
  const nav = useNavigate();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError>();
  const mismatch = confirm.length > 0 && next !== confirm;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (next !== confirm) return;
    setBusy(true);
    setError(undefined);
    try {
      const me = await api<Me>("/auth/change-password", { body: { current_password: current, new_password: next } });
      setUser(me);
      toast("تم تغيير كلمة المرور");
      nav("/", { replace: true });
    } catch (err) {
      setError(err as ApiError);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth-page">
      <form className="auth-card" onSubmit={submit}>
        <h1 style={{ marginBottom: "1rem" }}>تغيير كلمة المرور</h1>
        {user?.must_change_password && <Notice kind="warn">يجب تغيير كلمة المرور المؤقتة قبل استخدام المنظومة.</Notice>}
        <Field label="كلمة المرور الحالية">
          <input type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} required dir="ltr" />
        </Field>
        <Field label="كلمة المرور الجديدة" hint="12 حرفاً على الأقل، تجمع حروفاً كبيرة وصغيرة وأرقاماً ورموزاً، ولا تحتوي اسم المستخدم">
          <input type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} required minLength={12} dir="ltr" />
        </Field>
        <Field label="تأكيد كلمة المرور الجديدة">
          <input type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} required dir="ltr" aria-invalid={mismatch} />
        </Field>
        {mismatch && <div className="alert alert-bad">كلمتا المرور غير متطابقتين</div>}
        <ErrorBox error={error} />
        <div className="actions">
          <button className="btn btn-primary" disabled={busy || mismatch}>{busy ? "جارٍ الحفظ…" : "حفظ"}</button>
          {user?.must_change_password
            ? <button type="button" className="btn" onClick={() => void logout().then(() => nav("/login"))}>خروج</button>
            : <button type="button" className="btn" onClick={() => nav(-1)}>رجوع</button>}
        </div>
      </form>
    </div>
  );
}
