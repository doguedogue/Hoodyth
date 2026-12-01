const API = "";
const state = {
  token: localStorage.getItem("ruta_token"),
  user: null,
  authMode: "login",
  map: null,
  markers: [],
  routeLayers: [],
  origin: null,
  destination: null,
  selection: "origin",
  driverMap: null,
  driverMarkers: [],
  driverRouteLayers: [],
  activeRideId: null,
  routeCache: new Map(),
  locationWatch: null,
  locationHeartbeat: null,
  pollTimer: null
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];
const money = (amount) => `$${Number(amount || 0).toFixed(2)}`;
const statusNames = {
  requested: "Buscando chofer",
  accepted: "Chofer asignado",
  in_progress: "En curso",
  completed: "Completado",
  cancelled: "Cancelado"
};
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
})[char]);

async function api(path, options = {}) {
  const headers = { ...(options.body ? { "Content-Type": "application/json" } : {}), ...options.headers };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  const response = await fetch(`${API}/api${path}`, { ...options, headers });
  let data;
  try { data = await response.json(); } catch { data = {}; }
  if (!response.ok) {
    if (response.status === 401 && state.token) logout(false);
    throw new Error(data.detail || "Ocurrió un error. Intenta de nuevo.");
  }
  return data;
}

function toast(message, error = false) {
  const node = $("#toast");
  node.textContent = message;
  node.className = `toast show${error ? " error" : ""}`;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { node.className = "toast"; }, 3200);
}

function setAuthMode(mode) {
  state.authMode = mode;
  const register = mode === "register";
  $("#auth-title").textContent = register ? "Crea tu cuenta" : "Qué bueno verte";
  $("#auth-subtitle").textContent = register ? "Empieza a moverte con Ruta." : "Ingresa a tu cuenta para continuar.";
  $("#auth-submit").innerHTML = register ? 'Crear cuenta <span>→</span>' : 'Iniciar sesión <span>→</span>';
  $("#auth-switch-copy").textContent = register ? "¿Ya tienes una cuenta?" : "¿Aún no tienes cuenta?";
  $("#auth-switch").textContent = register ? "Iniciar sesión" : "Crear una cuenta";
  ["#name-field", "#phone-field", "#role-field", "#password-hint"].forEach((selector) => {
    $(selector).classList.toggle("hidden", !register);
  });
  $("#auth-password").minLength = register ? 10 : 1;
  $("#auth-password").autocomplete = register ? "new-password" : "current-password";
  $("#auth-error").textContent = "";
}

$("#auth-switch").addEventListener("click", () => setAuthMode(state.authMode === "login" ? "register" : "login"));
$("#auth-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  $("#auth-error").textContent = "";
  const form = new FormData(event.currentTarget);
  const payload = Object.fromEntries(form.entries());
  try {
    const result = await api(`/auth/${state.authMode === "login" ? "login" : "register"}`, {
      method: "POST", body: JSON.stringify(payload)
    });
    state.token = result.token;
    state.user = result.user;
    localStorage.setItem("ruta_token", state.token);
    await enterApp();
  } catch (error) {
    $("#auth-error").textContent = error.message;
  }
});

function logout(showMessage = true) {
  if (state.locationWatch !== null && navigator.geolocation) navigator.geolocation.clearWatch(state.locationWatch);
  clearInterval(state.locationHeartbeat);
  clearInterval(state.pollTimer);
  state.locationWatch = null;
  state.locationHeartbeat = null;
  state.token = null;
  state.user = null;
  localStorage.removeItem("ruta_token");
  $("#app-view").classList.add("hidden");
  $("#auth-view").classList.remove("hidden");
  if (showMessage) toast("Sesión cerrada");
}
$("#logout-button").addEventListener("click", () => logout());

