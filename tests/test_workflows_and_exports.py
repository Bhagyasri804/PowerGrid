"""Tests for end-to-end payments, complaints, analytics, CSV export, and PDF download."""

import re
import unittest
from database import execute_db, query_all, query_one
from services.analytics_service import (
    chart_complaint_statuses,
    chart_connection_categories,
    chart_highest_consumption,
    chart_monthly_billing_collections,
    chart_monthly_consumption,
    chart_monthly_revenue,
    chart_paid_vs_unpaid_bills,
    chart_technician_assignment_status,
    get_admin_kpis,
)
from tests.test_base import PowerGridTestCase


class TestWorkflowsAndExports(PowerGridTestCase):
    def test_simulated_payment_and_pdf_download(self):
        with self.app.app_context():
            bill = query_one(
                """
                SELECT b.id, b.total_amount, b.amount_paid, u.username
                FROM bills b
                JOIN consumers c ON c.id = b.consumer_id
                JOIN users u ON u.id = c.user_id
                WHERE b.status IN ('pending','overdue','partial')
                ORDER BY b.id ASC
                LIMIT 1
                """
            )
        self.assertIsNotNone(bill)
        self.login(bill["username"], "Consumer@123")
        balance = round(bill["total_amount"] - bill["amount_paid"], 2)

        # Download PDF before payment
        pdf_resp = self.client.get(f"/consumer/bills/{bill['id']}/pdf")
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertEqual(pdf_resp.mimetype, "application/pdf")
        self.assertTrue(pdf_resp.data.startswith(b"%PDF"))

        # Make simulated payment
        token = self.get_csrf(f"/consumer/bills/{bill['id']}/pay")
        resp = self.client.post(
            f"/consumer/bills/{bill['id']}/pay",
            data={
                "csrf_token": token,
                "amount": f"{balance:.2f}",
                "payment_method": "simulated_upi",
                "simulate_outcome": "Paid",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Simulated payment successful", resp.data)

        with self.app.app_context():
            updated = query_one("SELECT status, amount_paid FROM bills WHERE id = ?", (bill["id"],))
            self.assertEqual(updated["status"], "paid")
            self.assertAlmostEqual(updated["amount_paid"], bill["total_amount"], places=2)

    def test_complaint_submission(self):
        self.login("consumer2", "Consumer@123")
        token = self.get_csrf("/consumer/complaints/new")
        resp = self.client.post(
            "/consumer/complaints/new",
            data={
                "csrf_token": token,
                "category": "voltage_issue",
                "priority": "high",
                "subject": "Severe evening voltage drop",
                "description": "Voltage drops below 180V after 8 PM daily.",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Severe evening voltage drop", resp.data)

    def test_csv_export_and_analytics(self):
        self.login("billing1", "Billing@123")
        csv_resp = self.client.get("/billing/bills/export-csv")
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn("text/csv", csv_resp.content_type)
        text = csv_resp.get_data(as_text=True)
        self.assertIn("Bill Number,Billing Period,Consumer Code", text)
        self.assertIn("PG-BILL-", text)

        with self.app.app_context():
            kpis = get_admin_kpis()
            self.assertEqual(kpis["total_consumers"], 12)
            self.assertEqual(kpis["total_technicians"], 3)
            self.assertGreater(kpis["total_revenue"], 0)
            for fn in (
                chart_monthly_consumption,
                chart_monthly_revenue,
                chart_paid_vs_unpaid_bills,
                chart_connection_categories,
                chart_complaint_statuses,
                chart_technician_assignment_status,
                chart_monthly_billing_collections,
                chart_highest_consumption,
            ):
                data = fn()
                self.assertIn("labels", data)
                self.assertGreater(len(data["labels"]), 0)

    def test_admin_charts_api_endpoint(self):
        self.login("admin", "Admin@123")
        resp = self.client.get("/admin/api/charts")
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertIn("monthly_consumption", payload)
        self.assertIn("monthly_revenue", payload)
        self.assertIn("highest_consumption", payload)

    def test_technician_work_order_sorting_and_isolation(self):
        code_re = re.compile(r'<td class="fw-semibold">([^<]+)</td>')

        with self.app.app_context():
            tech1 = query_one(
                "SELECT t.id FROM technicians t JOIN users u ON u.id = t.user_id WHERE u.username = 'tech1'"
            )
            tech2 = query_one(
                "SELECT t.id FROM technicians t JOIN users u ON u.id = t.user_id WHERE u.username = 'tech2'"
            )
            # Insert deterministic work orders for tech1 and one for tech2 to verify sorting + isolation
            execute_db(
                """
                INSERT INTO maintenance_records (request_code, technician_id, title, priority, status, created_at)
                VALUES
                    ('MNT-SORT-1', ?, 'Old Critical Pending', 'critical', 'Pending', '2026-01-01 09:00:00'),
                    ('MNT-SORT-2', ?, 'Mid Low Completed', 'low', 'Completed', '2026-06-01 09:00:00'),
                    ('MNT-SORT-3', ?, 'New High Assigned', 'high', 'Assigned', '2026-12-01 09:00:00'),
                    ('MNT-OTHER-1', ?, 'Other Tech Task', 'critical', 'Pending', '2026-12-30 09:00:00')
                """,
                (tech1["id"], tech1["id"], tech1["id"], tech2["id"]),
            )
            expected_newest = [
                r["request_code"] for r in query_all(
                    "SELECT request_code FROM maintenance_records WHERE technician_id = ? ORDER BY created_at DESC, id DESC",
                    (tech1["id"],),
                )
            ]
            expected_oldest = [
                r["request_code"] for r in query_all(
                    "SELECT request_code FROM maintenance_records WHERE technician_id = ? ORDER BY created_at ASC, id ASC",
                    (tech1["id"],),
                )
            ]
            expected_priority = [
                r["request_code"] for r in query_all(
                    """
                    SELECT request_code FROM maintenance_records
                    WHERE technician_id = ?
                    ORDER BY CASE priority WHEN 'critical' THEN 4 WHEN 'high' THEN 3 WHEN 'medium' THEN 2 WHEN 'low' THEN 1 ELSE 0 END DESC,
                             created_at DESC, id DESC
                    """,
                    (tech1["id"],),
                )
            ]
            expected_status = [
                r["request_code"] for r in query_all(
                    """
                    SELECT request_code FROM maintenance_records
                    WHERE technician_id = ?
                    ORDER BY CASE status WHEN 'Pending' THEN 1 WHEN 'Assigned' THEN 2 WHEN 'In Progress' THEN 3 WHEN 'Completed' THEN 4 WHEN 'Rejected' THEN 5 ELSE 6 END ASC,
                             created_at DESC, id DESC
                    """,
                    (tech1["id"],),
                )
            ]
            expected_pending_priority = [
                r["request_code"] for r in query_all(
                    """
                    SELECT request_code FROM maintenance_records
                    WHERE technician_id = ? AND status IN ('Pending', 'Assigned', 'In Progress')
                    ORDER BY CASE priority WHEN 'critical' THEN 4 WHEN 'high' THEN 3 WHEN 'medium' THEN 2 WHEN 'low' THEN 1 ELSE 0 END DESC,
                             created_at DESC, id DESC
                    """,
                    (tech1["id"],),
                )
            ]

        self.login("tech1", "Tech@123")

        # Default (newest first)
        resp_default = self.client.get("/technician/tasks")
        self.assertEqual(resp_default.status_code, 200)
        html_default = resp_default.get_data(as_text=True)
        self.assertEqual(code_re.findall(html_default), expected_newest)
        self.assertNotIn("MNT-OTHER-1", html_default)
        self.assertIn('<option value="newest" selected>', html_default)

        # Oldest first
        resp_oldest = self.client.get("/technician/tasks?sort=oldest")
        self.assertEqual(resp_oldest.status_code, 200)
        html_oldest = resp_oldest.get_data(as_text=True)
        self.assertEqual(code_re.findall(html_oldest), expected_oldest)
        self.assertNotIn("MNT-OTHER-1", html_oldest)
        self.assertIn('<option value="oldest" selected>', html_oldest)

        # Priority (highest first)
        resp_prio = self.client.get("/technician/tasks?sort=priority")
        self.assertEqual(resp_prio.status_code, 200)
        html_prio = resp_prio.get_data(as_text=True)
        self.assertEqual(code_re.findall(html_prio), expected_priority)
        self.assertNotIn("MNT-OTHER-1", html_prio)
        self.assertIn('<option value="priority" selected>', html_prio)

        # Status
        resp_status = self.client.get("/technician/tasks?sort=status")
        self.assertEqual(resp_status.status_code, 200)
        html_status = resp_status.get_data(as_text=True)
        self.assertEqual(code_re.findall(html_status), expected_status)
        self.assertNotIn("MNT-OTHER-1", html_status)
        self.assertIn('<option value="status" selected>', html_status)

        # View filter + sort preserved
        resp_view = self.client.get("/technician/tasks?view=pending&sort=priority")
        self.assertEqual(resp_view.status_code, 200)
        html_view = resp_view.get_data(as_text=True)
        self.assertEqual(code_re.findall(html_view), expected_pending_priority)
        self.assertIn('name="view" value="pending"', html_view)
        self.assertIn('<option value="priority" selected>', html_view)

        # Invalid sort safely falls back to newest
        resp_invalid = self.client.get("/technician/tasks?sort=bad;DROP TABLE maintenance_records")
        self.assertEqual(resp_invalid.status_code, 200)
        html_invalid = resp_invalid.get_data(as_text=True)
        self.assertEqual(code_re.findall(html_invalid), expected_newest)
        self.assertIn('<option value="newest" selected>', html_invalid)

        # Status filter + sort preserved
        resp_filtered = self.client.get("/technician/tasks?status=Pending&sort=oldest")
        self.assertEqual(resp_filtered.status_code, 200)
        html_filtered = resp_filtered.get_data(as_text=True)
        self.assertIn("MNT-SORT-1", html_filtered)
        self.assertNotIn("MNT-SORT-2", html_filtered)
        self.assertNotIn("MNT-SORT-3", html_filtered)
        self.assertNotIn("MNT-OTHER-1", html_filtered)
        self.assertIn('<option value="oldest" selected>', html_filtered)

    def test_technician_priority_badges_rendering_and_edge_cases(self):
        from routes.technician import _task_priority_badge

        # Direct helper checks for supported and unexpected/missing priorities
        self.assertEqual(_task_priority_badge("critical"), ("danger", "bi-exclamation-octagon-fill", "Critical"))
        self.assertEqual(_task_priority_badge("CRITICAL"), ("danger", "bi-exclamation-octagon-fill", "Critical"))
        self.assertEqual(_task_priority_badge("high"), ("warning", "bi-arrow-up-circle-fill", "High"))
        self.assertEqual(_task_priority_badge("medium"), ("primary", "bi-dash-circle-fill", "Medium"))
        self.assertEqual(_task_priority_badge("low"), ("secondary", "bi-arrow-down-circle-fill", "Low"))
        self.assertEqual(_task_priority_badge("  urgent "), ("secondary", "bi-question-circle", "Urgent"))
        self.assertEqual(_task_priority_badge(""), ("secondary", "bi-question-circle", "Unknown"))
        self.assertEqual(_task_priority_badge(None), ("secondary", "bi-question-circle", "Unknown"))

        # End-to-end rendered badges in /technician/tasks from real SQLite records
        with self.app.app_context():
            tech1 = query_one(
                "SELECT t.id FROM technicians t JOIN users u ON u.id = t.user_id WHERE u.username = 'tech1'"
            )
            execute_db(
                """
                INSERT INTO maintenance_records (request_code, technician_id, title, priority, status, created_at)
                VALUES
                    ('MNT-PRIO-CRIT', ?, 'Crit Check', 'critical', 'Pending', '2026-12-01 09:00:00'),
                    ('MNT-PRIO-HIGH', ?, 'High Check', 'high', 'Assigned', '2026-12-02 09:00:00'),
                    ('MNT-PRIO-MED',  ?, 'Med Check',  'medium', 'In Progress', '2026-12-03 09:00:00'),
                    ('MNT-PRIO-LOW',  ?, 'Low Check',  'low', 'Completed', '2026-12-04 09:00:00')
                """,
                (tech1["id"], tech1["id"], tech1["id"], tech1["id"]),
            )

        self.login("tech1", "Tech@123")
        resp = self.client.get("/technician/tasks?sort=priority")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        self.assertIn("badge-soft-danger", html)
        self.assertIn("bi-exclamation-octagon-fill", html)
        self.assertIn("Critical", html)
        self.assertIn("badge-soft-warning", html)
        self.assertIn("bi-arrow-up-circle-fill", html)
        self.assertIn("High", html)
        self.assertIn("badge-soft-primary", html)
        self.assertIn("bi-dash-circle-fill", html)
        self.assertIn("Medium", html)
        self.assertIn("badge-soft-secondary", html)
        self.assertIn("bi-arrow-down-circle-fill", html)
        self.assertIn("Low", html)
        self.assertIn('<option value="priority" selected>', html)

        # Ensure global status_badge filter remains untouched for other dashboards
        self.assertEqual(self.app.jinja_env.filters["status_badge"]("medium"), "info")

    def test_all_four_dashboards_pages_render_ok(self):
        # Admin pages
        self.login("admin", "Admin@123")
        for url in (
            "/admin/dashboard",
            "/admin/consumers",
            "/admin/consumers/new",
            "/admin/technicians",
            "/admin/technicians/new",
            "/admin/connections",
            "/admin/connections/new",
            "/admin/meters",
            "/admin/meters/new",
            "/admin/tariffs",
            "/admin/tariffs/new",
            "/admin/readings",
            "/admin/bills",
            "/admin/payments",
            "/admin/complaints",
            "/admin/maintenance",
            "/admin/maintenance/new",
            "/admin/reports",
            "/profile",
            "/change-password",
        ):
            self.assertEqual(self.client.get(url).status_code, 200, f"Admin page failed: {url}")
        self.logout()

        # Technician pages
        self.login("tech1", "Tech@123")
        for url in (
            "/technician/dashboard",
            "/technician/profile",
            "/technician/tasks",
            "/technician/tasks?view=pending",
            "/technician/tasks?view=completed",
            "/technician/consumers",
            "/technician/readings",
            "/technician/readings/new",
            "/technician/report-fault",
            "/technician/report",
        ):
            self.assertEqual(self.client.get(url).status_code, 200, f"Technician page failed: {url}")
        self.logout()

        # Billing Officer pages
        self.login("billing1", "Billing@123")
        for url in (
            "/billing/dashboard",
            "/billing/accounts",
            "/billing/readings",
            "/billing/generate-bill",
            "/billing/bills",
            "/billing/payments",
            "/billing/payments/record",
            "/billing/statements",
            "/billing/analytics",
        ):
            self.assertEqual(self.client.get(url).status_code, 200, f"Billing page failed: {url}")
        self.logout()

        # Consumer pages
        self.login("consumer1", "Consumer@123")
        for url in (
            "/consumer/dashboard",
            "/consumer/profile",
            "/consumer/connection",
            "/consumer/bills",
            "/consumer/payments",
            "/consumer/readings",
            "/consumer/consumption",
            "/consumer/complaints",
            "/consumer/complaints/new",
            "/consumer/notifications",
        ):
            self.assertEqual(self.client.get(url).status_code, 200, f"Consumer page failed: {url}")
        self.logout()


if __name__ == "__main__":
    unittest.main()
