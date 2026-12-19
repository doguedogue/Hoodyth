const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { defineConfig } = require("@playwright/test");
const accounts = require("./tests/playwright/test-accounts");

const localPython = path.join(__dirname, ".venv", "Scripts", "python.exe");
const python = process.env.PYTHON || (fs.existsSync(localPython) ? localPython : "python");
const testServer = path.join(__dirname, "tests", "playwright", "run_server.py");
const databasePath = process.env.PLAYWRIGHT_DATABASE_PATH
  || path.join(os.tmpdir(), `hoodyth-playwright-${process.pid}.db`);
const authDirectory = process.env.PLAYWRIGHT_AUTH_DIRECTORY
  || path.join(os.tmpdir(), `hoodyth-playwright-${process.pid}-auth`);
process.env.PLAYWRIGHT_DATABASE_PATH = databasePath;
process.env.PLAYWRIGHT_AUTH_DIRECTORY = authDirectory;

module.exports = defineConfig({
  testDir: "./tests/playwright",
  fullyParallel: false,
  workers: 1,
  reporter: "list",
  globalTeardown: "./tests/playwright/global-teardown.js",
  use: {
    baseURL: "http://127.0.0.1:8765",
    browserName: "chromium",
    headless: true
  },
  projects: [
    {
      name: "auth",
      testMatch: "**/auth.setup.js"
    },
    {
      name: "registration",
      testMatch: "**/app.spec.js",
      dependencies: ["auth"]
    },
    {
      name: "roles",
      testMatch: "**/roles.spec.js",
      dependencies: ["auth"]
    },
    {
      name: "workflows",
      testMatch: "**/workflows.spec.js",
      dependencies: ["auth"]
    }
  ],
  webServer: {
    command: `"${python}" "${testServer}"`,
    url: "http://127.0.0.1:8765",
    timeout: 30_000,
    reuseExistingServer: false,
    env: {
      APP_ENV: "development",
      DATABASE_PATH: databasePath,
      SECRET_KEY: "playwright-e2e-secret-key-not-for-production",
      ADMIN_EMAIL: accounts.admin.email,
      ADMIN_PASSWORD: accounts.admin.password,
      DRIVER_EMAIL: accounts.driver.email,
      DRIVER_PASSWORD: accounts.driver.password,
      USER_EMAIL: accounts.client.email,
      USER_PASSWORD: accounts.client.password
    }
  }
});
