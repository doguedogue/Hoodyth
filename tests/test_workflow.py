import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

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

    def set_driver_location(self, headers, lat, lon):
        """Update a driver's location through the API."""
        response = self.client.put(
            "/api/me/location",
            headers=headers,
            json={"lat": lat, "lon": lon},
        )
        self.assertEqual(response.status_code, 200, response.text)

    def request_test_ride(self):
        """Create a test ride from the customer account."""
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
        ride = self.request_test_ride()
        self.assertGreater(ride["amount"], 0)
        self.assertEqual(ride["payment_method"], "demo")

        available = self.client.get("/api/rides/available", headers=self.driver).json()
        self.assertEqual([item["id"] for item in available], [ride["id"]])
        self.assertEqual(available[0]["offer_ring_m"], 500)
        self.assertLess(available[0]["driver_distance_m"], 500)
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


if __name__ == "__main__":
    unittest.main()
