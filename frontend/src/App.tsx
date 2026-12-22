import type { ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useAuth } from "./auth/AuthContext";
import { Layout } from "./components/Layout";
import { Loading } from "./components/ui";
import { AuditPage } from "./pages/admin/AuditPage";
import { CategoriesPage } from "./pages/admin/CategoriesPage";
import { DocumentTypesPage } from "./pages/admin/DocumentTypesPage";
import { SettingsPage } from "./pages/admin/SettingsPage";
import { UsersPage } from "./pages/admin/UsersPage";
import { CertificateDetailPage } from "./pages/CertificateDetailPage";
import { CertificatesPage } from "./pages/CertificatesPage";
import { ChangePasswordPage } from "./pages/ChangePasswordPage";
import { CompaniesPage } from "./pages/CompaniesPage";
import { CompanyDetailPage } from "./pages/CompanyDetailPage";
import { CompanyFormPage } from "./pages/CompanyFormPage";
import { DocumentsPage } from "./pages/DocumentsPage";
import { DuplicatesPage } from "./pages/DuplicatesPage";
import { HomePage } from "./pages/HomePage";
import { LoginPage } from "./pages/LoginPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { NotificationsPage } from "./pages/NotificationsPage";
import { ImportBatchPage, ImportsPage } from "./pages/ImportsPage";
import { ImportWizardPage } from "./pages/ImportWizardPage";
import { ReportsPage } from "./pages/ReportsPage";
import { RequestDetailPage } from "./pages/RequestDetailPage";
import { RequestsPage } from "./pages/RequestsPage";
import { SearchPage } from "./pages/SearchPage";
import { VerifyPage } from "./pages/VerifyPage";

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, ready } = useAuth();
  const loc = useLocation();
  if (!ready) return <Loading />;
  if (!user) return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname + loc.search)}`} replace />;
  if (user.must_change_password && loc.pathname !== "/change-password") return <Navigate to="/change-password" replace />;
  return <>{children}</>;
}

/** صفحة لا تظهر لمن لا يملك الصلاحية (الخادم يرفض على أي حال). */
function Perm({ perm, any, children }: { perm?: string; any?: string[]; children: ReactNode }) {
  const { can, canAny } = useAuth();
  const ok = perm ? can(perm) : any ? canAny(...any) : true;
  return ok ? <>{children}</> : <div className="alert alert-bad">لا تملك صلاحية عرض هذه الصفحة.</div>;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      {/* مسار ثابت مطبوع في رمز QR على الشهادات: لا يُغيَّر أبداً */}
      <Route path="/verify/:token" element={<VerifyPage />} />
      <Route path="/change-password" element={<RequireAuth><ChangePasswordPage /></RequireAuth>} />
      <Route element={<RequireAuth><Layout /></RequireAuth>}>
        <Route index element={<HomePage />} />
        <Route path="search" element={<SearchPage />} />
        <Route path="companies" element={<Perm perm="companies.view"><CompaniesPage /></Perm>} />
        <Route path="companies/new" element={<Perm perm="companies.create"><CompanyFormPage /></Perm>} />
        <Route path="companies/:id" element={<Perm perm="companies.view"><CompanyDetailPage /></Perm>} />
        <Route path="companies/:id/edit" element={<Perm perm="companies.update"><CompanyFormPage /></Perm>} />
        <Route path="duplicates" element={<Perm perm="companies.view"><DuplicatesPage /></Perm>} />
        <Route path="documents" element={<Perm perm="documents.view"><DocumentsPage /></Perm>} />
        <Route path="requests" element={<Perm perm="requests.view"><RequestsPage /></Perm>} />
        <Route path="requests/:id" element={<Perm perm="requests.view"><RequestDetailPage /></Perm>} />
        <Route path="certificates" element={<Perm perm="certificates.view"><CertificatesPage /></Perm>} />
        <Route path="certificates/:id" element={<Perm perm="certificates.view"><CertificateDetailPage /></Perm>} />
        <Route path="notifications" element={<NotificationsPage />} />
        <Route path="reports" element={<Perm perm="reports.view"><ReportsPage /></Perm>} />
        <Route path="imports" element={<Perm any={["imports.run", "imports.review", "audit.view"]}><ImportsPage /></Perm>} />
        <Route path="imports/new" element={<Perm perm="imports.run"><ImportWizardPage /></Perm>} />
        <Route path="imports/:id" element={<Perm any={["imports.run", "imports.review", "audit.view"]}><ImportBatchPage /></Perm>} />
        <Route path="admin/users" element={<Perm perm="users.view"><UsersPage /></Perm>} />
        <Route path="admin/settings" element={<Perm any={["settings.business", "settings.system"]}><SettingsPage /></Perm>} />
        <Route path="admin/categories" element={<Perm perm="categories.manage"><CategoriesPage /></Perm>} />
        <Route path="admin/document-types" element={<Perm perm="document_types.manage"><DocumentTypesPage /></Perm>} />
        <Route path="admin/audit" element={<Perm perm="audit.view"><AuditPage /></Perm>} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
