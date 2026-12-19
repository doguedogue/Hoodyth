const { test, expect, chooseRidePoints, submitRide, requestRide, setDriverAvailability } = require("./workflow-fixtures");
const accounts = require("./test-accounts");

test("CLIENTE | busca puntos, calcula tarifa, solicita y cancela un viaje", async ({ roleSessions }) => {
  const { page } = await roleSessions.open("client");
  await page.route(/\/api\/places\/search\?/, async (route) => {
    const query = new URL(route.request().url()).searchParams.get("query");
    const place = query.includes("recogida")
      ? { label: "Recogida de prueba", lat: 19.4326, lon: -99.1332 }
      : { label: "Destino de prueba", lat: 19.44, lon: -99.12 };
    await route.fulfill({ json: [place] });
  });

  await page.getByLabel("Buscar punto de recogida").fill("recogida e2e");
  await page.getByRole("button", { name: "Recogida de prueba" }).waitFor();
  await page.getByRole("button", { name: "Recogida de prueba" }).click();
  await page.getByLabel("Buscar destino").fill("destino e2e");
  await page.getByRole("button", { name: "Destino de prueba" }).waitFor();
  await page.getByRole("button", { name: "Destino de prueba" }).click();

  await expect(page.locator("#origin-label")).toHaveText("Recogida de prueba");
  await expect(page.locator("#destination-label")).toHaveText("Destino de prueba");
  await expect(page.locator("#estimate-price")).not.toHaveText("—", { timeout: 20_000 });
  const rideId = await submitRide(page, "cash");

  await page.locator('.nav-link[data-panel="rides-panel"]').click();
  const ride = page.locator("#rides-list .ride-card").filter({ hasText: `Viaje #${rideId}` });
  await expect(ride.locator(".status-pill")).toHaveText("Buscando chofer");
  await expect(ride.locator(`[data-cancel="${rideId}"]`)).toBeVisible();
  await ride.locator(`[data-cancel="${rideId}"]`).click();
  await expect(ride.locator(".status-pill")).toHaveText("Cancelado");
});

test("CHOFER | se conecta, recibe y rechaza una oferta", async ({ roleSessions }) => {
  const { page: driverPage } = await roleSessions.open("driver", true);
  const { page: clientPage } = await roleSessions.open("client");

  await setDriverAvailability(driverPage, true);
  const rideId = await requestRide(clientPage, "demo");
  await driverPage.locator("#refresh-rides").click();

  const offer = driverPage.locator("#available-rides .ride-card").filter({
    hasText: `Solicitud #${rideId}`
  });
  await expect(offer).toBeVisible();
  await offer.locator(`[data-decline="${rideId}"]`).click();
  await expect(driverPage.locator("#available-rides .empty-state")).toContainText("No hay solicitudes");

  await clientPage.locator('.nav-link[data-panel="rides-panel"]').click();
  const ride = clientPage.locator("#rides-list .ride-card").filter({ hasText: `Viaje #${rideId}` });
  await expect(ride.locator(".status-pill")).toHaveText("Buscando chofer");
  await ride.locator(`[data-cancel="${rideId}"]`).click();
  await expect(ride.locator(".status-pill")).toHaveText("Cancelado");
  await setDriverAvailability(driverPage, false);
});

test("CHOFER | guarda y vuelve a cargar los datos del vehículo", async ({ roleSessions }) => {
  const { page } = await roleSessions.open("driver");
  await page.locator('.nav-link[data-panel="profile-panel"]').click();

  await page.locator("#vehicle-make").fill("Nissan");
  await page.locator("#vehicle-model").fill("Versa");
  await page.locator("#vehicle-color").fill("Blanco");
  await page.locator("#vehicle-year").fill("2022");
  await page.locator("#license-plate").fill("E2E123");
  await page.locator("#driver-profile-form button[type=submit]").click();
  await expect(page.locator("#driver-profile-message")).toHaveText("Datos del vehículo guardados.");

  await page.reload();
  await page.locator('.nav-link[data-panel="profile-panel"]').click();
  await expect(page.locator("#vehicle-make")).toHaveValue("Nissan");
  await expect(page.locator("#vehicle-model")).toHaveValue("Versa");
  await expect(page.locator("#vehicle-color")).toHaveValue("Blanco");
  await expect(page.locator("#vehicle-year")).toHaveValue("2022");
  await expect(page.locator("#license-plate")).toHaveValue("E2E123");
});

