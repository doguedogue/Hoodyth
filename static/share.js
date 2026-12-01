const token = window.location.pathname.split("/").pop();
const map = window.L?.map("map").setView([19.4326, -99.1332], 13);
if (map) {
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: '&copy; OpenStreetMap'
  }).addTo(map);
}
let routeLayer;
let driverMarker;
let routeKey;
let pollTimer;

async function updateSharedRide() {
  try {
    const response = await fetch(`/api/shared/${encodeURIComponent(token)}`);
    const ride = await response.json();
    if (!response.ok) {
      if (response.status === 404) clearInterval(pollTimer);
      throw new Error(ride.detail || "No se pudo encontrar el viaje compartido.");
    }
    document.querySelector("#status").textContent =
      ride.status === "in_progress" ? "Viaje en curso · ubicación actualizada en vivo" : "Chofer asignado · dirigiéndose a la recogida";
    const vehicle = [ride.vehicle_color, ride.vehicle_make, ride.vehicle_model].filter(Boolean).join(" ");
    document.querySelector("#driver").textContent = ride.driver_name
      ? `Chofer: ${ride.driver_name}${vehicle ? ` · ${vehicle}` : ""}${ride.license_plate ? ` · Placas ${ride.license_plate}` : ""}`
      : "Esperando información del chofer.";
    if (!map) return;
    const start = [ride.pickup_lat, ride.pickup_lon];
    const end = [ride.destination_lat, ride.destination_lon];
    const current = ride.driver_lat !== null && ride.driver_lon !== null
      ? [ride.driver_lat, ride.driver_lon] : start;
    if (driverMarker) driverMarker.setLatLng(current);
    else driverMarker = L.marker(current).addTo(map).bindPopup("Ubicación actual del chofer");
    const key = `${start.join(",")}:${end.join(",")}`;
    if (routeKey !== key) {
      const response = await fetch(
        `https://router.project-osrm.org/route/v1/driving/${start[1]},${start[0]};${end[1]},${end[0]}?overview=full&geometries=geojson`
      );
      if (!response.ok) throw new Error("No se pudo cargar la ruta.");
      const result = await response.json();
      if (!result.routes?.length) throw new Error("No se encontró la ruta.");
      if (routeLayer) map.removeLayer(routeLayer);
      routeLayer = L.geoJSON(result.routes[0].geometry, { style: { color: "#146b50", weight: 5 } }).addTo(map);
      map.fitBounds(routeLayer.getBounds(), { padding: [35, 35] });
      routeKey = key;
    }
  } catch (error) {
    document.querySelector("#status").textContent = error.message;
  }
}

pollTimer = setInterval(updateSharedRide, 5000);
updateSharedRide();
