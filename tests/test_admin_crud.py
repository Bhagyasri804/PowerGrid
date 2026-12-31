"""Tests for Admin consumer CRUD and technician service area assignments."""

import re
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

    def test_consumer_name_sorting_preserves_filters_and_pagination(self):
        self.login("admin", "Admin@123")
        name_re = re.compile(r'<div class="fw-semibold">([^<]+)</div>')

        with self.app.app_context():
            from database import query_all
            all_names_asc = [
                row["full_name"]
                for row in query_all(
                    "SELECT u.full_name FROM consumers con JOIN users u ON u.id = con.user_id ORDER BY u.full_name COLLATE NOCASE ASC, con.id ASC"
                )
            ]
            all_names_desc = list(reversed(all_names_asc))
            res_names_desc = [
                row["full_name"]
                for row in query_all(
                    "SELECT u.full_name FROM consumers con JOIN users u ON u.id = con.user_id WHERE con.connection_category = 'residential' AND con.status = 'active' ORDER BY u.full_name COLLATE NOCASE DESC, con.id DESC"
                )
            ]

        self.assertGreater(len(all_names_asc), 10)

        # Ascending across page 1 and page 2
        resp_asc_p1 = self.client.get("/admin/consumers?sort=name_asc")
        self.assertEqual(resp_asc_p1.status_code, 200)
        html_asc_p1 = resp_asc_p1.get_data(as_text=True)
        self.assertEqual(name_re.findall(html_asc_p1), all_names_asc[:10])
        self.assertIn("sort=name_asc", html_asc_p1)
        self.assertIn("page=2", html_asc_p1)
        self.assertIn("sort=name_desc", html_asc_p1)

        resp_asc_p2 = self.client.get("/admin/consumers?sort=name_asc&page=2")
        self.assertEqual(resp_asc_p2.status_code, 200)
        self.assertEqual(name_re.findall(resp_asc_p2.get_data(as_text=True)), all_names_asc[10:])

        # Descending page 1
        resp_desc = self.client.get("/admin/consumers?sort=name_desc")
        self.assertEqual(resp_desc.status_code, 200)
        html_desc = resp_desc.get_data(as_text=True)
        self.assertEqual(name_re.findall(html_desc), all_names_desc[:10])
        self.assertIn('aria-sort="descending"', html_desc)

        # Preserves search and filters when sorting
        resp_filtered = self.client.get("/admin/consumers?category=residential&status=active&sort=name_desc")
        self.assertEqual(resp_filtered.status_code, 200)
        html_filtered = resp_filtered.get_data(as_text=True)
        self.assertEqual(name_re.findall(html_filtered), res_names_desc[:10])
        self.assertIn("category=residential", html_filtered)
        self.assertIn("status=active", html_filtered)

        search_term = all_names_asc[0].split()[0]
        resp_search = self.client.get(f"/admin/consumers?q={search_term}&sort=name_asc")
        self.assertEqual(resp_search.status_code, 200)
        self.assertIn(f"q={search_term}", resp_search.get_data(as_text=True))

        # Invalid sort safely falls back to default ordering
        resp_invalid = self.client.get("/admin/consumers?sort=invalid;DROP TABLE consumers")
        self.assertEqual(resp_invalid.status_code, 200)
        self.assertIn('aria-sort="none"', resp_invalid.get_data(as_text=True))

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
