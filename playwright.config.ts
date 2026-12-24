import { defineConfig } from "@playwright/test";

// The tests run the real service with generated pictures. Build first: npm run build.
export default defineConfig({
  testDir: "tests/e2e",
  timeout: 45_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 2,
  forbidOnly: Boolean(process.env.CI),
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: { actionTimeout: 10_000, screenshot: "only-on-failure", acceptDownloads: true },
});
