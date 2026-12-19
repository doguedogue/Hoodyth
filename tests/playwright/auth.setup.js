const fs = require("node:fs");
const path = require("node:path");
const { test, expect } = require("@playwright/test");
const accounts = require("./test-accounts");

const authDirectory = process.env.PLAYWRIGHT_AUTH_DIRECTORY;
if (!authDirectory) {
  throw new Error("PLAYWRIGHT_AUTH_DIRECTORY must be configured by playwright.config.js");
}

test.beforeEach(async ({ page }) => {
  await page.route("https://unpkg.com/**", (route) => route.abort());
  await page.addInitScript(() => {
    window.L = {
      map: () => ({
        setView() { return this; },
        on() { return this; },
        invalidateSize() { return this; },
        removeLayer() { return this; }
      }),
      tileLayer: () => ({ addTo() { return this; } })
    };
  });
  await page.goto("/");
});

for (const [role, account] of Object.entries(accounts)) {
  test(`authenticate the seeded ${role} profile once`, async ({ page }) => {
    await page.locator("#auth-email").fill(account.email);
    await page.locator("#auth-password").fill(account.password);
    await page.locator("#auth-submit").click();
    await expect(page.locator("#app-view")).toBeVisible();

    fs.mkdirSync(authDirectory, { recursive: true });
    await page.context().storageState({
      path: path.join(authDirectory, `${role}.json`)
    });
  });
}
