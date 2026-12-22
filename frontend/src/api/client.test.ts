import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, authEvents, buildQuery, MUST_CHANGE_PASSWORD, readCookie, toApiError } from "./client";

function respond(status: number, body?: unknown) {
  return vi.fn().mockResolvedValue(new Response(body === undefined ? null : JSON.stringify(body), {
    status, headers: { "Content-Type": "application/json" },
  }));
}

afterEach(() => {
  vi.unstubAllGlobals();
  document.cookie = "csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
});

describe("buildQuery", () => {
  it("skips empty values and encodes Arabic", () => {
    expect(buildQuery({ q: "الواحة", status: "", page: 2, x: undefined, y: null })).toBe("?q=%D8%A7%D9%84%D9%88%D8%A7%D8%AD%D8%A9&page=2");
    expect(buildQuery({})).toBe("");
    expect(buildQuery({ flag: false })).toBe("?flag=false");
  });
});

describe("toApiError", () => {
  it("uses a plain detail string as the message", () => {
    const e = toApiError(409, "لا يُعدَّل الطلب إلا وهو «جديد»");
    expect(e).toBeInstanceOf(ApiError);
    expect(e.message).toBe("لا يُعدَّل الطلب إلا وهو «جديد»");
    expect(e.status).toBe(409);
  });
  it("maps FastAPI validation errors to fields without body/query prefixes", () => {
    const e = toApiError(422, [{ loc: ["body", "legal_name"], msg: "الحقل مطلوب" }, { field: "phones.0", message: "رقم غير صالح" }]);
    expect(e.message).toBe("تحقق من البيانات المدخلة");
    expect(e.fields).toEqual([{ field: "legal_name", message: "الحقل مطلوب" }, { field: "phones.0", message: "رقم غير صالح" }]);
    expect(e.problems).toEqual(["legal_name: الحقل مطلوب", "phones.0: رقم غير صالح"]);
  });
  it("keeps readiness problems from structured details", () => {
    const e = toApiError(409, { message: "الطلب غير جاهز", problems: ["الرخصة منتهية"] });
    expect(e.message).toBe("الطلب غير جاهز");
    expect(e.problems).toEqual(["الرخصة منتهية"]);
  });
  it("falls back to an Arabic message per status", () => {
    expect(toApiError(403, undefined).message).toBe("لا تملك صلاحية تنفيذ هذا الإجراء");
    expect(toApiError(502, undefined).message).toBe("حدث خطأ في الخادم، حاول لاحقاً");
  });
});

describe("api", () => {
  it("sends the CSRF token on writes but not on reads", async () => {
    document.cookie = "csrf_token=abc123; path=/";
    expect(readCookie("csrf_token")).toBe("abc123");
    const f = respond(200, { ok: true });
    vi.stubGlobal("fetch", f);
    await api("/companies", { body: { legal_name: "س" } });
    await api("/companies", { query: { q: "س" } });
    const [url1, init1] = f.mock.calls[0];
    expect(url1).toBe("/api/companies");
    expect(init1.method).toBe("POST");
    expect(init1.headers["X-CSRF-Token"]).toBe("abc123");
    expect(init1.headers["Content-Type"]).toBe("application/json");
    expect(JSON.parse(init1.body)).toEqual({ legal_name: "س" });
    const [url2, init2] = f.mock.calls[1];
    expect(url2).toBe("/api/companies?q=%D8%B3");
    expect(init2.method).toBe("GET");
    expect(init2.headers["X-CSRF-Token"]).toBeUndefined();
  });
  it("returns undefined for 204", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 204 })));
    await expect(api("/users/1", { method: "DELETE" })).resolves.toBeUndefined();
  });
  it("throws ApiError and announces an expired session on 401", async () => {
    vi.stubGlobal("fetch", respond(401, { detail: "انتهت الجلسة" }));
    const seen = vi.fn();
    authEvents.addEventListener("expired", seen);
    await expect(api("/companies")).rejects.toMatchObject({ status: 401, message: "انتهت الجلسة" });
    expect(seen).toHaveBeenCalledTimes(1);
    authEvents.removeEventListener("expired", seen);
  });
  it("stays silent on 401 when asked (startup /auth/me)", async () => {
    vi.stubGlobal("fetch", respond(401, { detail: "غير مسجل" }));
    const seen = vi.fn();
    authEvents.addEventListener("expired", seen);
    await expect(api("/auth/me", { silent401: true })).rejects.toBeInstanceOf(ApiError);
    expect(seen).not.toHaveBeenCalled();
    authEvents.removeEventListener("expired", seen);
  });
  it("announces a forced password change", async () => {
    vi.stubGlobal("fetch", respond(403, { detail: MUST_CHANGE_PASSWORD }));
    const seen = vi.fn();
    authEvents.addEventListener("must-change", seen);
    await expect(api("/companies")).rejects.toMatchObject({ status: 403 });
    expect(seen).toHaveBeenCalledTimes(1);
    authEvents.removeEventListener("must-change", seen);
  });
});
