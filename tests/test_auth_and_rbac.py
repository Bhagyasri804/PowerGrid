"""Tests for authentication, CSRF protection, and role-based access control."""

import unittest
from tests.test_base import PowerGridTestCase


class TestAuthAndRBAC(PowerGridTestCase):
    def test_unauthenticated_redirects_to_login(self):
        for path in ("/admin/dashboard", "/technician/dashboard", "/consumer/dashboard", "/billing/dashboard"):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/login", resp.headers["Location"])

    def test_invalid_login_rejected(self):
        resp = self.login("admin", "WrongPassword")
        self.assertEqual(resp.status_code, 401)
        self.assertIn(b"Invalid username/email or password", resp.data)

    def test_csrf_missing_rejected(self):
        resp = self.client.post("/login", data={"username": "admin", "password": "Admin@123"})
        self.assertEqual(resp.status_code, 403)

    def test_role_redirects_and_isolation(self):
        # Admin
        resp = self.login("admin", "Admin@123", follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/admin/dashboard", resp.headers["Location"])
        self.assertEqual(self.client.get("/admin/dashboard").status_code, 200)
        self.assertEqual(self.client.get("/consumer/dashboard").status_code, 403)
        self.assertEqual(self.client.get("/billing/dashboard").status_code, 403)
        self.assertEqual(self.client.get("/technician/dashboard").status_code, 403)
        self.logout()

        # Technician
        resp = self.login("tech1", "Tech@123", follow_redirects=False)
        self.assertIn("/technician/dashboard", resp.headers["Location"])
        self.assertEqual(self.client.get("/technician/dashboard").status_code, 200)
        self.assertEqual(self.client.get("/admin/dashboard").status_code, 403)
        self.assertEqual(self.client.get("/billing/dashboard").status_code, 403)
        self.logout()

        # Billing Officer
        resp = self.login("billing1", "Billing@123", follow_redirects=False)
        self.assertIn("/billing/dashboard", resp.headers["Location"])
        self.assertEqual(self.client.get("/billing/dashboard").status_code, 200)
        self.assertEqual(self.client.get("/admin/consumers").status_code, 403)
        self.logout()

        # Consumer
        resp = self.login("consumer1", "Consumer@123", follow_redirects=False)
        self.assertIn("/consumer/dashboard", resp.headers["Location"])
        self.assertEqual(self.client.get("/consumer/dashboard").status_code, 200)
        self.assertEqual(self.client.get("/admin/dashboard").status_code, 403)
        self.assertEqual(self.client.get("/billing/bills").status_code, 403)

    def test_consumer_cannot_view_other_consumer_bill(self):
        self.login("consumer1", "Consumer@123")
        with self.app.app_context():
            from database import query_one
            other_bill = query_one(
                """
                SELECT b.id FROM bills b
                JOIN consumers c ON c.id = b.consumer_id
                JOIN users u ON u.id = c.user_id
                WHERE u.username = 'consumer2' LIMIT 1
                """
            )
        self.assertIsNotNone(other_bill)
        self.assertEqual(self.client.get(f"/consumer/bills/{other_bill['id']}").status_code, 403)
        self.assertEqual(self.client.get(f"/consumer/bills/{other_bill['id']}/pdf").status_code, 403)

    def test_technician_cannot_update_unassigned_task(self):
        self.login("tech1", "Tech@123")
        with self.app.app_context():
            from database import query_one
            other_task = query_one(
                """
                SELECT m.id FROM maintenance_records m
                JOIN technicians t ON t.id = m.technician_id
                JOIN users u ON u.id = t.user_id
                WHERE u.username = 'tech2' LIMIT 1
                """
            )
        self.assertIsNotNone(other_task)
        self.assertEqual(self.client.get(f"/technician/tasks/{other_task['id']}").status_code, 403)

    def test_billing_officer_cannot_access_unassigned_consumer_bill(self):
        self.login("billing1", "Billing@123")
        with self.app.app_context():
            from database import query_one
            other_bill = query_one(
                """
                SELECT b.id FROM bills b
                JOIN consumers c ON c.id = b.consumer_id
                JOIN users u ON u.id = c.assigned_billing_officer_id
                WHERE u.username = 'billing2' LIMIT 1
                """
            )
        self.assertIsNotNone(other_bill)
        self.assertEqual(self.client.get(f"/billing/bills/{other_bill['id']}").status_code, 403)

    def test_not_found_and_logout(self):
        self.login("admin", "Admin@123")
        self.assertEqual(self.client.get("/does-not-exist").status_code, 404)
        self.logout()
        resp = self.client.get("/admin/dashboard")
        self.assertEqual(resp.status_code, 302)


if __name__ == "__main__":
    unittest.main()
