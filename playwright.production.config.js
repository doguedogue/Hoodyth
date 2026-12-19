const { defineConfig } = require("@playwright/test");

module.exports = defineConfig({
  testDir: "./tests/playwright",
  testMatch: "**/production.spec.js",
  fullyParallel: false,
  workers: 1,
  reporter: "list",
  timeout: 60_000,
  expect: {
    timeout: 15_000
  },
  use: {
    baseURL: "https://hoodyth.fastapicloud.dev",
    browserName: "chromium",
    headless: true
  }
});