async function enterApp() {
  state.user = await api("/me");
  $("#auth-view").classList.add("hidden");
  $("#app-view").classList.remove("hidden");
  $("#user-name").textContent = state.user.name;
  $("#user-avatar").textContent = state.user.name.trim().charAt(0).toUpperCase();
  $("#welcome-title").textContent = `${greeting()}, ${state.user.name.split(" ")[0]}`;
  $("#profile-name").value = state.user.name;
  $("#profile-email").value = state.user.email;
  $("#profile-phone").value = state.user.phone || "";
  $("#profile-avatar").textContent = state.user.name.trim().charAt(0).toUpperCase();
  $$(".admin-nav").forEach((element) => element.classList.toggle("hidden", state.user.role !== "admin"));
  $("#client-home").classList.toggle("hidden", state.user.role !== "client");
  $("#driver-home").classList.toggle("hidden", state.user.role !== "driver");
  $("#admin-home").classList.toggle("hidden", state.user.role !== "admin");
  $("#driver-summary").classList.toggle("hidden", state.user.role !== "driver");
  if (state.user.role === "client") setupMap("map");
  if (state.user.role === "driver") {
    setupMap("driver-map", true);
    startDriverLocation();
  }
  await refreshAll();
  clearInterval(state.pollTimer);
  state.pollTimer = setInterval(refreshAll, 3000);
}

function greeting() {
  const hour = new Date().getHours();
  return hour < 12 ? "Buenos días" : hour < 19 ? "Buenas tardes" : "Buenas noches";
}

function setupMap(id, driver = false) {
  if (!window.L) {
    toast("No se pudo cargar el mapa. Revisa tu conexión.", true);
    return;
  }
  const current = driver ? state.driverMap : state.map;
  if (current) {
    setTimeout(() => current.invalidateSize(), 100);
    return;
  }
  const map = L.map(id, { zoomControl: true }).setView([19.4326, -99.1332], 13);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
  }).addTo(map);
  map.on("click", (event) => {
    if (driver || state.user?.role !== "client") return;
    const point = { lat: event.latlng.lat, lon: event.latlng.lng };
    if (state.selection === "origin") state.origin = point;
    else state.destination = point;
    updateClientMap();
  });
  if (driver) state.driverMap = map;
  else state.map = map;
  setTimeout(() => map.invalidateSize(), 100);
  if (navigator.geolocation) {
    navigator.geolocation.getCurrentPosition((position) => {
      map.setView([position.coords.latitude, position.coords.longitude], 13);
    }, () => {}, { timeout: 5000, maximumAge: 60000 });
  }
}

function clearLayers(map, markers, routes) {
  markers.forEach((marker) => map?.removeLayer(marker));
  routes.forEach((layer) => map?.removeLayer(layer));
  markers.length = 0;
  routes.length = 0;
}

function updateClientMap() {
  const map = state.map;
  if (!map) return;
  clearLayers(map, state.markers, state.routeLayers);
  const points = [];
  if (state.origin) {
    const marker = L.marker([state.origin.lat, state.origin.lon]).addTo(map).bindPopup("Punto de recogida");
    state.markers.push(marker); points.push([state.origin.lat, state.origin.lon]);
    $("#origin-label").textContent = `${state.origin.lat.toFixed(4)}, ${state.origin.lon.toFixed(4)}`;
  } else $("#origin-label").textContent = "Selecciona en el mapa";
  if (state.destination) {
    const marker = L.marker([state.destination.lat, state.destination.lon]).addTo(map).bindPopup("Destino");
    state.markers.push(marker); points.push([state.destination.lat, state.destination.lon]);
    $("#destination-label").textContent = `${state.destination.lat.toFixed(4)}, ${state.destination.lon.toFixed(4)}`;
  } else $("#destination-label").textContent = "Selecciona en el mapa";
  if (points.length) map.fitBounds(points, { padding: [45, 45], maxZoom: 14 });
  updateFarePreview();
  if (state.origin && state.destination) drawRoute(map, state.origin, state.destination, state.routeLayers, false);
}

function approxKm(a, b) {
  const rad = Math.PI / 180;
  const dLat = (b.lat - a.lat) * rad, dLon = (b.lon - a.lon) * rad;
  const value = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dLon / 2) ** 2;
  return 6371 * 2 * Math.asin(Math.sqrt(value));
}

function updateFarePreview() {
  const ready = state.origin && state.destination;
  $("#request-ride").disabled = !ready;
  if (!ready) {
    $("#estimate-price").textContent = "—";
    $("#estimate-detail").textContent = "Elige origen y destino en el mapa";
    return;
  }
  const roadKm = Math.max(.5, approxKm(state.origin, state.destination) * 1.25);
  const minutes = roadKm / 25 * 60;
  const price = 2.5 + roadKm * .9 + minutes * .12;
  $("#estimate-price").textContent = money(price);
  $("#estimate-detail").textContent = `Aprox. ${roadKm.toFixed(1)} km · ${Math.round(minutes)} min`;
}

