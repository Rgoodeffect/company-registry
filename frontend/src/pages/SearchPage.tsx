import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { SearchItem, SearchResult } from "../api/types";
import { Badge, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { useApi } from "../lib/useApi";

const GROUPS: { key: "companies" | "requests" | "certificates" | "documents"; title: string; href: (i: SearchItem) => string; more?: (q: string) => string }[] = [
  { key: "companies", title: "الشركات", href: (i) => `/companies/${i.id}`, more: (q) => `/companies?q=${encodeURIComponent(q)}` },
  { key: "requests", title: "طلبات التسجيل", href: (i) => `/requests/${i.id}` },
  { key: "certificates", title: "الشهادات", href: (i) => `/certificates/${i.id}`, more: (q) => `/certificates?q=${encodeURIComponent(q)}` },
  { key: "documents", title: "المستندات (برقم المستند)", href: (i) => `/companies/${i.company_id}` },
];

export function SearchPage() {
  const [sp] = useSearchParams();
  const q = (sp.get("q") ?? "").trim();
  const { data, error, loading } = useApi(
    () => (q.length >= 2 ? api<SearchResult>("/search", { query: { q, limit: 10 } }) : Promise.resolve(undefined)), [q]);
  const groups = GROUPS.filter((g) => data?.results[g.key]);
  const nothing = data && groups.every((g) => !data.results[g.key]!.total);
  return (
    <>
      <PageHeader title={`نتائج البحث: «${q}»`} />
      {q.length < 2 && <Empty>اكتب حرفين على الأقل في مربع البحث.</Empty>}
      {loading && q.length >= 2 && <Loading />}
      <ErrorBox error={error} />
      {nothing && <Empty>لا نتائج. جرّب جزءاً من الاسم، أو رقم الملف كاملاً.</Empty>}
      <div className="grid grid-2">
        {data && groups.filter((g) => data.results[g.key]!.total > 0).map((g) => {
          const r = data.results[g.key]!;
          return (
            <div className="card" key={g.key}>
              <div className="card-head">
                <h2>{g.title} ({r.total})</h2>
                {g.more && r.total > r.items.length && <Link to={g.more(q)}>عرض الكل</Link>}
              </div>
              <ul className="timeline">
                {r.items.map((i) => (
                  <li key={i.id}>
                    <Link to={g.href(i)}>{i.title}</Link> {i.status_ar && <Badge status="muted">{i.status_ar}</Badge>}
                    {i.subtitle && <div className="muted">{i.subtitle}</div>}
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>
    </>
  );
}
