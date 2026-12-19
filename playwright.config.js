const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { defineConfig } = require("@playwright/test");

const localPython = path.join(__dirname, ".venv", "Scripts", "python.exe");
const python = process.env.PYTHON || (fs.existsSync(localPython) ? localPython : "python");
const databasePath = path.join(os.tmpdir(), `hoodyth-playwright-${process.pid}.db`);
process.env.PLAYWRIGHT_DATABASE_PATH = databasePath;

module.exports = defineConfig({
  testDir: "./tests/playwright",
  testMatch: "**/app.spec.js",
  fullyParallel: false,
  workers: 1,
  reporter: "list",
  globalTeardown: "./tests/playwright/global-teardown.js",
  use: {
    baseURL: "http://127.0.0.1:8765",
    browserName: "chromium",
    headless: true
  },
  webServer: {
    command: `"${python}" -m uvicorn main:app --host 127.0.0.1 --port 8765 --log-level warning`,
    url: "http://127.0.0.1:8765",
    timeout: 30_000,
    reuseExistingServer: false,
    env: {
      APP_ENV: "development",
      DATABASE_PATH: databasePath,
      SECRET_KEY: "playwright-e2e-secret-key-not-for-production",
      ADMIN_EMAIL: "admin@playwright.test",
      ADMIN_PASSWORD: "admin-e2e-password",
      DRIVER_EMAIL: "driver@playwright.test",
      DRIVER_PASSWORD: "driver-e2e-password",
      USER_EMAIL: "client@playwright.test",
      USER_PASSWORD: "client-e2e-password"
    }
  }
});
