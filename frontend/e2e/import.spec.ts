import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test, type Browser, type Page } from "@playwright/test";

const PASSWORD = "E2e-Passw0rd!x";
const STAGING = readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), "../../data/inventory/inventory_staging.json"));
const file = { name: "inventory_staging.json", mimeType: "application/json", buffer: STAGING };

test.describe.configure({ mode: "serial" });

async function loginAs(browser: Browser, username: string): Promise<Page> {
  const page = await (await browser.newContext({ ignoreHTTPSErrors: true })).newPage();
  page.on("pageerror", (e) => { throw e; });
  await page.goto("/login");
  await page.getByLabel("اسم المستخدم").fill(username);
  await page.getByLabel("كلمة المرور", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "دخول" }).click();
  await expect(page.getByRole("navigation", { name: "القائمة الرئيسية" })).toBeVisible();
  return page;
}

test("import the real inventory: preview, documented decisions, review queue", async ({ browser }) => {
  const clerk = await loginAs(browser, "registration-clerk");
  await clerk.getByRole("link", { name: "الاستيراد من الجرد" }).click();
  await clerk.getByRole("link", { name: "استيراد جديد" }).click();
  await clerk.getByLabel("ملف الجرد (inventory_staging.json)").setInputFiles(file);
  await clerk.getByRole("button", { name: "معاينة" }).click();

  // أعداد تقرير الجرد: 304 نشطة، 4 مشطوبة، 69 في قائمة غير المسجلين بانتظار قرار
  const stat = (label: string) => clerk.locator(".stat", { hasText: label }).locator(".num");
  await expect(stat("تُنشأ منها شركات")).toHaveText("304");
  await expect(stat("مشطوبة في الأصل")).toHaveText("4");
  await expect(stat("قائمة غير المسجلة")).toHaveText("69");

  // ربط عنوان «تأمين» بالتصنيف يتطلب مرجع قرار، والتنفيذ ينتظر إعادة المعاينة
  await clerk.getByLabel("تصنيف تأمين").selectOption({ label: "تأمين" });
  const run = clerk.getByRole("button", { name: /^تنفيذ/ });
  await expect(run).toBeDisabled();
  await clerk.getByLabel("مرجع قرار اعتماد التصنيفات").fill("قرار مدير الإدارة رقم 7/2026");
  await clerk.getByRole("button", { name: "إعادة المعاينة" }).click();
  await expect(clerk.getByText("غيّرت الخيارات بعد المعاينة")).toHaveCount(0);
  await clerk.getByLabel("تصفية حسب النتيجة").selectOption("skipped_struck");
  await expect(clerk.getByRole("cell", { name: "INV-149" })).toBeVisible();
  await run.click();

  await expect(clerk.getByRole("heading", { name: "دفعة استيراد" })).toBeVisible();
  await expect(stat("بتصنيف معتمد")).toHaveText("26");
  await expect(clerk.getByText("لم تُستورد (بانتظار قرار إداري)")).toBeVisible();
  const batchUrl = clerk.url();

  // إعادة الاستيراد لا تُنشئ شيئاً
  await clerk.goto("/imports/new");
  await clerk.getByLabel("ملف الجرد (inventory_staging.json)").setInputFiles(file);
  await clerk.getByRole("button", { name: "معاينة" }).click();
  await expect(stat("مستوردة سابقاً")).toHaveText("304");
  await expect(clerk.getByRole("button", { name: /^تنفيذ/ })).toBeDisabled();

  // المراجع: طابور المراجعة، فاعتماد شركة بعد مطابقتها
  const reviewer = await loginAs(browser, "document-reviewer");
  await reviewer.goto(batchUrl);
  const queue = reviewer.getByLabel("طابور المراجعة (لم تُعتمد بعد)");
  await queue.click(); // الفلتر في عنوان الصفحة: يتغير بعد انتقال react-router
  await expect(queue).toBeChecked();
  await expect(reviewer).toHaveURL(/queue=true/);
  await reviewer.getByLabel("بحث", { exact: true }).fill("INV-003");
  const row = reviewer.getByRole("row", { name: /INV-003/ });
  await expect(row).toContainText("القافلة");
  await row.getByRole("link", { name: "القافلة" }).click();
  await expect(reviewer.getByText("0214626930")).toBeVisible(); // الصفر الأول باقٍ
  await expect(reviewer.getByText("تجديد جميع المستندات", { exact: true })).toBeVisible();
});
