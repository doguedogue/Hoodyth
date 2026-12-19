const { test, expect } = require("@playwright/test");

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

async function register(page, { name, email, role }) {
  await page.locator("#auth-switch").click();
  await page.locator("#auth-name").fill(name);
  await page.locator("#auth-email").fill(email);
  await page.locator("#auth-password").fill("playwright-test-password");
  await page.locator("#auth-role").selectOption(role);
  await page.locator("#auth-submit").click();
  await expect(page.locator("#app-view")).toBeVisible();
}

test("client can register and reach the client home", async ({ page }) => {
  await register(page, {
    name: "E2E Cliente",
    email: "new-client@playwright.test",
    role: "client"
  });

  await expect(page.locator("#user-name")).toHaveText("E2E Cliente");
  await expect(page.locator("#client-home")).toBeVisible();
  await expect(page.locator("#driver-home")).toBeHidden();
  await expect(page.locator(".admin-nav").first()).toBeHidden();
});

test("driver can register and reach the driver home", async ({ page }) => {
  await register(page, {
    name: "E2E Chofer",
    email: "new-driver@playwright.test",
    role: "driver"
  });

  await expect(page.locator("#user-name")).toHaveText("E2E Chofer");
  await expect(page.locator("#driver-home")).toBeVisible();
  await expect(page.locator("#driver-summary")).toBeVisible();
  await expect(page.locator("#client-home")).toBeHidden();
});

test("seeded admin can sign in and access admin navigation", async ({ page }) => {
  await page.locator("#auth-email").fill("admin@playwright.test");
  await page.locator("#auth-password").fill("admin-e2e-password");
  await page.locator("#auth-submit").click();

  await expect(page.locator("#admin-home")).toBeVisible();
  await expect(page.locator(".admin-nav").first()).toBeVisible();
  await expect(page.locator("#client-home")).toBeHidden();
});

test("seeded client can sign in", async ({ page }) => {
  await page.locator("#auth-email").fill("client@playwright.test");
  await page.locator("#auth-password").fill("client-e2e-password");
  await page.locator("#auth-submit").click();

  await expect(page.locator("#client-home")).toBeVisible();
  await expect(page.locator("#user-name")).toHaveText("Usuario de prueba");
});
