const path = require("node:path");
const { test, expect } = require("@playwright/test");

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

const roleChecks = [
  {
    role: "admin",
    check: async (page) => {
      await expect(page.locator("#admin-home")).toBeVisible();
      await expect(page.locator(".admin-nav").first()).toBeVisible();
      await expect(page.locator("#client-home")).toBeHidden();
      await expect(page.locator("#driver-home")).toBeHidden();
    }
  },
  {
    role: "driver",
    check: async (page) => {
      await expect(page.locator("#driver-home")).toBeVisible();
      await expect(page.locator("#driver-summary")).toBeVisible();
      await expect(page.locator("#client-home")).toBeHidden();
      await expect(page.locator("#admin-home")).toBeHidden();
    }
  },
  {
    role: "client",
    check: async (page) => {
      await expect(page.locator("#client-home")).toBeVisible();
      await expect(page.locator("#user-name")).toHaveText("Usuario de prueba");
      await expect(page.locator("#driver-home")).toBeHidden();
      await expect(page.locator(".admin-nav").first()).toBeHidden();
    }
  }
];

for (const { role, check } of roleChecks) {
  test.describe(`${role} profile`, () => {
    test.use({
      storageState: path.join(authDirectory, `${role}.json`)
    });

    test(`opens the ${role} home with only its role access`, async ({ page }) => {
      await check(page);
    });
  });
}
