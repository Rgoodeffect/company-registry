"""مصفوفة الأدوار والصلاحيات — المصدر الوحيد للحقيقة.

مبدأ فصل المهام: الإدخال (موظف التسجيل) ≠ المراجعة (مراجع المستندات) ≠ الاعتماد (المعتمد) ≠ الإصدار (مصدر الشهادات).
مدير النظام يدير المستخدمين والإعدادات التقنية ولا يملك أي صلاحية عمل (لا اعتماد ولا إصدار).
فصل المهام على مستوى الطلب الواحد (من أدخل لا يراجع…) يُفرض في مرحلة سير العمل.
"""
from __future__ import annotations

PERMISSIONS: dict[str, str] = {
    # إدارة النظام
    "users.view": "عرض المستخدمين",
    "users.manage": "إدارة المستخدمين والأدوار",
    "settings.system": "إدارة الإعدادات التقنية",
    "settings.business": "إدارة إعدادات العمل (مدة الصلاحية، عتبات التنبيه) وتشغيل التنبيهات يدوياً",
    "audit.view": "عرض سجل التدقيق",
    # القواميس
    "categories.manage": "إدارة التصنيفات",
    "document_types.manage": "إدارة أنواع المستندات ومتطلباتها",
    # الشركات
    "companies.view": "عرض الشركات",
    "companies.create": "إضافة شركة",
    "companies.update": "تعديل بيانات شركة",
    "companies.delete": "حذف شركة (حذف منطقي) واستعادتها",
    "companies.verify": "مراجعة بيانات شركة واعتمادها، والبت في اشتباهات التكرار",
    # المستندات
    "documents.view": "عرض المستندات وتنزيلها",
    "documents.upload": "رفع مستند أو إصدار جديد منه",
    "documents.verify": "التحقق من مستند أو رفضه",
    "documents.delete": "حذف مستند (حذف منطقي؛ الإصدارات المرفوعة لا تُحذف)",
    # الطلبات
    "requests.view": "عرض طلبات التسجيل",
    "requests.create": "إنشاء طلب تسجيل وتعديله",
    "requests.review": "مراجعة الطلب (نواقص/مستوفٍ)",
    "requests.approve": "اعتماد الطلب أو رفضه",
    "requests.assign": "توزيع المهام",
    "requests.suspend": "إيقاف طلب أو إعادته",
    # الشهادات
    "certificates.view": "عرض الشهادات",
    "certificates.issue": "إصدار شهادة",
    "certificates.revoke": "إلغاء شهادة أو استبدالها",
    "certificates.download": "تنزيل ملف الشهادة",
    # التقارير والاستيراد
    "reports.view": "عرض لوحة التحكم والتقارير",
    "reports.export": "تصدير التقارير",
    "imports.run": "تشغيل الاستيراد من الجرد",
    "imports.review": "مراجعة سجلات الاستيراد واعتمادها",
}

_VIEW_ALL = ["companies.view", "documents.view", "requests.view", "certificates.view", "reports.view"]

ROLES: dict[str, dict] = {
    "system_admin": {
        "name_ar": "مدير النظام",
        "permissions": ["users.view", "users.manage", "settings.system", "audit.view",
                        "categories.manage", "document_types.manage"],
    },
    "department_manager": {
        "name_ar": "مدير الإدارة",
        "permissions": _VIEW_ALL + ["users.view", "settings.business", "requests.assign", "requests.suspend",
                                    "companies.delete", "documents.delete",
                                    "reports.export", "audit.view", "categories.manage",
                                    "document_types.manage", "certificates.download"],
    },
    "registration_clerk": {
        "name_ar": "موظف تسجيل",
        "permissions": ["companies.view", "companies.create", "companies.update", "documents.view",
                        "documents.upload", "requests.view", "requests.create", "imports.run"],
    },
    "document_reviewer": {
        "name_ar": "مراجع مستندات",
        "permissions": ["companies.view", "companies.verify", "documents.view", "documents.verify",
                        "requests.view", "requests.review", "imports.review"],
    },
    "approver": {
        "name_ar": "معتمد",
        "permissions": ["companies.view", "documents.view", "requests.view", "requests.approve",
                        "certificates.view"],
    },
    "certificate_issuer": {
        "name_ar": "مصدر شهادات",
        "permissions": ["companies.view", "requests.view", "certificates.view", "certificates.issue",
                        "certificates.revoke", "certificates.download"],
    },
    "auditor": {
        "name_ar": "قارئ/مدقق",
        "permissions": _VIEW_ALL + ["users.view", "audit.view"],
    },
}

# أزواج صلاحيات لا تُجمع في دور واحد (يُختبر في الاختبارات)
INCOMPATIBLE = [
    ("companies.create", "companies.verify"),
    ("documents.upload", "documents.verify"),
    ("requests.create", "requests.review"),
    ("requests.review", "requests.approve"),
    ("requests.approve", "certificates.issue"),
    ("requests.create", "requests.approve"),
    ("users.manage", "requests.approve"),
    ("users.manage", "certificates.issue"),
]