async function getRoute(from, to) {
  const key = `${from.lat.toFixed(5)},${from.lon.toFixed(5)}:${to.lat.toFixed(5)},${to.lon.toFixed(5)}`;
  if (state.routeCache.has(key)) return state.routeCache.get(key);
  const url = `https://router.project-osrm.org/route/v1/driving/${from.lon},${from.lat};${to.lon},${to.lat}?overview=full&geometries=geojson`;
  const response = await fetch(url);
  if (!response.ok) throw new Error("No disponible");
  const data = await response.json();
  if (!data.routes?.length) throw new Error("Sin ruta");
  const route = data.routes[0];
  state.routeCache.set(key, route);
  return route;
}

async function drawRoute(map, from, to, layers, fit = true) {
  if (!map || !from || !to) return;
  try {
    const route = await getRoute(from, to);
    const layer = L.geoJSON(route.geometry, { style: { color: "#17734f", weight: 5, opacity: .8 } }).addTo(map);
    layers.push(layer);
    if (fit) map.fitBounds(layer.getBounds(), { padding: [35, 35] });
    const distance = route.distance / 1000;
    const duration = Math.round(route.duration / 60);
    setRouteStatus(map, `${distance.toFixed(1)} km · ${duration} min`);
    return route;
  } catch {
    setRouteStatus(map, "Ruta no disponible; se muestra el mapa");
  }
}

function nearestRouteProgress(coordinates, point) {
  let nearest = { index: 0, distanceKm: 0 };
  let minDistance = Infinity;
  let distanceKm = 0;
  coordinates.forEach(([lon, lat], index) => {
    const distance = (lat - point.lat) ** 2 + (lon - point.lon) ** 2;
    if (distance < minDistance) {
      minDistance = distance;
      nearest = { index, distanceKm };
    }
    if (index < coordinates.length - 1) {
      distanceKm += approxKm(
        { lat, lon },
        { lat: coordinates[index + 1][1], lon: coordinates[index + 1][0] }
      );
    }
  });
  return nearest;
}

async function drawTripProgress(map, ride, layers, markers, fit = false) {
  if (!map) return;
  const from = { lat: ride.pickup_lat, lon: ride.pickup_lon };
  const to = { lat: ride.destination_lat, lon: ride.destination_lon };
  try {
    const route = await getRoute(from, to);
    const coordinates = route.geometry.coordinates;
    const location = ride.driver_location;
    const progress = ride.status === "in_progress" && location
      ? nearestRouteProgress(coordinates, location)
      : { index: 0, distanceKm: 0 };
    const progressIndex = progress.index;
    const completedPath = coordinates.slice(0, progressIndex + 1);
    const remainingPath = coordinates.slice(progressIndex);
    if (completedPath.length > 1) {
      layers.push(L.geoJSON({ type: "LineString", coordinates: completedPath }, {
        style: { color: "#899b91", weight: 7, opacity: .9, lineCap: "round", lineJoin: "round" }
      }).addTo(map));
    }
    if (remainingPath.length > 1) {
      layers.push(L.geoJSON({ type: "LineString", coordinates: remainingPath }, {
        style: { color: "#0c8b59", weight: 8, opacity: 1, lineCap: "round", lineJoin: "round" }
      }).addTo(map));
    }
    if (location) {
      markers.push(L.marker([location.lat, location.lon]).addTo(map).bindPopup("Ubicación actual del chofer"));
      if (fit) map.fitBounds(L.latLngBounds([from.lat, from.lon], [to.lat, to.lon]), { padding: [35, 35] });
    } else if (fit) {
      map.fitBounds(L.geoJSON(route.geometry).getBounds(), { padding: [35, 35] });
    }
    const remainingKm = Math.max(0, route.distance / 1000 - progress.distanceKm);
    const duration = Math.round(remainingKm / 25 * 60);
    setRouteStatus(map, location
      ? `${remainingKm.toFixed(1)} km restantes · ${duration} min`
      : `${(route.distance / 1000).toFixed(1)} km · ${Math.round(route.duration / 60)} min`);
  } catch {
    await drawRoute(map, from, to, layers, fit);
  }
}

function setRouteStatus(map, message) {
  const selector = map === state.driverMap ? "#driver-route-status" : "#route-status";
  const node = $(selector);
  if (node) node.textContent = message;
}

