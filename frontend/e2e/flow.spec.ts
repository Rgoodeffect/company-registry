import { expect, test, type Browser, type Page } from "@playwright/test";

const PASSWORD = "E2e-Passw0rd!x";
const PDF = Buffer.from("%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n");
const STAMP = Date.now().toString().slice(-6);
const COMPANY = `مؤسسة الواحة ${STAMP} للخدمات النفطية`;
const REASON = "قرار المدير العام رقم 12/2026";

test.describe.configure({ mode: "serial" });

const pageErrors: string[] = [];
function watch(page: Page) {
  page.on("pageerror", (e) => pageErrors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error" && /Content Security Policy/i.test(m.text())) pageErrors.push(m.text()); });
}
test.beforeEach(({ page }) => watch(page));
test.afterAll(() => expect(pageErrors, "أخطاء صفحة أو انتهاكات CSP").toEqual([]));

async function loginAs(browser: Browser, username: string): Promise<Page> {
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
  const page = await ctx.newPage();
  watch(page);
  await page.goto("/login");
  await page.getByLabel("اسم المستخدم").fill(username);
  await page.getByLabel("كلمة المرور", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "دخول" }).click();
  await expect(page.getByRole("navigation", { name: "القائمة الرئيسية" })).toBeVisible();
  return page;
}

function future(days: number): string {
  const d = new Date(Date.now() + days * 86400_000);
  return d.toISOString().slice(0, 10);
}

test("login errors are shown in Arabic and protected pages redirect to login", async ({ page }) => {
  await page.goto("/companies");
  await expect(page).toHaveURL(/\/login\?next=%2Fcompanies/);
  await page.getByLabel("اسم المستخدم").fill("registration-clerk");
  await page.getByLabel("كلمة المرور", { exact: true }).fill("wrong-password");
  await page.getByRole("button", { name: "دخول" }).click();
  await expect(page.getByRole("alert")).toContainText("اسم المستخدم أو كلمة المرور غير صحيحة");
  await page.getByLabel("كلمة المرور", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "دخول" }).click();
  await expect(page).toHaveURL(/\/companies$/);
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
});

test("temporary password must be changed before anything else", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("اسم المستخدم").fill("new-clerk");
  await page.getByLabel("كلمة المرور", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "دخول" }).click();
  await expect(page).toHaveURL(/\/change-password/);
  await page.goto("/companies");
  await expect(page).toHaveURL(/\/change-password/);
  await page.getByLabel("كلمة المرور الحالية").fill(PASSWORD);
  await page.getByLabel("كلمة المرور الجديدة", { exact: true }).fill("Brand-New-Passw0rd!");
  await page.getByLabel("تأكيد كلمة المرور الجديدة").fill("Brand-New-Passw0rd!");
  await page.getByRole("button", { name: "حفظ" }).click();
  await expect(page.getByRole("heading", { name: /مرحباً/ })).toBeVisible();
});

test("navigation follows permissions", async ({ browser }) => {
  const clerk = await loginAs(browser, "registration-clerk");
  const nav = clerk.getByRole("navigation", { name: "القائمة الرئيسية" });
  await expect(nav.getByRole("link", { name: "الشركات" })).toBeVisible();
  await expect(nav.getByRole("link", { name: "التقارير" })).toHaveCount(0);
  await expect(nav.getByRole("link", { name: "سجل التدقيق" })).toHaveCount(0);
  await expect(nav.getByRole("link", { name: "الشهادات" })).toHaveCount(0);
  await clerk.goto("/admin/audit");
  await expect(clerk.getByText("لا تملك صلاحية عرض هذه الصفحة")).toBeVisible();
  const admin = await loginAs(browser, "system-admin");
  await expect(admin.getByRole("link", { name: "سجل التدقيق" })).toBeVisible();
  await expect(admin.getByRole("link", { name: "الشركات" })).toHaveCount(0);
});

