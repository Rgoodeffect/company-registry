export const RECORD_STATUS: Record<string, string> = { pending_review: "بانتظار المراجعة", verified: "معتمدة البيانات" };

export const DUP_REASON: Record<string, string> = {
  same_name: "الاسم نفسه", similar_name: "اسم مشابه", same_phone: "رقم الهاتف نفسه",
  same_commercial_reg_no: "رقم السجل التجاري نفسه", same_tax_no: "الرقم الضريبي نفسه",
};
export const DUP_STATUS: Record<string, string> = { open: "مفتوح", not_duplicate: "ليس تكراراً", confirmed_duplicate: "تكرار مؤكد" };

export const DOC_STATUS: Record<string, string> = {
  not_attached: "غير مرفق", rejected: "مرفوض", pending_review: "قيد المراجعة", expiry_unset: "غير محدد",
  expired: "منتهٍ", expiring_soon: "ينتهي قريباً", valid: "ساري",
};

export const REQUEST_STATUS: Record<string, string> = {
  new: "جديد", under_review: "قيد المراجعة", deficient: "نواقص", complete: "مستوفٍ", approved: "معتمد",
  rejected: "مرفوض", suspended: "موقوف", certificate_issued: "شهادة صادرة",
};
export const REQUEST_TYPE: Record<string, string> = { new: "تسجيل جديد", renewal: "تجديد" };

export const ACTION_LABEL: Record<string, string> = {
  create: "إنشاء الطلب", submit: "إحالة للمراجعة", mark_deficient: "تسجيل نواقص", mark_complete: "مستوفٍ",
  return_to_review: "إعادة للمراجعة", approve: "اعتماد", reject: "رفض", suspend: "إيقاف", resume: "استئناف",
  assign: "إسناد", checklist: "تحديث قائمة التحقق", update: "تعديل", issue_certificate: "إصدار الشهادة",
  replace_certificate: "استبدال الشهادة", revoke_certificate: "إلغاء الشهادة",
};
/** الإجراءات التي يُلزم فيها الخادم بتعليل (يُطلب في الواجهة أيضاً). */
export const ACTION_NEEDS_COMMENT = new Set(["mark_deficient", "reject", "suspend", "resume", "return_to_review"]);
export const ACTION_DANGER = new Set(["reject", "suspend"]);

export const CERT_STATUS: Record<string, string> = { valid: "سارية", expired: "منتهية", revoked: "ملغاة", replaced: "مستبدلة" };

export const SCAN_STATUS: Record<string, string> = { clean: "سليم", skipped: "لم يُفحص", infected: "مصاب" };

/** لون الشارة حسب الحالة */
export const IMPORT_OUTCOME: Record<string, string> = {
  imported: "أُنشئت شركة", skipped_struck: "مشطوب في الأصل", skipped_unregistered: "بانتظار قرار (غير المسجلة)",
  skipped_already_imported: "مستورد سابقاً", error: "خطأ في السطر",
};
const OUTCOME_TONE: Record<string, "ok" | "warn" | "bad" | "info" | "muted"> = {
  imported: "ok", skipped_unregistered: "warn", skipped_struck: "muted", skipped_already_imported: "info", error: "bad",
};
export function outcomeTone(o: string) { return OUTCOME_TONE[o] ?? "muted"; }

export function tone(status: string): "ok" | "warn" | "bad" | "info" | "muted" {
  if (["valid", "verified", "approved", "certificate_issued", "complete", "succeeded", "not_duplicate"].includes(status)) return "ok";
  if (["expiring_soon", "pending_review", "deficient", "under_review", "expiry_unset", "suspended", "open", "running"].includes(status)) return "warn";
  if (["expired", "rejected", "revoked", "not_attached", "failed", "confirmed_duplicate", "infected"].includes(status)) return "bad";
  if (["replaced", "new"].includes(status)) return "info";
  return "muted";
}