$("#pick-origin").addEventListener("click", () => choosePoint("origin"));
$("#pick-destination").addEventListener("click", () => choosePoint("destination"));
function choosePoint(which) {
  state.selection = which;
  $("#pick-origin").classList.toggle("selected", which === "origin");
  $("#pick-destination").classList.toggle("selected", which === "destination");
  $("#ride-message").textContent = which === "origin" ? "Haz clic en el mapa para elegir la recogida." : "Haz clic en el mapa para elegir el destino.";
}
$("#locate-me").addEventListener("click", () => locateOnMap(state.map));
$("#driver-locate").addEventListener("click", () => locateOnMap(state.driverMap, true));
function locateOnMap(map, share = false) {
  if (!navigator.geolocation) return toast("Tu navegador no admite geolocalización.", true);
  navigator.geolocation.getCurrentPosition((position) => {
    const point = [position.coords.latitude, position.coords.longitude];
    map?.setView(point, 14);
    if (share) sendLocation(position.coords.latitude, position.coords.longitude);
  }, () => toast("No se pudo obtener tu ubicación. Revisa los permisos.", true), { enableHighAccuracy: true, timeout: 10000 });
}

async function sendLocation(lat, lon, rideId = null) {
  try {
    const path = rideId ? `/rides/${rideId}/location` : "/me/location";
    await api(path, { method: "PUT", body: JSON.stringify({ lat, lon }) });
    $("#driver-location-status").textContent = "Ubicación compartida";
  } catch (error) { $("#driver-location-status").textContent = error.message; }
}

function startDriverLocation() {
  if (!navigator.geolocation) {
    $("#driver-location-status").textContent = "Geolocalización no disponible";
    return;
  }
  const updatePosition = (position) => {
    sendLocation(position.coords.latitude, position.coords.longitude, state.activeRideId);
  };
  const reportLocationError = () => {
    $("#driver-location-status").textContent = "Activa los permisos de ubicación para compartirla";
  };
  const options = { enableHighAccuracy: true, maximumAge: 15000, timeout: 12000 };
  state.locationWatch = navigator.geolocation.watchPosition(updatePosition, reportLocationError, options);
  clearInterval(state.locationHeartbeat);
  state.locationHeartbeat = setInterval(() => {
    navigator.geolocation.getCurrentPosition(updatePosition, reportLocationError, options);
  }, 20000);
}

$("#request-ride").addEventListener("click", async () => {
  if (!state.origin || !state.destination) return;
  const button = $("#request-ride");
  button.disabled = true;
  $("#ride-message").textContent = "Buscando un chofer...";
  try {
    const ride = await api("/rides", {
      method: "POST",
      body: JSON.stringify({
        pickup_lat: state.origin.lat, pickup_lon: state.origin.lon,
        destination_lat: state.destination.lat, destination_lon: state.destination.lon,
        payment_method: $("#payment-method").value
      })
    });
    $("#ride-message").textContent = `Solicitud #${ride.id} enviada · estimado ${money(ride.amount)}`;
    toast("Solicitud enviada a los choferes");
    await refreshAll();
  } catch (error) {
    $("#ride-message").textContent = error.message;
    $("#ride-message").classList.add("error");
  } finally { button.disabled = false; updateFarePreview(); }
});

async function refreshAll() {
  if (!state.token || !state.user) return;
  try {
    const [rides, payments] = await Promise.all([api("/rides"), api("/payments")]);
    renderRides(rides);
    renderPayments(payments);
    if (state.user.role === "driver") {
      const available = await api("/rides/available");
      renderAvailable(available);
    } else if (state.user.role === "admin") {
      renderUsers(await api("/admin/users"));
    }
  } catch (error) {
    if (state.token) toast(error.message, true);
  }
}

