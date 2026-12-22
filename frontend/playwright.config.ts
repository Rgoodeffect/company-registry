import { defineConfig } from "@playwright/test";

// يتطلب: الخادم الخلفي على 8000 (قاعدة اختبار مهيأة بـ e2e/seed.py) و vite preview على 4173.
// انظر README: «اختبارات الواجهة».
export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:4173",
    locale: "ar-LY",
    timezoneId: "Africa/Tripoli",
    acceptDownloads: true,
    trace: "off",
    // عند التشغيل خلف nginx بشهادة ذاتية التوقيع (E2E_BASE_URL=https://localhost:18443)
    ignoreHTTPSErrors: Boolean(process.env.E2E_BASE_URL),
  },
});
