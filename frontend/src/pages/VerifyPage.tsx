import type { ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { Verification } from "../api/types";
import { DEPT, ORG } from "../components/Layout";
import { Badge, ErrorBox, KV, Loading } from "../components/ui";
import { fmtDate } from "../lib/format";
import { useApi } from "../lib/useApi";

/** صفحة التحقق من الشهادة عبر رمز QR. المسار /verify/<token> مطبوع على الشهادات ولا يتغير. */
export function VerifyPage() {
  const { token = "" } = useParams();
  const { data, error, loading } = useApi(() => api<Verification>(`/verify/${encodeURIComponent(token)}`, { silent401: true }), [token]);
  const color = { valid: "var(--ok-bg)", expired: "var(--warn-bg)", revoked: "var(--bad-bg)", replaced: "var(--info-bg)" };

  return (
    <div className="auth-page">
      <div className="auth-card verify-card">
        <div className="brand-org">{ORG}</div>
        <div className="muted">{DEPT}</div>
        <h1 style={{ margin: "1rem 0 .5rem" }}>التحقق من شهادة تسجيل شركة</h1>
        {loading && <Loading label="جارٍ التحقق…" />}
        {error?.status === 401 && (
          <div className="alert alert-warn">
            التحقق متاح لمستخدمي المنظومة فقط. <Link to={`/login?next=${encodeURIComponent(`/verify/${token}`)}`}>سجّل الدخول</Link> ثم أعد فتح الرابط.
          </div>
        )}
        {error?.status === 404 && (
          <div className="verify-status" style={{ background: "var(--bad-bg)", color: "var(--bad)" }}>
            لا توجد شهادة بهذا الرمز
            <div style={{ fontSize: ".95rem", fontWeight: 400 }}>قد يكون الرمز منسوخاً بشكل خاطئ أو الشهادة غير صادرة عن هذه الجهة.</div>
          </div>
        )}
        {error && ![401, 404].includes(error.status) && <ErrorBox error={error} />}
        {data && (
          <>
            <div className="verify-status" style={{ background: color[data.status as keyof typeof color] ?? "#eee" }}>
              الشهادة <Badge status={data.status}>{data.status_ar}</Badge>
            </div>
            <KV rows={[
              ["رقم الشهادة", <span className="mono">{data.serial_no}</span>],
              ["الشركة", data.company_name],
              ["تاريخ الإصدار", fmtDate(data.issue_date)],
              ["تاريخ الانتهاء", fmtDate(data.expiry_date)],
              ...(data.replaced_by_serial_no ? [["حلّت محلها الشهادة", <span className="mono">{data.replaced_by_serial_no}</span>] as [string, ReactNode]] : []),
            ]} />
            <p className="muted" style={{ fontSize: ".85rem", marginTop: "1rem" }}>
              تعرض هذه الصفحة حالة الشهادة لحظة فتحها. البيانات المطبوعة في الشهادة يجب أن تطابق ما أعلاه.
            </p>
          </>
        )}
      </div>
    </div>
  );
}