function formatCoordinates(lat, lon) {
  return `${Number(lat).toFixed(4)}, ${Number(lon).toFixed(4)}`;
}
function rideAddress(ride) {
  return `${formatCoordinates(ride.pickup_lat, ride.pickup_lon)} → ${formatCoordinates(ride.destination_lat, ride.destination_lon)}`;
}
function renderRides(rides) {
  const node = $("#rides-list");
  if (!rides.length) {
    node.innerHTML = '<div class="empty-state">Todavía no hay viajes para mostrar.</div>';
  } else {
    node.innerHTML = rides.map((ride) => `
      <article class="ride-card"><div class="ride-card-top"><div><h3>Viaje #${ride.id}</h3>
        <p>${esc(rideAddress(ride))}</p>${ride.driver ? `<p>Chofer: ${esc(ride.driver.name)}${ride.driver.phone ? ` · ${esc(ride.driver.phone)}` : ""}</p>` : ""}
        <p>${Number(ride.estimated_distance_km).toFixed(1)} km estimados · ${Math.round(ride.estimated_duration_min)} min</p></div>
        <span class="status-pill status-${ride.status}">${statusNames[ride.status]}</span></div>
        <div class="ride-meta"><span>${new Date(ride.created_at).toLocaleString("es")}</span><strong class="ride-price">${money(ride.amount)}</strong></div>
        ${ride.status === "requested" && state.user.role === "client" ? `<button class="button button-secondary" data-cancel="${ride.id}">Cancelar solicitud</button>` : ""}
      </article>`).join("");
    node.querySelectorAll("[data-cancel]").forEach((button) => button.addEventListener("click", () => cancelRide(button.dataset.cancel)));
  }
  renderActiveTrip(rides);
}

async function cancelRide(id) {
  try {
    await api(`/rides/${id}/cancel`, { method: "POST" });
    toast("Solicitud cancelada");
    await refreshAll();
  } catch (error) { toast(error.message, true); }
}

function renderAvailable(rides) {
  const node = $("#available-rides");
  if (!rides.length) {
    node.innerHTML = '<div class="empty-state">No hay solicitudes por ahora.<br>Las nuevas aparecerán aquí.</div>';
    return;
  }
  node.innerHTML = rides.map((ride) => `
    <article class="ride-card"><div class="ride-card-top"><div><h3>Solicitud #${ride.id}</h3>
      <p>Recogida: ${esc(formatCoordinates(ride.pickup_lat, ride.pickup_lon))}</p>
      <p>Destino: ${esc(formatCoordinates(ride.destination_lat, ride.destination_lon))}</p>
      <p>${Number(ride.estimated_distance_km).toFixed(1)} km · ${Math.round(ride.estimated_duration_min)} min aprox.</p></div>
      <strong class="ride-price">${money(ride.amount)}</strong></div>
      <p class="offer-ring">Anillo ${ringNumber(ride.offer_ring_m)} · ${Math.round(ride.driver_distance_m)} m de la recogida</p>
      <p>Cliente: ${esc(ride.client?.name || "Cliente")}</p>
      <div class="request-actions">
        <button class="button button-secondary" data-decline="${ride.id}">Rechazar</button>
        <button class="button button-primary" data-accept="${ride.id}">Aceptar viaje →</button>
      </div>
    </article>`).join("");
  node.querySelectorAll("[data-accept]").forEach((button) => button.addEventListener("click", () => acceptRide(button.dataset.accept)));
  node.querySelectorAll("[data-decline]").forEach((button) => button.addEventListener("click", () => declineRide(button.dataset.decline)));
}

function ringNumber(radius) {
  return ({ 500: 1, 750: 2, 1000: 3, 1250: 4 })[radius] || "—";
}

async function declineRide(id) {
  try {
    await api(`/rides/${id}/decline`, { method: "POST" });
    toast("Oferta rechazada; se notificará al siguiente chofer cercano");
    await refreshAll();
  } catch (error) { toast(error.message, true); await refreshAll(); }
}

async function acceptRide(id) {
  try {
    const ride = await api(`/rides/${id}/accept`, { method: "POST" });
    toast(`Aceptaste el viaje #${ride.id}`);
    await refreshAll();
    if (ride.driver_location) drawRoute(state.driverMap, ride.driver_location, { lat: ride.pickup_lat, lon: ride.pickup_lon }, state.driverMarkers);
    else drawRoute(state.driverMap, { lat: ride.pickup_lat, lon: ride.pickup_lon }, { lat: ride.destination_lat, lon: ride.destination_lon }, state.driverMarkers);
  } catch (error) { toast(error.message, true); await refreshAll(); }
}

