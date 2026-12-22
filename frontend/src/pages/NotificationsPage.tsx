import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { Notification, NotificationPage } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge, Empty, ErrorBox, Loading, PageHeader, Pagination, useToast } from "../components/ui";
import { fmtDate, fmtDateTime } from "../lib/format";
import { useApi } from "../lib/useApi";
import { useParamsState } from "../lib/useParamsState";

const KEYS = ["unread_only", "include_closed", "kind"] as const;
const PAGE_SIZE = 50;
const CLOSED: Record<string, string> = { superseded: "حلّ محله تنبيه أقرب", renewed: "جُدِّد", not_applicable: "لم يعد ينطبق" };

function target(n: Notification): string {
  return n.entity_type === "certificate" ? `/certificates/${n.entity_id}` : `/companies/${n.company_id}`;
}

export function NotificationsPage() {
  const { can } = useAuth();
  const toast = useToast();
  const { values: f, set, page } = useParamsState(KEYS);
  const { data, error, loading, reload } = useApi(
    () => api<NotificationPage>("/notifications", { query: { ...f, page, page_size: PAGE_SIZE } }), [JSON.stringify(f), page]);
  const markRead = (n: Notification) => { if (!n.read_at) void api(`/notifications/${n.id}/read`, { method: "POST" }).then(reload); };
  return (
    <>
      <PageHeader title="التنبيهات" sub="تنبيهات انتهاء المستندات والشهادات عند العتبات المضبوطة، الأقرب انتهاءً أولاً"
        actions={<>
          {data && data.unread > 0 && <button className="btn" onClick={() => void api<{ marked: number }>("/notifications/read-all", { method: "POST" }).then(() => { toast("عُلِّمت كلها مقروءة"); void reload(); })}>تعليم الكل مقروءاً</button>}
          {can("settings.business") && <button className="btn" onClick={() => void api<{ created_count: number }>("/alerts/run", { method: "POST" }).then((r) => { toast(`شُغّلت المهمة: ${r.created_count} تنبيه جديد`); void reload(); }).catch((e) => toast(e.message, "bad"))}>تشغيل الفحص الآن</button>}
        </>} />
      <div className="card">
        <div className="filters">
          <label className="check"><input type="checkbox" checked={f.unread_only === "true"} onChange={(e) => set({ unread_only: e.target.checked ? "true" : "" })} /> غير المقروءة فقط</label>
          <label className="check"><input type="checkbox" checked={f.include_closed === "true"} onChange={(e) => set({ include_closed: e.target.checked ? "true" : "" })} /> إظهار المغلقة</label>
          <select value={f.kind} onChange={(e) => set({ kind: e.target.value })} aria-label="النوع">
            <option value="">كل الأنواع</option><option value="document_expiry">المستندات</option><option value="certificate_expiry">الشهادات</option>
          </select>
        </div>
        <ErrorBox error={error} onRetry={reload} />
        {loading && !data && <Loading />}
        {data && data.items.length === 0 && <Empty>لا تنبيهات</Empty>}
        {data && data.items.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>التنبيه</th><th>النوع</th><th>تاريخ الانتهاء</th><th>العتبة</th><th>وصل في</th><th></th></tr></thead>
              <tbody>
                {data.items.map((n) => (
                  <tr key={n.id} style={{ fontWeight: n.read_at ? 400 : 600, opacity: n.closed_at ? 0.6 : 1 }}>
                    <td><Link to={target(n)} onClick={() => markRead(n)}>{n.title}</Link><div className="muted" style={{ fontWeight: 400 }}>{n.body}</div>
                      {n.closed_reason && <div className="muted">مغلق: {CLOSED[n.closed_reason]}</div>}</td>
                    <td>{n.kind_ar}</td>
                    <td>{fmtDate(n.due_date)}</td>
                    <td><Badge status={n.threshold_days === 0 ? "expired" : n.threshold_days <= 15 ? "rejected" : "expiring_soon"}>{n.threshold_days === 0 ? "انتهى" : `${n.threshold_days} يوماً`}</Badge></td>
                    <td>{fmtDateTime(n.created_at)}</td>
                    <td>{!n.read_at && <button className="btn btn-sm" onClick={() => markRead(n)}>مقروء</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && <Pagination page={page} pageSize={PAGE_SIZE} total={data.total} onPage={(p) => set({ page: String(p) })} />}
      </div>
    </>
  );
}
