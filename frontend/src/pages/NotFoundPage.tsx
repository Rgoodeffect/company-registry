import { Link } from "react-router-dom";

export function NotFoundPage() {
  return (
    <div className="card">
      <h1>الصفحة غير موجودة</h1>
      <p className="muted">تحقق من الرابط، أو عُد إلى <Link to="/">الرئيسية</Link>.</p>
    </div>
  );
}
