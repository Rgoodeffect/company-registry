import { describe, expect, it } from "vitest";
import type { Company } from "../api/types";
import { buildPayload, toForm } from "./CompanyFormPage";

const company = {
  id: "c1", legal_name: "شركة الواحه للخدمات", trade_name: null, name_as_source: "شركة الواحه للخدمات", file_no: "F-1",
  commercial_reg_no: null, tax_no: null, legal_form: null, activity: null, city: "طرابلس", address: null, email: null,
  authorized_person: null, source_document: "قائمة الجرد", source_ref: null, source_page: 3,
  phones: [{ id: "p1", number_raw: "091-234 5678", position: 1 }], categories: [{ id: "k1", name_ar: "خدمات نفطية" }],
  primary_category_id: "k1", needs_human_review: true, review_reasons: ["الاسم بخط اليد"], notes: null, historical_note: "تجديد جميع المستندات",
} as unknown as Company;

describe("buildPayload", () => {
  it("on create sends every field, with empty text as null", () => {
    const f = toForm();
    f.text.legal_name = "  شركة جديدة ";
    f.phones = ["0912345678", "  "];
    const p = buildPayload(f);
    expect(p.legal_name).toBe("شركة جديدة");
    expect(p.trade_name).toBeNull();
    expect(p.phones).toEqual(["0912345678"]);
    expect(p.needs_human_review).toBe(true); // يُعلَّم للمراجعة البشرية افتراضياً
    expect(p.source_page).toBeNull();
  });
  it("on edit sends only what changed", () => {
    const original = toForm(company);
    const f = toForm(company);
    expect(buildPayload(f, original)).toEqual({});
    f.text.city = "بنغازي";
    f.review_reasons = "الاسم بخط اليد\n\nرقم الهاتف غير واضح";
    expect(buildPayload(f, original)).toEqual({ city: "بنغازي", review_reasons: ["الاسم بخط اليد", "رقم الهاتف غير واضح"] });
  });
  it("keeps names and phone numbers exactly as written", () => {
    const f = toForm(company);
    expect(f.text.name_as_source).toBe("شركة الواحه للخدمات");
    expect(f.phones).toEqual(["091-234 5678"]);
    expect(buildPayload(f).phones).toEqual(["091-234 5678"]);
  });
});
