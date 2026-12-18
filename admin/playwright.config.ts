import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  workers: 1,
  timeout: 45000,
  outputDir: "../.scratch/browser-results",
  reporter: "list",
  use: {
    baseURL: process.env.AB_TEST_BASE_URL || "http://127.0.0.1:8080",
    browserName: "chromium",
    channel: "msedge",
    headless: true,
    viewport: { width: 1440, height: 1000 },
    trace: "off",
    screenshot: "only-on-failure"
  }
});