test("full flow: company → document → request → approval → certificate", async ({ browser }) => {
  // الإدارة: مدة الصلاحية وصيغة الرقم (بسبب موثق)، ومتطلب الرخصة لتصنيف الخدمات النفطية
  const manager = await loginAs(browser, "department-manager");
  await manager.goto("/admin/settings");
  for (const [title, value] of [["مدة صلاحية الشهادة", "12"], ["صيغة الرقم المتسلسل", "LJOC-REG-{year}-{seq:06d}"]]) {
    await manager.getByRole("row", { name: new RegExp(title) }).getByRole("button", { name: "تعديل" }).click();
    const dlg = manager.getByRole("dialog");
    await dlg.getByLabel("القيمة").fill(value);
    await expect(dlg.getByRole("button", { name: "حفظ" })).toBeDisabled(); // السبب الموثق إلزامي
    await dlg.getByLabel("السبب الموثق").fill(REASON);
    await dlg.getByRole("button", { name: "حفظ" }).click();
    await expect(dlg).toBeHidden();
  }
  await expect(manager.getByRole("row", { name: /مدة صلاحية الشهادة/ })).toContainText("12");
  await manager.goto("/admin/categories");
  await manager.getByRole("row", { name: /خدمات نفطية/ }).getByRole("button", { name: "المستندات المطلوبة" }).click();
  await manager.getByRole("dialog").getByLabel("الرخصة").selectOption("mandatory");
  await manager.getByRole("dialog").getByRole("button", { name: "حفظ" }).click();
  await expect(manager.getByRole("dialog")).toBeHidden();

  // موظف التسجيل: شركة + مستند
  const clerk = await loginAs(browser, "registration-clerk");
  await clerk.goto("/companies/new");
  await clerk.getByLabel("الاسم القانوني").fill(COMPANY);
  await clerk.getByLabel("رقم الملف الداخلي").fill(`F-${STAMP}`);
  await clerk.getByLabel("المدينة").fill("طرابلس");
  await clerk.getByLabel("هاتف 1").fill("091-234 5678");
  await clerk.getByLabel("خدمات نفطية").check();
  await clerk.getByRole("button", { name: "حفظ" }).click();
  await expect(clerk.getByRole("heading", { name: COMPANY })).toBeVisible();
  await expect(clerk.getByText("091-234 5678")).toBeVisible(); // الهاتف كما أُدخل
  const companyUrl = clerk.url();
  await clerk.getByRole("tab", { name: "المستندات" }).click();
  await clerk.getByRole("row", { name: /الرخصة/ }).getByRole("button", { name: "إضافة" }).click();
  const up = clerk.getByRole("dialog");
  await up.getByLabel("رقم المستند").fill(`LIC-${STAMP}`);
  await up.getByLabel("تاريخ الانتهاء").fill(future(400));
  await up.getByLabel("الملف").setInputFiles({ name: "رخصة.pdf", mimeType: "application/pdf", buffer: PDF });
  await up.getByRole("button", { name: "رفع" }).click();
  await expect(up).toBeHidden();
  await expect(clerk.getByText("قيد المراجعة").first()).toBeVisible();
  // الملف الخطر يُرفض برسالة عربية
  await clerk.getByRole("button", { name: "+ إضافة مستند" }).click();
  const bad = clerk.getByRole("dialog");
  await bad.getByLabel("نوع المستند").selectOption({ label: "السجل التجاري" });
  await bad.getByLabel("الملف").setInputFiles({ name: "x.pdf", mimeType: "application/pdf", buffer: Buffer.from("MZ\x90\x00 executable") });
  await bad.getByRole("button", { name: "رفع" }).click();
  await expect(bad.getByRole("alert")).toBeVisible();
  await bad.getByRole("button", { name: "إلغاء" }).click();

  // مراجع المستندات: تحقق المستند واعتماد بيانات الشركة
  const reviewer = await loginAs(browser, "document-reviewer");
  await reviewer.goto(companyUrl);
  await reviewer.getByRole("tab", { name: "المستندات" }).click();
  await reviewer.getByRole("button", { name: "تحقق", exact: true }).click();
  await reviewer.getByRole("dialog").getByRole("button", { name: "تحقق" }).click();
  await expect(reviewer.getByText("ساري").first()).toBeVisible();
  await reviewer.getByRole("button", { name: "اعتماد البيانات" }).click();
  await reviewer.getByRole("dialog").getByRole("button", { name: "اعتماد" }).click();
  await expect(reviewer.getByText("معتمدة البيانات")).toBeVisible();

  // طلب التسجيل
  await clerk.goto(companyUrl);
  await clerk.getByRole("button", { name: "+ طلب تسجيل" }).click();
  await clerk.getByRole("dialog").getByRole("button", { name: "إنشاء الطلب" }).click();
  await expect(clerk.getByRole("heading", { name: /طلب REQ-/ })).toBeVisible();
  const requestUrl = clerk.url();
  await clerk.getByRole("button", { name: "إحالة للمراجعة" }).click();
  await clerk.getByRole("dialog").getByRole("button", { name: "إحالة للمراجعة" }).click();
  await expect(clerk.getByText("قيد المراجعة").first()).toBeVisible();

  await reviewer.goto(requestUrl);
  await reviewer.getByLabel("مستوفٍ: الرخصة").click(); // الحالة تتبع رد الخادم
  await expect(reviewer.getByLabel("مستوفٍ: الرخصة")).toBeChecked();
  await reviewer.getByRole("button", { name: "مستوفٍ" }).click();
  await reviewer.getByRole("dialog").getByRole("button", { name: "مستوفٍ" }).click();

  // المعتمد
  const approver = await loginAs(browser, "approver");
  await approver.goto(requestUrl);
  await approver.getByRole("button", { name: "اعتماد" }).click();
  await approver.getByRole("dialog").getByRole("button", { name: "اعتماد" }).click();
  await expect(approver.getByText("معتمد").first()).toBeVisible();
  await expect(approver.getByRole("button", { name: "إصدار الشهادة" })).toHaveCount(0); // من اعتمد لا يصدر

  // مصدر الشهادات
  const issuer = await loginAs(browser, "certificate-issuer");
  await issuer.goto(requestUrl);
  await issuer.getByRole("button", { name: "إصدار الشهادة" }).click();
  await issuer.getByRole("dialog").getByRole("button", { name: "إصدار" }).click();
  await expect(issuer.getByRole("heading", { name: /شهادة LJOC-REG-\d{4}-\d{6}/ })).toBeVisible();
  await expect(issuer.getByText("سارية").first()).toBeVisible();
  const [dl] = await Promise.all([issuer.waitForEvent("download"), issuer.getByRole("link", { name: "تنزيل PDF" }).click()]);
  expect(dl.suggestedFilename()).toMatch(/^certificate-LJOC-REG-\d{4}-\d{6}\.pdf$/);
  const stream = await dl.createReadStream();
  const chunks: Buffer[] = [];
  for await (const c of stream) chunks.push(c as Buffer);
  expect(Buffer.concat(chunks).subarray(0, 5).toString()).toBe("%PDF-");

  // لوحة التحكم والبحث والتقارير
  await manager.goto("/");
  await expect(manager.getByText("شهادة سارية")).toBeVisible();
  await manager.getByLabel("بحث سريع").fill(`الواحه ${STAMP}`); // تطبيع: ه بدل ة
  await manager.getByLabel("بحث سريع").press("Enter");
  await expect(manager.getByRole("link", { name: COMPANY })).toBeVisible();
  await manager.goto("/reports");
  await manager.getByLabel("التقرير").selectOption({ label: "سجل الشركات" });
  await manager.getByLabel("نص البحث").fill(STAMP);
  await manager.getByRole("button", { name: "معاينة" }).click();
  await expect(manager.getByRole("cell", { name: COMPANY })).toBeVisible();
  const [csv] = await Promise.all([manager.waitForEvent("download"), manager.getByRole("button", { name: "تصدير CSV" }).click()]);
  expect(csv.suggestedFilename()).toMatch(/^سجل الشركات-\d{8}-\d{4}\.csv$/);
  const [xlsx] = await Promise.all([manager.waitForEvent("download"), manager.getByRole("button", { name: "تصدير Excel" }).click()]);
  expect(xlsx.suggestedFilename()).toMatch(/\.xlsx$/);
});

