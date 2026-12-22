import { useEffect, useState, type FormEvent } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";

interface NavItem { to: string; label: string; perm?: string; anyPerm?: string[] }

const MAIN: NavItem[] = [
  { to: "/", label: "الرئيسية" },
  { to: "/companies", label: "الشركات", perm: "companies.view" },
  { to: "/duplicates", label: "اشتباهات التكرار", perm: "companies.view" },
  { to: "/documents", label: "متابعة المستندات", perm: "documents.view" },
  { to: "/requests", label: "طلبات التسجيل", perm: "requests.view" },
  { to: "/certificates", label: "الشهادات", perm: "certificates.view" },
  { to: "/notifications", label: "التنبيهات" },
  { to: "/reports", label: "التقارير", perm: "reports.view" },
  { to: "/imports", label: "الاستيراد من الجرد", anyPerm: ["imports.run", "imports.review", "audit.view"] },
];
const ADMIN: NavItem[] = [
  { to: "/admin/users", label: "المستخدمون", perm: "users.view" },
  { to: "/admin/settings", label: "الإعدادات", anyPerm: ["settings.business", "settings.system"] },
  { to: "/admin/categories", label: "التصنيفات والمتطلبات", perm: "categories.manage" },
  { to: "/admin/document-types", label: "أنواع المستندات", perm: "document_types.manage" },
  { to: "/admin/audit", label: "سجل التدقيق", perm: "audit.view" },
];

export const ORG = "شركة ليبيا للنفط المشتركة";
export const DEPT = "إدارة الاستثمار والتخطيط الاستراتيجي";

export function Layout() {
  const { user, can, canAny, logout } = useAuth();
  const [unread, setUnread] = useState(0);
  const [q, setQ] = useState("");
  const [menuOpen, setMenuOpen] = useState(false);
  const nav = useNavigate();
  const loc = useLocation();

  useEffect(() => setMenuOpen(false), [loc.pathname]);
  useEffect(() => {
    let alive = true;
    const tick = () =>
      api<{ unread: number }>("/notifications/unread-count").then((r) => alive && setUnread(r.unread)).catch(() => {});
    tick();
    const t = setInterval(tick, 60_000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [loc.pathname]);

  const visible = (i: NavItem) => (i.perm ? can(i.perm) : i.anyPerm ? canAny(...i.anyPerm) : true);
  const admin = ADMIN.filter(visible);
  const onSearch = (e: FormEvent) => {
    e.preventDefault();
    if (q.trim().length >= 2) nav(`/search?q=${encodeURIComponent(q.trim())}`);
  };

  return (
    <div className="shell">
      <a href="#main" className="skip">تخطَّ إلى المحتوى</a>
      <aside className={`sidebar${menuOpen ? " open" : ""}`}>
        <div className="brand">
          <div className="brand-org">{ORG}</div>
          <div className="brand-dept">{DEPT}</div>
          <div className="brand-app">منظومة تسجيل الشركات</div>
        </div>
        <nav aria-label="القائمة الرئيسية">
          {MAIN.filter(visible).map((i) => (
            <NavLink key={i.to} to={i.to} end={i.to === "/"} className="nav-link">
              {i.label}
              {i.to === "/notifications" && unread > 0 && <span className="pill" aria-label={`${unread} غير مقروء`}>{unread}</span>}
            </NavLink>
          ))}
          {admin.length > 0 && <div className="nav-section">الإدارة</div>}
          {admin.map((i) => <NavLink key={i.to} to={i.to} className="nav-link">{i.label}</NavLink>)}
        </nav>
      </aside>
      <div className="main-col">
        <header className="topbar">
          <button className="btn btn-icon menu-btn" aria-label="القائمة" onClick={() => setMenuOpen((x) => !x)}>☰</button>
          <form className="search" role="search" onSubmit={onSearch}>
            <input type="search" placeholder="بحث سريع: اسم شركة، رقم ملف، رقم طلب أو شهادة…" value={q}
              onChange={(e) => setQ(e.target.value)} aria-label="بحث سريع" minLength={2} maxLength={200} />
          </form>
          <Link to="/notifications" className="bell" aria-label={`التنبيهات، ${unread} غير مقروء`}>
            🔔{unread > 0 && <span className="pill">{unread}</span>}
          </Link>
          <div className="user">
            <span className="user-name">{user?.full_name}</span>
            <span className="muted">({user?.username})</span>
            <Link to="/change-password" className="btn btn-sm">كلمة المرور</Link>
            <button className="btn btn-sm" onClick={() => void logout().then(() => nav("/login"))}>خروج</button>
          </div>
        </header>
        <main id="main" className="content"><Outlet /></main>
      </div>
    </div>
  );
}