DEFAULT_SETTINGS: dict[str, dict] = {
    "certificate.validity_months": {
        "value": None, "scope": "business",
        "description_ar": "مدة صلاحية الشهادة بالأشهر. فارغة حتى تُعتمد رسمياً؛ الإصدار ممنوع قبل ضبطها.",
    },
    "certificate.serial_format": {
        "value": None, "scope": "business",
        "description_ar": "صيغة الرقم المتسلسل للشهادة، مثل LJOC-REG-{year}-{seq:06d}. فارغة حتى تُعتمد؛ "
                          "الإصدار ممنوع قبل ضبطها. وجود {year} يعني أن العدّ يبدأ من جديد كل سنة.",
    },
    "certificate.statement_ar": {
        "value": None, "scope": "business",
        "description_ar": "النص الرسمي المطبوع في متن الشهادة كما تعتمده الإدارة. إن بقي فارغاً تُطبع البيانات فقط.",
    },
    "certificate.verification_scope": {
        "value": "authenticated", "scope": "business",
        "description_ar": "نطاق صفحة التحقق عبر QR: authenticated (لمستخدمي المنظومة فقط) أو anonymous (لأي حامل "
                          "للرمز). تغييره يتطلب سبباً موثقاً.",
    },
    "alerts.thresholds_days": {
        "value": [90, 60, 30, 15, 7], "scope": "business",
        "description_ar": "عتبات التنبيه قبل انتهاء المستندات والشهادات (بالأيام).",
    },
    "alerts.recipient_roles": {
        "value": {"document_expiry": ["registration_clerk", "document_reviewer", "department_manager"],
                  "certificate_expiry": ["certificate_issuer", "department_manager"]},
        "scope": "business",
        "description_ar": "الأدوار التي تصلها تنبيهات انتهاء المستندات (document_expiry) والشهادات "
                          "(certificate_expiry). اقتراح مبدئي يُعتمد بقرار إداري.",
    },
    "workflow.enforce_separation_of_duties": {
        "value": True, "scope": "business",
        "description_ar": "فصل المهام على مستوى الطلب: من أدخل لا يراجع، ومن راجع لا يعتمد، ومن اعتمد لا يصدر. "
                          "تعطيله يتطلب سبباً موثقاً ويُسجَّل في التدقيق.",
    },
    "uploads.max_size_mb": {
        "value": 15, "scope": "system", "description_ar": "الحد الأقصى لحجم الملف المرفوع (ميغابايت).",
    },
}

# التصنيفات الأولية: كما وردت في عناوين أوراق الجرد، ثم ما ذكرته المتطلبات ولم يرد في الجرد.
# تُضاف مرة واحدة ولا تُستبدل تعديلات الإدارة عليها؛ اعتمادها النهائي قرار إداري (تقرير الجرد §8).
INITIAL_CATEGORIES: list[dict] = [
    {"code": "general_services", "name_ar": "خدمات عامة", "origin": "inventory"},
    {"code": "oil_services", "name_ar": "خدمات نفطية", "origin": "inventory"},
    {"code": "contracting", "name_ar": "مقاولات", "origin": "inventory"},
    {"code": "import", "name_ar": "استيراد", "origin": "inventory"},
    {"code": "insurance", "name_ar": "تأمين", "origin": "inventory"},
    {"code": "information_technology", "name_ar": "تقنية المعلومات", "origin": "inventory"},
    {"code": "security_safety", "name_ar": "الأمن والسلامة", "origin": "inventory"},
    {"code": "advertising", "name_ar": "الدعاية والإعلان", "origin": "inventory"},
    {"code": "training", "name_ar": "التدريب", "origin": "inventory"},
    {"code": "inspection", "name_ar": "التفتيش", "origin": "inventory"},
    {"code": "family_services", "name_ar": "الخدمات العائلية", "origin": "prompt"},
]

# أنواع المستندات الأولية: فقط ما ذُكر صراحة في ملاحظات الجرد («عدا الرخصة»، «رخصة / وسجل تجاري»،
# «سارية الصلاحية»). بقية الأنواع، وقائمة المستندات المطلوبة لكل تصنيف، تضيفها الإدارة (قرار إداري §4.4).
INITIAL_DOCUMENT_TYPES: list[dict] = [
    {"code": "commercial_register", "name_ar": "السجل التجاري", "origin": "inventory", "has_expiry": True,
     "has_number": True},
    {"code": "license", "name_ar": "الرخصة", "origin": "inventory", "has_expiry": True, "has_number": True,
     "description_ar": "وردت في الجرد بلفظ «الرخصة» دون تحديد نوعها؛ تُسمّى بدقة بقرار إداري"},
]