function renderActiveTrip(rides) {
  const active = rides.find((ride) => ["accepted", "in_progress"].includes(ride.status));
  const node = $("#active-trip-panel");
  state.activeRideId = state.user.role === "driver" && active?.status === "in_progress" ? active.id : null;
  node.classList.toggle("hidden", !active || state.user.role === "admin");
  if (!active || state.user.role === "admin") return;
  const driver = state.user.role === "driver";
  node.innerHTML = `<span class="step-tag">VIAJE ACTIVO · #${active.id}</span>
    <div class="ride-card-top"><div><h3>${active.status === "accepted" ? (driver ? "Dirígete al punto de recogida" : "Tu chofer está en camino") : "Viaje en curso"}</h3>
      <p class="trip-route">${esc(rideAddress(active))}</p>${active.driver ? `<p>Chofer: ${esc(active.driver.name)}${active.driver.phone ? ` · ${esc(active.driver.phone)}` : ""}</p>` : ""}</div>
      <span class="status-pill status-${active.status}">${statusNames[active.status]}</span></div>
      ${driver ? `<div class="trip-actions">${active.status === "accepted" ? `<button class="button button-primary" data-start="${active.id}">Iniciar viaje</button>` : `<button class="button button-primary" data-complete="${active.id}">Completar viaje</button>`}</div>` : ""}`;
  const pointA = active.status === "accepted" && driver && active.driver_location
  ? active.driver_location : { lat: active.pickup_lat, lon: active.pickup_lon };
  const pointB = active.status === "accepted" && driver
    ? { lat: active.pickup_lat, lon: active.pickup_lon }
    : { lat: active.destination_lat, lon: active.destination_lon };
  if (driver) {
    clearLayers(state.driverMap, state.driverMarkers, state.driverRouteLayers);
    if (active.status === "in_progress") {
      drawTripProgress(state.driverMap, active, state.driverRouteLayers, state.driverMarkers, false);
    } else {
      drawRoute(state.driverMap, pointA, pointB, state.driverRouteLayers);
    }
  } else if (state.map) {
    clearLayers(state.map, state.markers, state.routeLayers);
    drawTripProgress(state.map, active, state.routeLayers, state.markers, false);
  }
  node.querySelector("[data-start]")?.addEventListener("click", () => transitionRide(active.id, "start"));
  node.querySelector("[data-complete]")?.addEventListener("click", () => transitionRide(active.id, "complete"));
}

async function transitionRide(id, action) {
  try {
    await api(`/rides/${id}/${action}`, { method: "POST" });
    toast(action === "start" ? "Viaje iniciado" : "Viaje completado. Confirma el cobro cuando lo recibas.");
    await refreshAll();
  } catch (error) { toast(error.message, true); }
}

function renderPayments(payments) {
  const amount = payments.reduce((sum, item) => sum + Number(item.amount), 0);
  const paid = payments.filter((item) => item.status === "paid").reduce((sum, item) => sum + Number(item.amount), 0);
  const earned = payments.filter((item) => item.status === "paid").reduce((sum, item) => sum + Number(item.driver_net), 0);
  $("#payments-summary").innerHTML = `
    <div class="stat-card"><span>${state.user.role === "driver" ? "TUS INGRESOS NETOS · 80%" : "TOTAL REGISTRADO"}</span><strong>${money(state.user.role === "driver" ? earned : amount)}</strong></div>
    <div class="stat-card"><span>COBRADO</span><strong>${money(paid)}</strong></div>
    <div class="stat-card"><span>PENDIENTE</span><strong>${money(amount - paid)}</strong></div>`;
  const node = $("#payments-list");
  if (!payments.length) {
    node.innerHTML = '<div class="empty-state">Aún no hay cobros o pagos registrados.</div>';
    return;
  }
  node.innerHTML = payments.map((payment) => `
    <article class="ride-card"><div class="ride-card-top"><div><h3>Viaje #${payment.ride_id}</h3>
      <p>Método: ${payment.method === "cash" ? "Efectivo" : "Demostración"} · ${new Date(payment.created_at).toLocaleDateString("es")}</p>
      ${state.user.role === "driver" ? `<p>Tu neto estimado (80%): ${money(payment.driver_net)}</p>` : ""}</div>
      <div><strong class="ride-price">${money(payment.amount)}</strong><br><span class="status-pill status-${payment.status === "paid" ? "completed" : "requested"}">${payment.status === "paid" ? "Pagado" : "Pendiente"}</span></div></div>
      ${state.user.role === "driver" && payment.status === "pending" ? `<button class="button button-primary" data-paid="${payment.ride_id}">Confirmar pago recibido</button>` : ""}
    </article>`).join("");
  node.querySelectorAll("[data-paid]").forEach((button) => button.addEventListener("click", () => confirmPayment(button.dataset.paid)));
}

