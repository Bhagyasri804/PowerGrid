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

    def test_consumer_search_case_insensitive_and_empty_state(self):
        self.login("admin", "Admin@123")
        name_re = re.compile(r'<div class="fw-semibold">([^<]+)</div>')

        with self.app.app_context():
            from database import query_one, query_all
            target = query_one(
                """
                SELECT con.id, con.consumer_code, con.connection_category, con.status, u.full_name, u.email
                FROM consumers con
                JOIN users u ON u.id = con.user_id
                ORDER BY con.id ASC
                LIMIT 1
                """
            )
            con_names_desc = [
                row["full_name"]
                for row in query_all(
                    """
                    SELECT u.full_name FROM consumers con
                    JOIN users u ON u.id = con.user_id
                    WHERE LOWER(con.consumer_code) LIKE '%con-%'
                    ORDER BY u.full_name COLLATE NOCASE DESC, con.id DESC
                    """
                )
            ]

        self.assertIsNotNone(target)

        # Case-insensitive search by full name
        resp_name = self.client.get(f"/admin/consumers?q={target['full_name'].upper()}")
        self.assertEqual(resp_name.status_code, 200)
        self.assertEqual(name_re.findall(resp_name.get_data(as_text=True)), [target["full_name"]])

        # Case-insensitive search by consumer code
        resp_code = self.client.get(f"/admin/consumers?q={target['consumer_code'].lower()}")
        self.assertEqual(resp_code.status_code, 200)
        self.assertEqual(name_re.findall(resp_code.get_data(as_text=True)), [target["full_name"]])

        # Search by numeric database consumer ID (distinct from consumer_code)
        with self.app.app_context():
            from database import execute_db
            execute_db("UPDATE consumers SET consumer_code = 'CON-9876' WHERE id = ?", (target["id"],))
            id_to_find = str(target["id"])
        resp_id = self.client.get(f"/admin/consumers?q={id_to_find}&sort=name_asc")
        self.assertEqual(resp_id.status_code, 200)
        self.assertIn(target["full_name"], name_re.findall(resp_id.get_data(as_text=True)))

        # Restore original consumer_code for subsequent checks
        with self.app.app_context():
            from database import execute_db
            execute_db("UPDATE consumers SET consumer_code = ? WHERE id = ?", (target["consumer_code"], target["id"]))

        # Case-insensitive search by email
        resp_email = self.client.get(f"/admin/consumers?q={target['email'].upper()}")
        self.assertEqual(resp_email.status_code, 200)
        self.assertEqual(name_re.findall(resp_email.get_data(as_text=True)), [target["full_name"]])

        # Combined search + category/status filters + sort + pagination
        resp_combo = self.client.get(
            f"/admin/consumers?q={target['full_name'].lower()}&category={target['connection_category']}&status={target['status']}&sort=name_desc"
        )
        self.assertEqual(resp_combo.status_code, 200)
        html_combo = resp_combo.get_data(as_text=True)
        self.assertEqual(name_re.findall(html_combo), [target["full_name"]])
        self.assertIn('aria-sort="descending"', html_combo)
        self.assertIn(f"category={target['connection_category']}", html_combo)
        self.assertIn(f"status={target['status']}", html_combo)

        resp_p2 = self.client.get("/admin/consumers?q=con-&sort=name_desc&page=2")
        self.assertEqual(resp_p2.status_code, 200)
        html_p2 = resp_p2.get_data(as_text=True)
        self.assertEqual(name_re.findall(html_p2), con_names_desc[10:])
        self.assertIn("q=con-", html_p2)
        self.assertIn("sort=name_desc", html_p2)

        # Helpful empty state when no consumers match (preserving sort in clear link)
        missing_query = "no-such-consumer-9999"
        resp_empty = self.client.get(f"/admin/consumers?q={missing_query}&sort=name_asc")
        self.assertEqual(resp_empty.status_code, 200)
        html_empty = resp_empty.get_data(as_text=True)
        self.assertIn("No matching consumers found", html_empty)
        self.assertIn(missing_query, html_empty)
        self.assertIn("Clear Search &amp; Filters", html_empty)
        self.assertIn("sort=name_asc", html_empty)

    def test_consumer_record_counts_with_filters_and_pagination(self):
        self.login("admin", "Admin@123")

        with self.app.app_context():
            from database import query_one
            total_db = query_one("SELECT COUNT(*) AS cnt FROM consumers")["cnt"]
            res_count = query_one(
                "SELECT COUNT(*) AS cnt FROM consumers WHERE connection_category = 'residential'"
            )["cnt"]
            res_active_count = query_one(
                "SELECT COUNT(*) AS cnt FROM consumers WHERE connection_category = 'residential' AND status = 'active'"
            )["cnt"]
            con_count = query_one(
                "SELECT COUNT(*) AS cnt FROM consumers WHERE LOWER(consumer_code) LIKE '%con-%'"
            )["cnt"]

        self.assertGreater(total_db, 10)
        self.assertLess(res_count, total_db)

        # Unfiltered page 1 and page 2 keep identical total count
        resp_p1 = self.client.get("/admin/consumers")
        self.assertEqual(resp_p1.status_code, 200)
        html_p1 = resp_p1.get_data(as_text=True)
        self.assertIn(f"Total: {total_db}", html_p1)
        self.assertIn(f"Showing all {total_db}", html_p1)
        self.assertIn(f"Showing <strong>1–10</strong> of <strong>{total_db}</strong>", html_p1)

        resp_p2 = self.client.get("/admin/consumers?page=2&sort=name_asc")
        self.assertEqual(resp_p2.status_code, 200)
        html_p2 = resp_p2.get_data(as_text=True)
        self.assertIn(f"Total: {total_db}", html_p2)
        self.assertIn(f"Showing all {total_db}", html_p2)
        self.assertIn(f"Showing <strong>11–{total_db}</strong> of <strong>{total_db}</strong>", html_p2)
        self.assertIn('aria-sort="ascending"', html_p2)

        # Category filter updates matching count while preserving total count
        resp_cat = self.client.get("/admin/consumers?category=residential&sort=name_desc")
        self.assertEqual(resp_cat.status_code, 200)
        html_cat = resp_cat.get_data(as_text=True)
        self.assertIn(f"Total: {total_db}", html_cat)
        self.assertIn(f"Matching: {res_count}", html_cat)
        self.assertIn('aria-sort="descending"', html_cat)

        # Category + status filter
        resp_cat_status = self.client.get("/admin/consumers?category=residential&status=active")
        self.assertEqual(resp_cat_status.status_code, 200)
        html_cat_status = resp_cat_status.get_data(as_text=True)
        self.assertIn(f"Total: {total_db}", html_cat_status)
        self.assertIn(f"Matching: {res_active_count}", html_cat_status)

        # Search + page 2 preserves total matching count unaffected by pagination
        resp_search_p2 = self.client.get("/admin/consumers?q=con-&page=2")
        self.assertEqual(resp_search_p2.status_code, 200)
        html_search_p2 = resp_search_p2.get_data(as_text=True)
        self.assertIn(f"Total: {total_db}", html_search_p2)
        self.assertIn(f"Matching: {con_count}", html_search_p2)

        # Zero matches shows Matching: 0 and friendly empty state
        resp_zero = self.client.get("/admin/consumers?q=no-match-xyz-404")
        self.assertEqual(resp_zero.status_code, 200)
        html_zero = resp_zero.get_data(as_text=True)
        self.assertIn(f"Total: {total_db}", html_zero)
        self.assertIn("Matching: 0", html_zero)
        self.assertIn("No matching consumers found", html_zero)

    def test_consumer_status_badges_rendering_and_edge_cases(self):
        from routes.admin import _consumer_status_badge

        # Direct helper checks for supported and unknown/empty statuses
        self.assertEqual(_consumer_status_badge("active"), ("success", "bi-check-circle-fill", "Active"))
        self.assertEqual(_consumer_status_badge("ACTIVE"), ("success", "bi-check-circle-fill", "Active"))
        self.assertEqual(_consumer_status_badge("inactive"), ("danger", "bi-x-circle-fill", "Inactive"))
        self.assertEqual(_consumer_status_badge("suspended"), ("danger", "bi-slash-circle-fill", "Suspended"))
        self.assertEqual(_consumer_status_badge("  archived "), ("secondary", "bi-question-circle", "Archived"))
        self.assertEqual(_consumer_status_badge(""), ("secondary", "bi-question-circle", "Unknown"))
        self.assertEqual(_consumer_status_badge(None), ("secondary", "bi-question-circle", "Unknown"))

        # End-to-end rendered badges in /admin/consumers from real SQLite records
        self.login("admin", "Admin@123")
        with self.app.app_context():
            from database import execute_db, query_all
            rows = query_all("SELECT id, status FROM consumers ORDER BY id ASC LIMIT 3")
            self.assertEqual(len(rows), 3)
            active_id, inactive_id, suspended_id = rows[0]["id"], rows[1]["id"], rows[2]["id"]
            execute_db("UPDATE consumers SET status = 'active' WHERE id = ?", (active_id,))
            execute_db("UPDATE consumers SET status = 'inactive' WHERE id = ?", (inactive_id,))
            execute_db("UPDATE consumers SET status = 'suspended' WHERE id = ?", (suspended_id,))

        resp_active = self.client.get("/admin/consumers?status=active&sort=name_asc")
        self.assertEqual(resp_active.status_code, 200)
        html_active = resp_active.get_data(as_text=True)
        self.assertIn("badge-soft-success", html_active)
        self.assertIn("bi-check-circle-fill", html_active)
        self.assertIn(">Active", html_active)
        self.assertIn('aria-sort="ascending"', html_active)

        resp_inactive = self.client.get("/admin/consumers?status=inactive&sort=name_desc")
        self.assertEqual(resp_inactive.status_code, 200)
        html_inactive = resp_inactive.get_data(as_text=True)
        self.assertIn("badge-soft-danger", html_inactive)
        self.assertIn("bi-x-circle-fill", html_inactive)
        self.assertIn("Inactive", html_inactive)
        self.assertIn("Matching: 1", html_inactive)
        self.assertIn('aria-sort="descending"', html_inactive)

        resp_suspended = self.client.get("/admin/consumers?status=suspended")
        self.assertEqual(resp_suspended.status_code, 200)
        html_suspended = resp_suspended.get_data(as_text=True)
        self.assertIn("badge-soft-danger", html_suspended)
        self.assertIn("bi-slash-circle-fill", html_suspended)
        self.assertIn("Suspended", html_suspended)
        self.assertIn("Matching: 1", html_suspended)

        # Ensure global status_badge filter for other dashboards still maps inactive -> secondary
        self.assertEqual(self.app.jinja_env.filters["status_badge"]("inactive"), "secondary")

    def test_copy_consumer_details_button_and_escaping(self):
        self.login("admin", "Admin@123")
        with self.app.app_context():
            from database import execute_db, query_one
            target = query_one(
                """
                SELECT con.id, con.consumer_code, con.status, u.full_name, u.email, u.phone,
                       u.password_hash, con.id_proof_number
                FROM consumers con
                JOIN users u ON u.id = con.user_id
                ORDER BY con.id ASC
                LIMIT 1
                """
            )
            # Test proper HTML escaping of special characters in consumer name
            special_name = 'Asha <Admin> & "Test"'
            execute_db(
                "UPDATE users SET full_name = ? WHERE id = (SELECT user_id FROM consumers WHERE id = ?)",
                (special_name, target["id"]),
            )

        resp = self.client.get("/admin/consumers?sort=name_asc&q=" + target["consumer_code"])
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        # Button metadata & exact SQLite values (properly escaped)
        self.assertIn("copy-consumer-btn", html)
        self.assertIn('title="Copy Consumer Details"', html)
        self.assertIn('data-consumer-name="Asha &lt;Admin&gt; &amp; &#34;Test&#34;"', html)
        self.assertNotIn('data-consumer-name="Asha <Admin>', html)
        self.assertIn(f'data-consumer-id="{target["id"]}"', html)
        self.assertIn(f'data-consumer-code="{target["consumer_code"]}"', html)
        self.assertIn(f'data-consumer-email="{target["email"]}"', html)
        self.assertIn(f'data-consumer-phone="{target["phone"] or "N/A"}"', html)
        self.assertIn(f'data-consumer-status="{target["status"].title()}"', html)

        # Must not expose sensitive fields in rendered copy button HTML
        self.assertNotIn(target["password_hash"], html)
        if target["id_proof_number"]:
            self.assertNotIn(target["id_proof_number"], html)

        # Clipboard API integration and toast feedback elements present
        self.assertIn('id="copyConsumerToast"', html)
        self.assertIn("navigator.clipboard.writeText(details)", html)
        self.assertIn("Consumer details copied to clipboard.", html)
        self.assertIn("Failed to copy consumer details.", html)

        # Existing features preserved on the same page
        self.assertIn('aria-sort="ascending"', html)
        self.assertIn("Matching: 1", html)
        self.assertIn("badge-soft-success", html)

        # Copy button also renders on page 2 unfiltered
        resp_p2 = self.client.get("/admin/consumers?page=2")
        self.assertEqual(resp_p2.status_code, 200)
        self.assertIn("copy-consumer-btn", resp_p2.get_data(as_text=True))

    def test_clear_consumer_filters_visibility_and_reset(self):
        self.login("admin", "Admin@123")
        with self.app.app_context():
            from database import query_one
            total_db = query_one("SELECT COUNT(*) AS cnt FROM consumers")["cnt"]

        # Hidden on default unfiltered listing
        resp_default = self.client.get("/admin/consumers")
        self.assertEqual(resp_default.status_code, 200)
        html_default = resp_default.get_data(as_text=True)
        self.assertNotIn('id="clearConsumerFilters"', html_default)
        self.assertIn(f"Showing all {total_db}", html_default)

        # Hidden when only invalid query parameters are supplied
        resp_invalid = self.client.get("/admin/consumers?category=invalid&status=unknown&sort=bad")
        self.assertEqual(resp_invalid.status_code, 200)
        self.assertNotIn('id="clearConsumerFilters"', resp_invalid.get_data(as_text=True))

        # Visible when search, category, status, or sort is active
        for url in (
            "/admin/consumers?q=con-",
            "/admin/consumers?category=residential",
            "/admin/consumers?status=active",
            "/admin/consumers?sort=name_asc",
            "/admin/consumers?q=con-&category=residential&status=active&sort=name_desc&page=2",
        ):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)
            html = resp.get_data(as_text=True)
            self.assertIn('id="clearConsumerFilters"', html)
            self.assertIn('href="/admin/consumers"', html)
            self.assertIn("Clear Filters", html)

        # Following the Clear Filters target resets search, filters, sorting, and pagination
        resp_cleared = self.client.get("/admin/consumers")
        self.assertEqual(resp_cleared.status_code, 200)
        html_cleared = resp_cleared.get_data(as_text=True)
        self.assertNotIn('id="clearConsumerFilters"', html_cleared)
        self.assertIn(f"Showing all {total_db}", html_cleared)
        self.assertIn(f"Showing <strong>1–10</strong> of <strong>{total_db}</strong>", html_cleared)
        self.assertIn('aria-sort="none"', html_cleared)
        self.assertIn("copy-consumer-btn", html_cleared)
        self.assertIn("badge-soft-success", html_cleared)

    def test_admin_dashboard_recent_activity(self):
        self.login("admin", "Admin@123")

        with self.app.app_context():
            from database import query_all
            expected_activity = query_all(
                """
                SELECT 'consumer' AS activity_type,
                       con.id AS ref_id,
                       'New consumer registered: ' || u.full_name || ' (' || con.consumer_code || ')' AS description,
                       con.created_at AS activity_time
                FROM consumers con
                JOIN users u ON u.id = con.user_id
                UNION ALL
                SELECT 'payment' AS activity_type,
                       p.id AS ref_id,
                       'Payment ' || p.receipt_number || ' (' || p.status || ') from ' || u.full_name AS description,
                       p.created_at AS activity_time
                FROM payments p
                JOIN consumers con ON con.id = p.consumer_id
                JOIN users u ON u.id = con.user_id
                UNION ALL
                SELECT 'complaint' AS activity_type,
                       cmp.id AS ref_id,
                       'Complaint ' || cmp.complaint_code || ' (' || cmp.status || '): ' || cmp.subject AS description,
                       cmp.created_at AS activity_time
                FROM complaints cmp
                UNION ALL
                SELECT 'bill' AS activity_type,
                       b.id AS ref_id,
                       'Bill ' || b.bill_number || ' (' || b.status || ') for ' || u.full_name AS description,
                       b.created_at AS activity_time
                FROM bills b
                JOIN consumers con ON con.id = b.consumer_id
                JOIN users u ON u.id = con.user_id
                ORDER BY activity_time DESC, ref_id DESC
                LIMIT 5
                """
            )

        self.assertEqual(len(expected_activity), 5)

        resp = self.client.get("/admin/dashboard")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        # Existing dashboard sections remain present alongside Recent Activity
        self.assertIn("Recent Bills", html)
        self.assertIn("Recent Complaints", html)
        self.assertIn("Recent Activity", html)
        self.assertEqual(html.count("data-activity-item"), 5)
        for row in expected_activity:
            self.assertIn(row["description"], html)
            self.assertIn(row["activity_time"][:16], html)

        # Empty-state check when no operational records exist
        with self.app.app_context():
            from database import execute_db
            execute_db("DELETE FROM payments")
            execute_db("DELETE FROM complaints")
            execute_db("DELETE FROM bills")
            execute_db("DELETE FROM consumers")

        resp_empty = self.client.get("/admin/dashboard")
        self.assertEqual(resp_empty.status_code, 200)
        html_empty = resp_empty.get_data(as_text=True)
        self.assertIn("Recent Activity", html_empty)
        self.assertIn("No recent activity", html_empty)
        self.assertEqual(html_empty.count("data-activity-item"), 0)

    def test_admin_dashboard_refresh_button(self):
        self.login("admin", "Admin@123")
        resp = self.client.get("/admin/dashboard")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        # Refresh button points to existing dashboard route with icon and accessible metadata
        self.assertIn('id="refreshDashboardBtn"', html)
        self.assertIn('href="/admin/dashboard"', html)
        self.assertIn('title="Refresh Dashboard"', html)
        self.assertIn('aria-label="Refresh Dashboard"', html)
        self.assertIn("bi-arrow-clockwise", html)
        self.assertIn("Refresh", html)

        # Existing dashboard sections remain intact
        for section in ("Total Consumers", "Recent Bills", "Recent Complaints", "Recent Activity"):
            self.assertIn(section, html)

        # Reloading reflects updated SQLite database counts
        with self.app.app_context():
            from database import execute_db, query_one
            before_count = query_one("SELECT COUNT(*) AS cnt FROM consumers")["cnt"]
            first_consumer = query_one("SELECT id FROM consumers ORDER BY id ASC LIMIT 1")
            execute_db("DELETE FROM consumers WHERE id = ?", (first_consumer["id"],))
            after_count = before_count - 1

        resp_refreshed = self.client.get("/admin/dashboard")
        self.assertEqual(resp_refreshed.status_code, 200)
        self.assertIn(f'<div class="pg-kpi-value">{after_count}</div>', resp_refreshed.get_data(as_text=True))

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