test("CLIENTE | actualiza perfil, contraseña y apariencia y restaura los valores", async ({ roleSessions }) => {
  const { page } = await roleSessions.open("client");
  await page.locator('.nav-link[data-panel="profile-panel"]').click();
  const originalName = await page.locator("#profile-name").inputValue();
  const originalPhone = await page.locator("#profile-phone").inputValue();
  const originalTheme = await page.locator("#theme-mode").inputValue();

  await page.locator("#profile-name").fill("Cliente Playwright");
  await page.locator("#profile-phone").fill("55501020");
  await page.locator("#theme-mode").selectOption("dark");
  await page.locator("#profile-password").fill("e2e-temporal-password-2026!");
  await page.locator("#profile-form button[type=submit]").click();
  await expect(page.locator("#profile-message")).toHaveText("Cambios guardados correctamente.");
  await expect(page.locator("#user-name")).toHaveText("Cliente Playwright");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

  await page.reload();
  await page.locator('.nav-link[data-panel="profile-panel"]').click();
  await expect(page.locator("#profile-name")).toHaveValue("Cliente Playwright");
  await expect(page.locator("#profile-phone")).toHaveValue("55501020");
  await expect(page.locator("#theme-mode")).toHaveValue("dark");

  await page.locator("#profile-name").fill(originalName);
  await page.locator("#profile-phone").fill(originalPhone);
  await page.locator("#theme-mode").selectOption(originalTheme);
  await page.locator("#profile-password").fill(accounts.client.password);
  await page.locator("#profile-form button[type=submit]").click();
  await expect(page.locator("#profile-message")).toHaveText("Cambios guardados correctamente.");
  await expect(page.locator("#user-name")).toHaveText(originalName);
});

test("VIAJE INTEGRAL | cliente solicita, chofer completa y cobra, ambos califican y admin consulta", async ({ roleSessions }) => {
  const { page: driverPage } = await roleSessions.open("driver", true);
  const { context: clientContext, page: clientPage } = await roleSessions.open("client");

  await driverPage.locator('.nav-link[data-panel="profile-panel"]').click();
  await driverPage.locator("#vehicle-make").fill("Nissan");
  await driverPage.locator("#vehicle-model").fill("Versa");
  await driverPage.locator("#vehicle-color").fill("Blanco");
  await driverPage.locator("#vehicle-year").fill("2022");
  await driverPage.locator("#license-plate").fill("E2E123");
  await driverPage.locator("#driver-profile-form button[type=submit]").click();
  await expect(driverPage.locator("#driver-profile-message")).toHaveText("Datos del vehículo guardados.");
  await driverPage.locator('.nav-link[data-panel="home-panel"]').click();
  await setDriverAvailability(driverPage, true);

  const rideId = await requestRide(clientPage, "cash");
  await driverPage.locator("#refresh-rides").click();
  const offer = driverPage.locator("#available-rides .ride-card").filter({
    hasText: `Solicitud #${rideId}`
  });
  await expect(offer).toBeVisible();
  await offer.locator(`[data-accept="${rideId}"]`).click();

  const clientTrip = clientPage.locator("#active-trip-panel");
  await expect(clientTrip.locator(".status-pill")).toHaveText("Chofer asignado");
  await expect(clientTrip).toContainText("Nissan Versa");
  await clientTrip.locator(`[data-share]`).click();
  await expect(clientPage.locator("#toast")).toHaveText("Enlace de seguimiento copiado");
  const shareUrl = await clientPage.evaluate(() => navigator.clipboard.readText());
  expect(shareUrl).toContain("/s/");
  const sharePage = await clientContext.newPage();
  await sharePage.goto(shareUrl);
  await expect(sharePage.locator("#status")).toContainText("Chofer asignado");
  await expect(sharePage.locator("#driver")).toContainText("Nissan Versa");

  const startButton = driverPage.locator(`#active-trip-panel [data-start="${rideId}"]`);
  await expect(startButton).toBeVisible();
  await startButton.click();
  await expect(driverPage.locator("#active-trip-panel .status-pill")).toHaveText("En curso");
  await expect(clientTrip.locator(".status-pill")).toHaveText("En curso");
  await driverPage.locator("#driver-locate").click();
  await expect(driverPage.locator("#driver-location-status")).toHaveText("Ubicación compartida");

  const completeButton = driverPage.locator(`#active-trip-panel [data-complete="${rideId}"]`);
  await expect(completeButton).toBeVisible();
  await completeButton.click();
  await expect(clientTrip).toBeHidden();
  await sharePage.reload();
  await expect(sharePage.locator("#status")).toHaveText("El enlace compartido no es válido");

  await clientPage.locator('.nav-link[data-panel="rides-panel"]').click();
  const clientRide = clientPage.locator("#rides-list .ride-card").filter({ hasText: `Viaje #${rideId}` });
  await expect(clientRide.locator(".status-pill")).toHaveText("Completado");
  await clientRide.locator(`[data-rating-score="${rideId}"]`).selectOption("5");
  await clientRide.locator(`[data-rate="${rideId}"]`).click();
  await expect(clientPage.locator("#toast")).toHaveText("Gracias por calificar el viaje");
  await expect(clientRide.locator(`[data-rate="${rideId}"]`)).toHaveCount(0);

  await driverPage.locator('.nav-link[data-panel="rides-panel"]').click();
  const driverRide = driverPage.locator("#rides-list .ride-card").filter({ hasText: `Viaje #${rideId}` });
  await driverRide.locator(`[data-rating-score="${rideId}"]`).selectOption("4");
  await driverRide.locator(`[data-rate="${rideId}"]`).click();
  await expect(driverPage.locator("#toast")).toHaveText("Gracias por calificar el viaje");
  await expect(driverRide.locator(`[data-rate="${rideId}"]`)).toHaveCount(0);

  await driverPage.locator('.nav-link[data-panel="payments-panel"]').click();
  const driverPayment = driverPage.locator("#payments-list .ride-card").filter({ hasText: `Viaje #${rideId}` });
  await expect(driverPayment).toContainText("Efectivo");
  await expect(driverPayment).toContainText("Tu neto estimado (80%)");
  await driverPayment.locator(`[data-paid="${rideId}"]`).click();
  await expect(driverPayment).toContainText("Pagado");
  await expect(driverPage.locator("#payments-summary")).toContainText("TUS INGRESOS NETOS · 80%");

  await clientPage.locator('.nav-link[data-panel="payments-panel"]').click();
  const clientPayment = clientPage.locator("#payments-list .ride-card").filter({ hasText: `Viaje #${rideId}` });
  await expect(clientPayment).toContainText("Pagado");

  const { page: adminPage } = await roleSessions.open("admin");
  await adminPage.locator('.nav-link[data-panel="rides-panel"]').click();
  await expect(adminPage.locator("#rides-list .ride-card").filter({ hasText: `Viaje #${rideId}` })).toBeVisible();
  await adminPage.locator('.nav-link[data-panel="payments-panel"]').click();
  await expect(adminPage.locator("#payments-list .ride-card").filter({ hasText: `Viaje #${rideId}` })).toContainText("Pagado");

  await driverPage.locator('.nav-link[data-panel="home-panel"]').click();
  await setDriverAvailability(driverPage, false);
});

