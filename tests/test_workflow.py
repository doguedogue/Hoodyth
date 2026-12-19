import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import main


class RideWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        main.DATABASE = Path(self.temp_dir.name) / "test.db"
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.customer = self.register("customer@example.com", "client")
        self.driver = self.register("driver@example.com", "driver")
        self.other_driver = self.register("other@example.com", "driver")

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def register(self, email, role):
        response = self.client.post(
            "/api/auth/register",
            json={
                "name": role.title(),
                "email": email,
                "password": "secure-password-123",
                "role": role,
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        result = response.json()
        return {"Authorization": f"Bearer {result['token']}"}

    def test_initializes_configured_admin_driver_and_client(self):
        seed_accounts = (
            ("ADMIN", "admin", "seed-admin@example.com", "secure-admin-password"),
            ("DRIVER", "driver", "seed-driver@example.com", "secure-driver-password"),
            ("USER", "client", "seed-client@example.com", "secure-client-password"),
        )
        environment = {
            f"{prefix}_EMAIL": email
            for prefix, _, email, _ in seed_accounts
        }
        environment.update(
            {
                f"{prefix}_PASSWORD": password
                for prefix, _, _, password in seed_accounts
            }
        )
        with patch.dict("os.environ", environment):
            main.initialize_db()

        for _, role, email, password in seed_accounts:
            response = self.client.post(
                "/api/auth/login",
                json={"email": email, "password": password},
            )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["user"]["role"], role)

        with main.connect_db() as db:
            driver_profile = db.execute(
                "SELECT 1 FROM driver_profiles WHERE driver_id = "
                "(SELECT id FROM users WHERE email = 'seed-driver@example.com')"
            ).fetchone()
        self.assertIsNotNone(driver_profile)

    def set_driver_location(self, headers, lat, lon):
        """Update a driver's location through the API."""
        response = self.client.put(
            "/api/me/location",
            headers=headers,
            json={"lat": lat, "lon": lon},
        )
        self.assertEqual(response.status_code, 200, response.text)
        response = self.client.put(
            "/api/me/availability",
            headers=headers,
            json={"is_online": True},
        )
        self.assertEqual(response.status_code, 200, response.text)

    def request_test_ride(self):
        """Create a test ride from the customer account."""
        with patch("main.route_estimate", return_value=(2.0, 10.0)):
            response = self.client.post(
                "/api/rides",
                headers=self.customer,
                json={
                    "pickup_lat": 39.7392,
                    "pickup_lon": -104.9903,
                    "destination_lat": 39.7500,
                    "destination_lon": -104.9800,
                    "payment_method": "demo",
                },
            )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_request_accept_start_complete_and_settle_payment(self):
        self.set_driver_location(self.driver, 39.7402, -104.9903)
        self.set_driver_location(self.other_driver, 39.7412, -104.9903)
        vehicle = self.client.put(
            "/api/driver/profile",
            headers=self.driver,
            json={
                "vehicle_make": "Nissan",
                "vehicle_model": "Versa",
                "vehicle_color": "Blanco",
                "vehicle_year": 2022,
                "license_plate": "ABC123",
            },
        )
        self.assertEqual(vehicle.status_code, 200, vehicle.text)
        ride = self.request_test_ride()
        self.assertGreater(ride["amount"], 0)
        self.assertEqual(ride["payment_method"], "demo")

        available = self.client.get("/api/rides/available", headers=self.driver).json()
        self.assertEqual([item["id"] for item in available], [ride["id"]])
        self.assertEqual(available[0]["offer_ring_m"], 500)
        self.assertLess(available[0]["driver_distance_m"], 500)
        self.assertNotIn("phone", available[0]["client"])
        self.assertEqual(self.client.get("/api/rides/available", headers=self.other_driver).json(), [])
        self.assertEqual(
            self.client.post(f"/api/rides/{ride['id']}/accept", headers=self.driver).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(f"/api/rides/{ride['id']}/accept", headers=self.other_driver).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(f"/api/rides/{ride['id']}/start", headers=self.driver).json()["status"],
            "in_progress",
        )
        share = self.client.post(f"/api/rides/{ride['id']}/share", headers=self.customer)
        self.assertEqual(share.status_code, 200)
        shared_ride = self.client.get(f"/api/shared/{share.json()['token']}").json()
        self.assertEqual(shared_ride["driver_name"], "Driver")
        self.assertEqual(shared_ride["license_plate"], "ABC123")
        self.assertNotIn("client_id", shared_ride)
        self.assertNotIn("phone", shared_ride)
        self.assertEqual(
            self.client.put(
                f"/api/rides/{ride['id']}/location",
                headers=self.other_driver,
                json={"lat": 39.7440, "lon": -104.9850},
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.put(
                f"/api/rides/{ride['id']}/location",
                headers=self.driver,
                json={"lat": 39.7440, "lon": -104.9850},
            ).status_code,
            200,
        )
        client_ride = self.client.get("/api/rides", headers=self.customer).json()[0]
        self.assertEqual(client_ride["driver_location"]["lat"], 39.7440)
        self.assertEqual(
            self.client.post(f"/api/rides/{ride['id']}/complete", headers=self.driver).json()["status"],
            "completed",
        )
        self.assertEqual(self.client.get(f"/api/shared/{share.json()['token']}").status_code, 404)
        self.assertEqual(
            self.client.post(
                f"/api/rides/{ride['id']}/rating",
                headers=self.customer,
                json={"score": 5, "comment": "Buen servicio"},
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                f"/api/rides/{ride['id']}/rating",
                headers=self.driver,
                json={"score": 4},
            ).status_code,
            201,
        )
        self.assertEqual(
            len(self.client.get("/api/rides", headers=self.customer).json()[0]["ratings"]),
            2,
        )
        self.assertEqual(
            self.client.put(
                f"/api/rides/{ride['id']}/location",
                headers=self.driver,
                json={"lat": 19.4320, "lon": -99.1330},
            ).status_code,
            409,
        )

        payment = self.client.get("/api/payments", headers=self.driver).json()[0]
        self.assertEqual(payment["method"], "demo")
        self.assertEqual(payment["status"], "pending")
        self.assertEqual(
            self.client.post(f"/api/rides/{ride['id']}/payment", headers=self.driver).status_code,
            200,
        )
        settled = self.client.get("/api/payments", headers=self.driver).json()[0]
        self.assertEqual(settled["status"], "paid")
        self.assertAlmostEqual(settled["driver_net"], round(ride["amount"] * 0.8, 2))
        client_payment = self.client.get("/api/payments", headers=self.customer).json()[0]
        self.assertEqual(client_payment["status"], "paid")

    def test_client_cannot_access_driver_or_admin_operations(self):
        self.assertEqual(self.client.get("/api/rides/available", headers=self.customer).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/users", headers=self.customer).status_code, 403)

    def test_offers_follow_nearest_driver_and_expand_through_rings_on_decline(self):
        """Advance an offer by distance only after each explicit decline."""
        pickup_lat, pickup_lon = 39.7392, -104.9903
        stages = [
            (self.driver, pickup_lat + 0.001, 500),
            (self.other_driver, pickup_lat + 0.003, 500),
            (self.register("ring750@example.com", "driver"), pickup_lat + 0.0054, 750),
            (self.register("ring1000@example.com", "driver"), pickup_lat + 0.0081, 1000),
            (self.register("ring1250@example.com", "driver"), pickup_lat + 0.0108, 1250),
        ]
        outside = self.register("outside@example.com", "driver")
        for headers, driver_lat, _ in stages:
            self.set_driver_location(headers, driver_lat, pickup_lon)
        self.set_driver_location(outside, pickup_lat + 0.0125, pickup_lon)
        ride = self.request_test_ride()

        for index, (headers, _, expected_ring) in enumerate(stages):
            offers = self.client.get("/api/rides/available", headers=headers).json()
            self.assertEqual(len(offers), 1)
            self.assertEqual(offers[0]["id"], ride["id"])
            self.assertEqual(offers[0]["offer_ring_m"], expected_ring)
            self.assertEqual(
                self.client.get("/api/rides/available", headers=outside).json(),
                [],
            )
            self.assertEqual(
                self.client.post(
                    f"/api/rides/{ride['id']}/decline",
                    headers=headers,
                ).status_code,
                200,
            )
            if index < len(stages) - 1:
                next_headers = stages[index + 1][0]
                self.assertEqual(
                    len(self.client.get("/api/rides/available", headers=next_headers).json()),
                    1,
                )

        final_offers = self.client.get("/api/rides/available", headers=stages[-1][0]).json()
        customer_rides = self.client.get("/api/rides", headers=self.customer).json()
        self.assertEqual(final_offers, [])
        self.assertEqual(customer_rides[0]["status"], "requested")

    def test_request_ignores_stale_location_until_driver_updates_it(self):
        """Require a new location update when the stored one has expired."""
        stale_timestamp = (datetime.now(timezone.utc) - timedelta(seconds=91)).isoformat()
        with main.connect_db() as db:
            driver_id = db.execute(
                "SELECT id FROM users WHERE email = ?",
                ("driver@example.com",),
            ).fetchone()["id"]
            db.execute(
                "INSERT INTO driver_locations (driver_id, lat, lon, updated_at) "
                "VALUES (?, ?, ?, ?)",
                (driver_id, 39.7402, -104.9903, stale_timestamp),
            )
        ride = self.request_test_ride()
        offers = self.client.get("/api/rides/available", headers=self.driver).json()
        self.assertEqual(offers, [])

        self.set_driver_location(self.driver, 39.7402, -104.9903)

        offer = self.client.get("/api/rides/available", headers=self.driver).json()
        self.assertEqual([item["id"] for item in offer], [ride["id"]])
        self.assertEqual(offer[0]["offer_ring_m"], 500)

    def test_expired_offer_moves_to_next_online_driver(self):
        self.set_driver_location(self.driver, 39.7402, -104.9903)
        self.set_driver_location(self.other_driver, 39.7412, -104.9903)
        ride = self.request_test_ride()
        expired = (datetime.now(timezone.utc) - timedelta(seconds=31)).isoformat()
        with main.connect_db() as db:
            db.execute(
                "UPDATE ride_offers SET offered_at = ? WHERE ride_id = ? AND driver_id = "
                "(SELECT id FROM users WHERE email = ?)",
                (expired, ride["id"], "driver@example.com"),
            )

        self.assertEqual(self.client.get("/api/rides/available", headers=self.driver).json(), [])
        next_offer = self.client.get("/api/rides/available", headers=self.other_driver).json()
        self.assertEqual([item["id"] for item in next_offer], [ride["id"]])

    def test_driver_going_offline_reassigns_offer(self):
        self.set_driver_location(self.driver, 39.7402, -104.9903)
        self.set_driver_location(self.other_driver, 39.7412, -104.9903)
        ride = self.request_test_ride()
        response = self.client.put(
            "/api/me/availability",
            headers=self.driver,
            json={"is_online": False},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.get("/api/rides/available", headers=self.driver).json(), [])
        next_offer = self.client.get("/api/rides/available", headers=self.other_driver).json()
        self.assertEqual([item["id"] for item in next_offer], [ride["id"]])

    def test_admin_can_change_fares_and_palette_and_users_can_save_theme_mode(self):
        self.register("admin@example.com", "client")
        with main.connect_db() as db:
            db.execute("UPDATE users SET role = 'admin' WHERE email = ?", ("admin@example.com",))
        admin_user = self.client.post(
            "/api/auth/login",
            json={"email": "admin@example.com", "password": "secure-password-123"},
        ).json()
        admin_headers = {"Authorization": f"Bearer {admin_user['token']}"}
        settings = self.client.put(
            "/api/admin/settings",
            headers=admin_headers,
            json={
                "fare_base": 30,
                "fare_per_km": 10,
                "fare_per_minute": 2,
                "pricing_provisional": False,
                "theme_palette": "ocean",
            },
        )
        self.assertEqual(settings.status_code, 200, settings.text)
        self.assertEqual(settings.json()["theme_palette"], "ocean")
        self.assertEqual(self.client.get("/api/settings").json()["currency"], "MXN")
        self.assertEqual(
            self.client.put(
                "/api/me/preferences",
                headers=self.customer,
                json={"mode": "dark"},
            ).json()["theme_mode"],
            "dark",
        )
        with patch("main.route_estimate", return_value=(7.0, 12.0)):
            estimate = self.client.post(
                "/api/rides/estimate",
                headers=self.customer,
                json={
                    "pickup_lat": 19.4326,
                    "pickup_lon": -99.1332,
                    "destination_lat": 19.44,
                    "destination_lon": -99.14,
                },
            )
        self.assertEqual(estimate.json()["amount"], 124.0)

    def test_place_search_returns_location_and_label(self):
        response_data = {
            "features": [
                {
                    "properties": {"name": "Zócalo", "city": "Ciudad de México"},
                    "geometry": {"coordinates": [-99.1332, 19.4326]},
                }
            ]
        }
        with patch("main.https_json_request", return_value=response_data) as request:
            response = self.client.post(
                "/api/places/search?query=Z%C3%B3calo",
                headers=self.customer,
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()[0]["label"], "Zócalo, Ciudad de México")
        self.assertIn("Z%C3%B3calo", request.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
