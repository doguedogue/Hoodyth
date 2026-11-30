import tempfile
import unittest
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

    def test_request_accept_start_complete_and_settle_payment(self):
        ride_response = self.client.post(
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
        self.assertEqual(ride_response.status_code, 201, ride_response.text)
        ride = ride_response.json()
        self.assertGreater(ride["amount"], 0)
        self.assertEqual(ride["payment_method"], "demo")

        available = self.client.get("/api/rides/available", headers=self.driver).json()
        self.assertEqual([item["id"] for item in available], [ride["id"]])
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


if __name__ == "__main__":
    unittest.main()
