import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { Bucket, Count, Dashboard, NotificationPage } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { fmtDate, fmtDateTime } from "../lib/format";
import { tone } from "../lib/labels";
import { useApi } from "../lib/useApi";

function Bars({ items, link }: { items: { label: string; count: number; status?: string }[]; link?: (i: { status?: string }) => string | undefined }) {
  const max = Math.max(1, ...items.map((i) => i.count));
  return (
    <div className="bars">
      {items.map((i) => {
        const href = link?.(i);
        const label = href ? <Link to={href}>{i.label}</Link> : i.label;
        return (
          <div className="bar-row" key={i.label}>
            <span>{label}</span>
            <div className="bar-track" aria-hidden><div className={`bar-fill ${i.status ? tone(i.status) : ""}`} style={{ width: `${(i.count / max) * 100}%` }} /></div>
            <strong className="num">{i.count}</strong>
          </div>
        );
      })}
    </div>
  );
}

function bucketsAsBars(b: Bucket[]) {
  return b.map((x) => ({ label: x.label, count: x.count, status: x.to_days < 0 ? "expired" : x.to_days <= 15 ? "expiring_soon" : "valid" }));
}

function MyNotifications() {
  const { data, error } = useApi(() => api<NotificationPage>("/notifications", { query: { page_size: 6 } }), []);
  return (
    <div className="card">
      <div className="card-head">
        <h2>تنبيهاتي</h2>
        <Link to="/notifications">الكل</Link>
      </div>
      <ErrorBox error={error} />
      {data && data.items.length === 0 && <Empty>لا تنبيهات مفتوحة</Empty>}
      {data && data.items.length > 0 && (
        <ul className="timeline">
          {data.items.map((n) => (
            <li key={n.id}>
              <Badge status={n.threshold_days === 0 ? "expired" : "expiring_soon"}>{n.threshold_days === 0 ? "انتهى" : `${n.threshold_days} يوماً`}</Badge>{" "}
              <strong>{n.title}</strong>
              <div className="muted">{n.body}</div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function HomePage() {
  const { user, can } = useAuth();
  const dash = useApi(() => (can("reports.view") ? api<Dashboard>("/dashboard") : Promise.resolve(undefined)), [user?.id]);
  const d = dash.data;
  const docLink = (i: { status?: string }) => (i.status ? `/documents?status=${i.status}` : undefined);
  const reqLink = (i: { status?: string }) => (i.status ? `/requests?status=${i.status}` : undefined);
  const certLink = (i: { status?: string }) => (i.status ? `/certificates?status=${i.status}` : undefined);
  const nonZero = (c: Count[]) => c.filter((x) => x.count > 0);

  return (
    <>
      <PageHeader title={`مرحباً، ${user?.full_name ?? ""}`} sub={d ? `مؤشرات اليوم ${fmtDate(d.today)} بتوقيت طرابلس` : undefined} />
      {dash.loading && can("reports.view") && <Loading />}
      <ErrorBox error={dash.error} onRetry={dash.reload} />
      {d && (
        <>
          <div className="grid grid-4" style={{ marginBottom: "1rem" }}>
            {d.companies && <Link className="stat" to="/companies"><div className="num">{d.companies.total}</div><div className="lbl">شركة مسجلة</div></Link>}
            {d.companies && <Link className="stat" to="/companies?needs_review=true"><div className="num">{d.companies.needs_human_review}</div><div className="lbl">بحاجة إلى مراجعة بشرية</div></Link>}
            {d.companies && <Link className="stat" to="/duplicates"><div className="num">{d.companies.open_duplicate_candidates}</div><div className="lbl">اشتباه تكرار مفتوح</div></Link>}
            {d.requests && <Link className="stat" to="/requests"><div className="num">{d.requests.active}</div><div className="lbl">طلب نشط ({d.requests.unassigned_active} غير مسند)</div></Link>}
            {d.certificates && <Link className="stat" to="/certificates?status=valid"><div className="num">{d.certificates.by_status.find((x) => x.status === "valid")?.count ?? 0}</div><div className="lbl">شهادة سارية</div></Link>}
            {d.documents && <Link className="stat" to="/documents?status=expiring_soon"><div className="num">{d.documents.by_status.find((x) => x.status === "expiring_soon")?.count ?? 0}</div><div className="lbl">مستند ينتهي خلال {Math.max(...d.thresholds_days)} يوماً</div></Link>}
            {d.documents && <Link className="stat" to="/documents?status=expired"><div className="num">{d.documents.by_status.find((x) => x.status === "expired")?.count ?? 0}</div><div className="lbl">مستند منتهٍ</div></Link>}
          </div>
          <div className="grid grid-2">
            {d.documents && (
              <div className="card"><h2>المستندات حسب الحالة ({d.documents.total})</h2><Bars items={d.documents.by_status} link={docLink} /></div>
            )}
            {d.documents && (
              <div className="card"><h2>انتهاء المستندات المتحقق منها</h2><Bars items={bucketsAsBars(d.documents.expiry_buckets)} /></div>
            )}
            {d.requests && (
              <div className="card"><h2>الطلبات حسب الحالة ({d.requests.total})</h2>
                {nonZero(d.requests.by_status).length ? <Bars items={nonZero(d.requests.by_status)} link={reqLink} /> : <Empty>لا طلبات</Empty>}
              </div>
            )}
            {d.certificates && (
              <div className="card"><h2>الشهادات ({d.certificates.total}، منها {d.certificates.issued_this_year} هذه السنة)</h2>
                <Bars items={d.certificates.by_status} link={certLink} />
                <h3 style={{ marginTop: "1rem" }}>انتهاء الشهادات السارية</h3>
                <Bars items={bucketsAsBars(d.certificates.expiry_buckets)} />
              </div>
            )}
            {d.companies && (
              <div className="card"><h2>الشركات حسب التصنيف</h2>
                <Bars items={[...d.companies.by_category.map((c) => ({ label: c.name, count: c.count })), { label: "بلا تصنيف", count: d.companies.without_category }]} />
              </div>
            )}
            <MyNotifications />
          </div>
          <p className="muted" style={{ fontSize: ".85rem" }}>
            آخر تشغيل لمهمة التنبيهات: {d.alerts_last_run
              ? <>{fmtDateTime(d.alerts_last_run.finished_at)} — <Badge status={d.alerts_last_run.status}>{d.alerts_last_run.status === "succeeded" ? "نجح" : d.alerts_last_run.status === "failed" ? "فشل" : "جارٍ"}</Badge> ({d.alerts_last_run.created_count} تنبيه جديد)</>
              : "لم تُشغَّل بعد"}
          </p>
        </>
      )}
      {!can("reports.view") && <MyNotifications />}
    </>
  );
}
