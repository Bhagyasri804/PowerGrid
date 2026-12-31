"""Tests for Admin consumer CRUD and technician service area assignments."""

import unittest
from tests.test_base import PowerGridTestCase


class TestAdminCRUD(PowerGridTestCase):
    def test_consumer_create_edit_delete(self):
        self.login("admin", "Admin@123")
        token = self.get_csrf("/admin/consumers/new")
        resp = self.client.post(
            "/admin/consumers/new",
            data={
                "csrf_token": token,
                "full_name": "Test Consumer X",
                "username": "testconsumerx",
                "email": "testx@example.com",
                "phone": "9999988888",
                "password": "Password@123",
                "address": "42 Grid Lane",
                "city": "Bengaluru",
                "state": "KA",
                "postal_code": "560100",
                "service_area": "North Zone",
                "connection_category": "residential",
                "status": "active",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Test Consumer X", resp.data)

        with self.app.app_context():
            from database import query_one
            created = query_one(
                "SELECT c.id FROM consumers c JOIN users u ON u.id = c.user_id WHERE u.username = 'testconsumerx'"
            )
        self.assertIsNotNone(created)
        cid = created["id"]

        # Edit
        token = self.get_csrf(f"/admin/consumers/{cid}/edit")
        resp = self.client.post(
            f"/admin/consumers/{cid}/edit",
            data={
                "csrf_token": token,
                "full_name": "Test Consumer Updated",
                "email": "testx@example.com",
                "phone": "9999900000",
                "address": "99 Updated Lane",
                "city": "Bengaluru",
                "state": "KA",
                "postal_code": "560100",
                "service_area": "South Zone",
                "connection_category": "commercial",
                "status": "active",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Test Consumer Updated", resp.data)

        # Delete
        token = self.get_csrf("/admin/consumers")
        resp = self.client.post(f"/admin/consumers/{cid}/delete", data={"csrf_token": token}, follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        with self.app.app_context():
            from database import query_one
            self.assertIsNone(query_one("SELECT id FROM consumers WHERE id = ?", (cid,)))

    def test_technician_area_assignment_and_toggle(self):
        self.login("admin", "Admin@123")
        with self.app.app_context():
            from database import query_one
            tech = query_one("SELECT id FROM technicians LIMIT 1")
        tid = tech["id"]

        token = self.get_csrf(f"/admin/technicians/{tid}")
        resp = self.client.post(
            f"/admin/technicians/{tid}/assign-area",
            data={
                "csrf_token": token,
                "service_area": "East Zone",
                "assignment_type": "inspection",
                "notes": "Temporary east zone audit.",
            },
            follow_redirects=True,
        )
        self.assertIn(b"East Zone", resp.data)

        # Toggle deactivate then reactivate
        token = self.get_csrf("/admin/technicians")
        self.client.post(f"/admin/technicians/{tid}/toggle-status", data={"csrf_token": token})
        with self.app.app_context():
            from database import query_one
            self.assertEqual(query_one("SELECT status FROM technicians WHERE id = ?", (tid,))["status"], "inactive")
        self.client.post(f"/admin/technicians/{tid}/toggle-status", data={"csrf_token": token})
        with self.app.app_context():
            from database import query_one
            self.assertEqual(query_one("SELECT status FROM technicians WHERE id = ?", (tid,))["status"], "active")


if __name__ == "__main__":
    unittest.main()