test("ADMIN | cambia rol y desactiva el acceso de una cuenta", async ({ roleSessions }) => {
  const { page } = await roleSessions.open("admin");
  await page.locator('.nav-link[data-panel="users-panel"]').click();

  const clientRow = page.locator("#users-list tbody tr").filter({
    has: page.locator(`td:first-child span.muted:text-is("${accounts.client.email}")`)
  });
  const adminRow = page.locator("#users-list tbody tr").filter({
    has: page.locator(`td:first-child span.muted:text-is("${accounts.admin.email}")`)
  });
  await expect(clientRow).toBeVisible();
  await expect(adminRow.locator(".user-role")).toBeDisabled();
  await expect(adminRow.locator(".user-active")).toBeDisabled();
  await expect(adminRow.locator("button[data-save-user]")).toBeDisabled();
  const userId = await clientRow.getAttribute("data-user-row");
  await clientRow.locator(".user-role").selectOption("driver");
  await clientRow.locator(".user-active").selectOption("false");
  await expect(clientRow.locator(".user-role")).toHaveValue("driver");
  await expect(clientRow.locator(".user-active")).toHaveValue("false");
  const responsePromise = page.waitForResponse((response) =>
    response.url().endsWith(`/api/admin/users/${userId}`)
    && response.request().method() === "PATCH"
  );
  await clientRow.locator("button[data-save-user]").click();
  const response = await responsePromise;
  expect(response.ok()).toBe(true);
  expect(response.request().postDataJSON()).toEqual({ role: "driver", active: false });
  const updatedUser = await response.json();
  expect(updatedUser.role).toBe("driver");
  expect(updatedUser.active).toBe(false);
  await expect(clientRow.locator(".user-role")).toHaveValue("driver");
  await expect(clientRow.locator(".user-active")).toHaveValue("false");
});

test("ADMIN | actualiza tarifas y tema global y restaura la configuración", async ({ roleSessions }) => {
  const { page } = await roleSessions.open("admin");
  await page.locator('.nav-link[data-panel="settings-panel"]').click();

  const original = {
    base: await page.locator("#fare-base").inputValue(),
    perKm: await page.locator("#fare-per-km").inputValue(),
    perMinute: await page.locator("#fare-per-minute").inputValue(),
    provisional: await page.locator("#pricing-provisional").isChecked(),
    palette: await page.locator("#theme-palette").inputValue()
  };
  await page.locator("#fare-base").fill("3.75");
  await page.locator("#fare-per-km").fill("1.25");
  await page.locator("#fare-per-minute").fill("0.5");
  await page.locator("#pricing-provisional").uncheck();
  await page.locator("#theme-palette").selectOption("ocean");
  await page.locator("#admin-settings-form button[type=submit]").click();
  await expect(page.locator("#admin-settings-message")).toHaveText("Configuración guardada.");
  await expect(page.locator("html")).toHaveAttribute("data-palette", "ocean");

  await page.locator("#fare-base").fill(original.base);
  await page.locator("#fare-per-km").fill(original.perKm);
  await page.locator("#fare-per-minute").fill(original.perMinute);
  await page.locator("#pricing-provisional").setChecked(original.provisional);
  await page.locator("#theme-palette").selectOption(original.palette);
  await page.locator("#admin-settings-form button[type=submit]").click();
  await expect(page.locator("#admin-settings-message")).toHaveText("Configuración guardada.");
  await expect(page.locator("html")).toHaveAttribute("data-palette", original.palette);
});