test("duplicates are flagged, never merged, and resolved by a reviewer", async ({ browser }) => {
  const clerk = await loginAs(browser, "registration-clerk");
  const name = `شركة النخلة ${STAMP} للتوريدات`;
  for (let i = 0; i < 2; i++) {
    await clerk.goto("/companies/new");
    await clerk.getByLabel("الاسم القانوني").fill(name);
    await clerk.getByRole("button", { name: "حفظ" }).click();
    await expect(clerk.getByRole("heading", { name })).toBeVisible();
  }
  await expect(clerk.getByText("اشتباه تكرار — لم يُدمج أي سجل")).toBeVisible();
  const reviewer = await loginAs(browser, "document-reviewer");
  await reviewer.goto("/duplicates");
  const row = reviewer.getByRole("row", { name: new RegExp(name) }).first();
  await row.getByRole("button", { name: "البت" }).click();
  const dlg = reviewer.getByRole("dialog");
  await dlg.getByLabel("القرار").selectOption("not_duplicate");
  await dlg.getByLabel("التعليل").fill("فرعان مختلفان بسجلين تجاريين");
  await dlg.getByRole("button", { name: "حفظ القرار" }).click();
  await expect(dlg).toBeHidden();
});

test("verify page: unknown token and login-only scope", async ({ browser, page }) => {
  await page.goto("/verify/abcdefghijklmnopqrstuvwxyz0123456789");
  await expect(page.getByText("التحقق متاح لمستخدمي المنظومة فقط")).toBeVisible();
  const auditor = await loginAs(browser, "auditor");
  await auditor.goto("/verify/abcdefghijklmnopqrstuvwxyz0123456789");
  await expect(auditor.getByText("لا توجد شهادة بهذا الرمز")).toBeVisible();
});

test("notifications and audit chain", async ({ browser }) => {
  const manager = await loginAs(browser, "department-manager");
  await manager.goto("/notifications");
  await manager.getByRole("button", { name: "تشغيل الفحص الآن" }).click();
  await expect(manager.getByText(/شُغّلت المهمة/)).toBeVisible();
  await manager.goto("/admin/audit");
  await manager.getByRole("button", { name: "التحقق من سلامة السلسلة" }).click();
  await expect(manager.getByText(/السلسلة سليمة/)).toBeVisible();
});
