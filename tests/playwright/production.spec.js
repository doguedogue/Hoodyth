const { randomBytes, randomUUID } = require("node:crypto");
const { test, expect } = require("@playwright/test");

const runId = randomUUID().replaceAll("-", "");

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
  await page.goto("/", { waitUntil: "domcontentloaded" });
});

async function registerAccount(page, { name, email, role }) {
  const password = `${randomBytes(20).toString("hex")}Aa1!`;
  await page.locator("#auth-switch").click();
  await page.locator("#auth-name").fill(name);
  await page.locator("#auth-email").fill(email);
  await page.locator("#auth-password").fill(password);
  await page.locator("#auth-role").selectOption(role);
  await page.locator("#auth-submit").click();
  await expect(page.locator("#app-view")).toBeVisible();
  return password;
}

test("production client registration and sign-in work", async ({ page }) => {
  const email = `hoodyth-e2e-client-${runId}@example.com`;
  const password = await registerAccount(page, {
    name: "Prueba Playwright Cliente",
    email,
    role: "client"
  });

  await expect(page.locator("#client-home")).toBeVisible();
  await expect(page.locator("#user-name")).toHaveText("Prueba Playwright Cliente");
  await page.locator("#logout-button").click();
  await expect(page.locator("#auth-view")).toBeVisible();
  await page.locator("#auth-switch").click();
  await page.locator("#auth-email").fill(email);
  await page.locator("#auth-password").fill(password);
  await page.locator("#auth-submit").click();

  await expect(page.locator("#client-home")).toBeVisible();
});

test("production driver registration opens the driver workspace", async ({ page }) => {
  const email = `hoodyth-e2e-driver-${runId}@example.com`;
  await registerAccount(page, {
    name: "Prueba Playwright Chofer",
    email,
    role: "driver"
  });

  await expect(page.locator("#driver-home")).toBeVisible();
  await expect(page.locator("#driver-summary")).toBeVisible();
  await expect(page.locator("#user-name")).toHaveText("Prueba Playwright Chofer");
});
