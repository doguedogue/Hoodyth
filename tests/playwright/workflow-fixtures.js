const path = require("node:path");
const { test: base, expect } = require("@playwright/test");

const authDirectory = process.env.PLAYWRIGHT_AUTH_DIRECTORY;
const baseURL = "http://127.0.0.1:8765";
const pickup = { lat: 19.4326, lon: -99.1332 };
const destination = { lat: 19.44, lon: -99.12 };

if (!authDirectory) {
  throw new Error("PLAYWRIGHT_AUTH_DIRECTORY must be configured by playwright.config.js");
}

const test = base.extend({
  roleSessions: async ({ browser }, use) => {
    const contexts = [];
    const sessions = {
      async open(role, withGeolocation = false) {
        const context = await browser.newContext({
          baseURL,
          storageState: path.join(authDirectory, `${role}.json`),
          ...(withGeolocation
            ? {
                geolocation: { latitude: pickup.lat, longitude: pickup.lon },
                permissions: ["geolocation"]
              }
            : {})
        });
        contexts.push(context);
        await context.route("https://unpkg.com/**", (route) => route.abort());
        await context.route("https://router.project-osrm.org/**", (route) =>
          route.fulfill({
            json: {
              code: "Ok",
              routes: [{
                distance: 2000,
                duration: 600,
                geometry: {
                  type: "LineString",
                  coordinates: [
                    [pickup.lon, pickup.lat],
                    [destination.lon, destination.lat]
                  ]
                }
              }]
            }
          })
        );
        await context.addInitScript(() => {
          window.__e2eMaps = {};
          window.L = {
            map(id) {
              const handlers = {};
              const map = {
                setView() { return this; },
                on(name, handler) { handlers[name] = handler; return this; },
                fire(name, event) { handlers[name]?.(event); return this; },
                invalidateSize() { return this; },
                removeLayer() { return this; },
                fitBounds() { return this; }
              };
              window.__e2eMaps[id] = map;
              return map;
            },
            tileLayer: () => ({ addTo() { return this; } }),
            marker: () => ({
              addTo() { return this; },
              bindPopup() { return this; },
              setLatLng() { return this; }
            }),
            geoJSON: () => ({
              addTo() { return this; },
              getBounds() { return null; }
            })
          };
          Object.defineProperty(navigator, "clipboard", {
            configurable: true,
            value: {
              writeText: async (text) => { window.__e2eClipboardText = text; },
              readText: async () => window.__e2eClipboardText || ""
            }
          });
        });

        const page = await context.newPage();
        await page.goto("/");
        return { context, page };
      }
    };

    await use(sessions);
    await Promise.all(contexts.map((context) => context.close()));
  }
});

async function chooseRidePoints(page) {
  await page.evaluate(({ start, end }) => {
    const map = window.__e2eMaps.map;
    map.fire("click", { latlng: { lat: start.lat, lng: start.lon } });
    document.querySelector("#pick-destination").click();
    map.fire("click", { latlng: { lat: end.lat, lng: end.lon } });
  }, { start: pickup, end: destination });
}

async function submitRide(page, paymentMethod = "cash") {
  await page.locator("#payment-method").selectOption(paymentMethod);
  const requestButton = page.locator("#request-ride");
  await expect(requestButton).toBeEnabled({ timeout: 20_000 });
  await requestButton.click();
  await page.locator("#ride-message").getByText(/Solicitud #/).waitFor();
  const message = await page.locator("#ride-message").innerText();
  const match = message.match(/Solicitud #(\d+)/);
  if (!match) {
    throw new Error(`Could not read the created ride id from: ${message}`);
  }
  return Number(match[1]);
}

async function requestRide(page, paymentMethod = "cash") {
  await chooseRidePoints(page);
  return submitRide(page, paymentMethod);
}

async function setDriverAvailability(page, online) {
  const button = page.locator("#driver-availability");
  const isOnline = (await button.innerText()) === "Desconectarme";
  if (isOnline === online) return;
  await button.click();
  await expect(page.locator("#driver-availability-status")).toContainText(
    online ? "Conectado" : "Desconectado"
  );
}

module.exports = {
  test,
  expect,
  chooseRidePoints,
  submitRide,
  requestRide,
  setDriverAvailability
};
