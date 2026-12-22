/** عميل الواجهة البرمجية: كوكي الجلسة HttpOnly يُرسل تلقائياً، ورمز CSRF يُقرأ من كوكي csrf_token
 * ويُعاد في ترويسة X-CSRF-Token لكل طلب يغيّر بيانات. */

export type Query = Record<string, string | number | boolean | null | undefined>;

export class ApiError extends Error {
  status: number;
  problems: string[];
  fields: { field: string; message: string }[];
  constructor(status: number, message: string, problems: string[] = [], fields: { field: string; message: string }[] = []) {
    super(message);
    this.status = status;
    this.problems = problems;
    this.fields = fields;
  }
}

export const MUST_CHANGE_PASSWORD = "يجب تغيير كلمة المرور أولاً";

export function readCookie(name: string): string | undefined {
  return document.cookie
    .split(";")
    .map((c) => c.trim())
    .find((c) => c.startsWith(name + "="))
    ?.slice(name.length + 1);
}

export function buildQuery(q?: Query): string {
  if (!q) return "";
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) {
    if (v === undefined || v === null || v === "") continue;
    p.append(k, String(v));
  }
  const s = p.toString();
  return s ? "?" + s : "";
}

type Detail = unknown;

/** يحوّل تفاصيل الخطأ (نص، أو {message, problems}، أو قائمة أخطاء تحقق) إلى ApiError موحد. */
export function toApiError(status: number, detail: Detail): ApiError {
  if (typeof detail === "string") return new ApiError(status, detail);
  if (Array.isArray(detail)) {
    const fields = detail.map((d: Record<string, unknown>) => ({
      field: String(d.field ?? (Array.isArray(d.loc) ? (d.loc as unknown[]).filter((x) => x !== "body" && x !== "query").join(".") : "")),
      message: String(d.message ?? d.msg ?? ""),
    }));
    return new ApiError(status, "تحقق من البيانات المدخلة", fields.map((f) => (f.field ? `${f.field}: ${f.message}` : f.message)), fields);
  }
  if (detail && typeof detail === "object") {
    const o = detail as Record<string, unknown>;
    const problems = Array.isArray(o.problems) ? (o.problems as unknown[]).map(String) : [];
    return new ApiError(status, String(o.message ?? o.detail ?? "تعذر تنفيذ الطلب"), problems);
  }
  const generic: Record<number, string> = {
    401: "انتهت الجلسة، سجّل الدخول مجدداً",
    403: "لا تملك صلاحية تنفيذ هذا الإجراء",
    404: "غير موجود",
    409: "تعارض: عدّل مستخدم آخر هذا السجل، أعد التحميل ثم حاول مجدداً",
    413: "الملف أكبر من الحد المسموح",
    429: "طلبات كثيرة، انتظر قليلاً ثم حاول مجدداً",
  };
  return new ApiError(status, generic[status] ?? "حدث خطأ في الخادم، حاول لاحقاً");
}

export const authEvents = new EventTarget();

interface Options {
  method?: string;
  body?: unknown;
  form?: FormData;
  query?: Query;
  /** لا يُطلق حدث انتهاء الجلسة (لطلبات مثل /auth/me عند البدء) */
  silent401?: boolean;
}

export async function api<T = unknown>(path: string, opts: Options = {}): Promise<T> {
  const method = opts.method ?? (opts.body !== undefined || opts.form ? "POST" : "GET");
  const headers: Record<string, string> = { Accept: "application/json" };
  if (method !== "GET") {
    const token = readCookie("csrf_token");
    if (token) headers["X-CSRF-Token"] = decodeURIComponent(token);
  }
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  let res: Response;
  try {
    res = await fetch("/api" + path + buildQuery(opts.query), { method, headers, body, credentials: "same-origin" });
  } catch {
    throw new ApiError(0, "تعذر الاتصال بالخادم، تحقق من الشبكة");
  }
  if (res.status === 204) return undefined as T;
  const isJson = res.headers.get("content-type")?.includes("application/json");
  const data = isJson ? await res.json().catch(() => undefined) : undefined;
  if (!res.ok) {
    const err = toApiError(res.status, data?.detail);
    if (res.status === 401 && !opts.silent401) authEvents.dispatchEvent(new Event("expired"));
    if (res.status === 403 && err.message === MUST_CHANGE_PASSWORD) authEvents.dispatchEvent(new Event("must-change"));
    throw err;
  }
  return data as T;
}

/** تنزيل ملف (تصدير أو PDF) مع الإبقاء على رسالة الخطأ العربية إن فشل. */
export async function download(path: string, query?: Query): Promise<void> {
  const res = await fetch("/api" + path + buildQuery(query), { credentials: "same-origin" });
  if (!res.ok) {
    const data = await res.json().catch(() => undefined);
    if (res.status === 401) authEvents.dispatchEvent(new Event("expired"));
    throw toApiError(res.status, data?.detail);
  }
  const blob = await res.blob();
  const cd = res.headers.get("content-disposition") ?? "";
  const star = /filename\*=UTF-8''([^;]+)/i.exec(cd)?.[1];
  const plain = /filename="([^"]+)"/i.exec(cd)?.[1];
  const name = star ? decodeURIComponent(star) : plain ?? "download";
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