async function confirmPayment(id) {
  try {
    await api(`/rides/${id}/payment`, { method: "POST" });
    toast("Pago registrado");
    await refreshAll();
  } catch (error) { toast(error.message, true); }
}

function renderUsers(users) {
  const node = $("#users-list");
  node.innerHTML = `<table class="user-table"><thead><tr><th>PERSONA</th><th>ROL</th><th>TELÉFONO</th><th>ESTADO</th><th>ACCIÓN</th></tr></thead><tbody>
    ${users.map((person) => `<tr data-user-row="${person.id}"><td><strong>${esc(person.name)}</strong><br><span class="muted">${esc(person.email)}</span></td>
      <td><select class="user-role" ${person.id === state.user.id ? "disabled" : ""}>
        ${["client", "driver", "admin"].map((role) => `<option value="${role}" ${role === person.role ? "selected" : ""}>${role === "client" ? "Cliente" : role === "driver" ? "Chofer" : "Admin"}</option>`).join("")}
      </select></td><td>${esc(person.phone || "—")}</td>
      <td><select class="user-active" ${person.id === state.user.id ? "disabled" : ""}>
        <option value="true" ${person.active ? "selected" : ""}>Activo</option><option value="false" ${!person.active ? "selected" : ""}>Inactivo</option>
      </select></td><td><button class="button button-secondary" data-save-user="${person.id}" ${person.id === state.user.id ? "disabled" : ""}>Guardar</button></td></tr>`).join("")}
  </tbody></table>`;
  node.querySelectorAll("[data-save-user]").forEach((button) => button.addEventListener("click", () => saveUser(button.dataset.saveUser)));
}

async function saveUser(id) {
  const row = document.querySelector(`[data-user-row="${id}"]`);
  try {
    await api(`/admin/users/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ role: row.querySelector(".user-role").value, active: row.querySelector(".user-active").value === "true" })
    });
    toast("Cuenta actualizada");
    await refreshAll();
  } catch (error) { toast(error.message, true); }
}

$("#profile-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = $("#profile-message");
  message.textContent = "";
  try {
    const updated = await api("/me", {
      method: "PATCH",
      body: JSON.stringify({
        name: $("#profile-name").value,
        phone: $("#profile-phone").value,
        new_password: $("#profile-password").value || null
      })
    });
    state.user = updated;
    $("#user-name").textContent = updated.name;
    $("#user-avatar").textContent = updated.name.trim().charAt(0).toUpperCase();
    $("#profile-avatar").textContent = updated.name.trim().charAt(0).toUpperCase();
    $("#profile-password").value = "";
    message.textContent = "Cambios guardados correctamente.";
    toast("Perfil actualizado");
  } catch (error) { message.textContent = error.message; message.classList.add("error"); }
});

function showPanel(panelId) {
  if (panelId === "users-panel" && state.user?.role !== "admin") return;
  $$(".page-panel").forEach((panel) => panel.classList.toggle("hidden", panel.id !== panelId));
  $$(".nav-link").forEach((link) => link.classList.toggle("active", link.dataset.panel === panelId));
  const titles = { "home-panel": "Inicio", "rides-panel": "Mis viajes", "payments-panel": "Cobros y pagos", "users-panel": "Usuarios", "profile-panel": "Mi perfil" };
  $("#page-title").textContent = titles[panelId] || "Inicio";
  if (panelId === "home-panel") {
    setTimeout(() => { state.map?.invalidateSize(); state.driverMap?.invalidateSize(); }, 80);
  }
  if (panelId === "rides-panel" || panelId === "payments-panel" || panelId === "users-panel") refreshAll();
}
$$(".nav-link").forEach((link) => link.addEventListener("click", () => showPanel(link.dataset.panel)));
$$("[data-go]").forEach((button) => button.addEventListener("click", () => showPanel(button.dataset.go)));
$("#refresh-rides").addEventListener("click", refreshAll);
$("#rides-refresh").addEventListener("click", refreshAll);
$("#users-refresh").addEventListener("click", refreshAll);

if (state.token) {
  enterApp().catch(() => logout(false));
}
