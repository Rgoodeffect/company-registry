import { useState, type FormEvent } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { DEPT, ORG } from "../components/Layout";
import { ErrorBox, Field, Notice } from "../components/ui";

/** يقبل فقط مسارات داخلية (لا روابط خارجية في next). */
/** يقبل مساراً داخلياً فقط بعد الدخول (يمنع إعادة التوجيه إلى موقع خارجي عبر ?next=) */
export function safeNext(next: string | null): string {
  if (!next || !next.startsWith("/") || /[\\\u0000-\u001f]/.test(next)) return "/";
  try {
    const u = new URL(next, window.location.origin);
    return u.origin === window.location.origin ? u.pathname + u.search + u.hash : "/";
  } catch {
    return "/";
  }
}

export function LoginPage() {
  const { login, user, expired } = useAuth();
  const [params] = useSearchParams();
  const nav = useNavigate();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError>();
  const next = safeNext(params.get("next"));

  if (user) return <Navigate to={user.must_change_password ? "/change-password" : next} replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      const me = await login(username.trim(), password);
      nav(me.must_change_password ? "/change-password" : next, { replace: true });
    } catch (err) {
      setError(err as ApiError);
      setPassword("");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth-page">
      <form className="auth-card" onSubmit={submit}>
        <div className="brand-org">{ORG}</div>
        <div className="muted">{DEPT}</div>
        <h1 style={{ margin: "1rem 0" }}>منظومة تسجيل الشركات</h1>
        {expired && <Notice kind="warn">انتهت الجلسة، سجّل الدخول مجدداً.</Notice>}
        <Field label="اسم المستخدم">
          <input autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required autoFocus dir="ltr" />
        </Field>
        <Field label="كلمة المرور">
          <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required dir="ltr" />
        </Field>
        <ErrorBox error={error} />
        <button className="btn btn-primary" style={{ width: "100%", justifyContent: "center" }} disabled={busy}>
          {busy ? "جارٍ الدخول…" : "دخول"}
        </button>
      </form>
    </div>
  );
}
