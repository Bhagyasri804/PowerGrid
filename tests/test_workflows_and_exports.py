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

    def test_technician_task_counter_isolation_and_links(self):
        code_re = re.compile(r'<td class="fw-semibold">([^<]+)</td>')

        def card_value(html, card_id):
            m = re.search(rf'id="{card_id}".*?<div class="pg-kpi-value">(\d+)</div>', html, re.S)
            self.assertIsNotNone(m, f"Missing counter card {card_id}")
            return int(m.group(1))

        def card_href(html, card_id):
            m = re.search(rf'href="([^"]+)"[^>]*id="{card_id}"', html)
            self.assertIsNotNone(m, f"Missing href on card {card_id}")
            return m.group(1)

        with self.app.app_context():
            tech1 = query_one(
                "SELECT t.id FROM technicians t JOIN users u ON u.id = t.user_id WHERE u.username = 'tech1'"
            )
            tech2 = query_one(
                "SELECT t.id FROM technicians t JOIN users u ON u.id = t.user_id WHERE u.username = 'tech2'"
            )
            # Clear seeded tasks and insert exact per-technician records across all statuses
            execute_db("DELETE FROM maintenance_records")
            execute_db(
                """
                INSERT INTO maintenance_records (request_code, technician_id, title, priority, status)
                VALUES
                    ('MNT-T1-P1', ?, 'Tech1 Pending 1', 'high', 'Pending'),
                    ('MNT-T1-P2', ?, 'Tech1 Pending 2', 'medium', 'Pending'),
                    ('MNT-T1-A1', ?, 'Tech1 Assigned', 'low', 'Assigned'),
                    ('MNT-T1-I1', ?, 'Tech1 In Progress', 'critical', 'In Progress'),
                    ('MNT-T1-C1', ?, 'Tech1 Completed', 'medium', 'Completed'),
                    ('MNT-T1-R1', ?, 'Tech1 Rejected', 'low', 'Rejected'),
                    ('MNT-T2-P1', ?, 'Tech2 Pending', 'high', 'Pending'),
                    ('MNT-T2-C1', ?, 'Tech2 Completed', 'low', 'Completed'),
                    ('MNT-T2-R1', ?, 'Tech2 Rejected', 'critical', 'Rejected')
                """,
                (
                    tech1["id"], tech1["id"], tech1["id"],
                    tech1["id"], tech1["id"], tech1["id"],
                    tech2["id"], tech2["id"], tech2["id"],
                ),
            )

        # Verify tech1 sees only their own counts (6 total: 2 Pending, 1 Assigned, 1 In Progress, 1 Completed, 1 Rejected)
        self.login("tech1", "Tech@123")
        resp = self.client.get("/technician/dashboard")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        self.assertEqual(card_value(html, "taskCountTotal"), 6)
        self.assertEqual(card_value(html, "taskCountPending"), 2)
        self.assertEqual(card_value(html, "taskCountInProgress"), 1)
        self.assertEqual(card_value(html, "taskCountCompleted"), 1)
        self.assertEqual(card_value(html, "taskCountRejected"), 1)

        # Follow each clickable card and confirm exact filtered rows
        expected_links = [
            ("taskCountTotal", "/technician/tasks", 6, {"MNT-T1-P1", "MNT-T1-P2", "MNT-T1-A1", "MNT-T1-I1", "MNT-T1-C1", "MNT-T1-R1"}),
            ("taskCountPending", "/technician/tasks?status=Pending", 2, {"MNT-T1-P1", "MNT-T1-P2"}),
            ("taskCountInProgress", "/technician/tasks?status=In+Progress", 1, {"MNT-T1-I1"}),
            ("taskCountCompleted", "/technician/tasks?status=Completed", 1, {"MNT-T1-C1"}),
            ("taskCountRejected", "/technician/tasks?status=Rejected", 1, {"MNT-T1-R1"}),
        ]
        for card_id, expected_url, expected_count, expected_codes in expected_links:
            href = card_href(html, card_id)
            self.assertEqual(href.replace("%20", "+"), expected_url)
            list_resp = self.client.get(href)
            self.assertEqual(list_resp.status_code, 200)
            codes = set(code_re.findall(list_resp.get_data(as_text=True)))
            self.assertEqual(len(codes), expected_count)
            self.assertEqual(codes, expected_codes)
            self.assertTrue(all(not c.startswith("MNT-T2-") for c in codes))

        # Verify refresh reflects updated database counts
        with self.app.app_context():
            execute_db("UPDATE maintenance_records SET status = 'Completed' WHERE request_code = 'MNT-T1-P2'")
        resp_refreshed = self.client.get("/technician/dashboard")
        html_refreshed = resp_refreshed.get_data(as_text=True)
        self.assertEqual(card_value(html_refreshed, "taskCountPending"), 1)
        self.assertEqual(card_value(html_refreshed, "taskCountCompleted"), 2)
        self.logout()

        # Verify tech2 sees only their own counts (3 total: 1 Pending, 0 In Progress, 1 Completed, 1 Rejected)
        self.login("tech2", "Tech@123")
        resp_t2 = self.client.get("/technician/dashboard")
        self.assertEqual(resp_t2.status_code, 200)
        html_t2 = resp_t2.get_data(as_text=True)
        self.assertEqual(card_value(html_t2, "taskCountTotal"), 3)
        self.assertEqual(card_value(html_t2, "taskCountPending"), 1)
        self.assertEqual(card_value(html_t2, "taskCountInProgress"), 0)
        self.assertEqual(card_value(html_t2, "taskCountCompleted"), 1)
        self.assertEqual(card_value(html_t2, "taskCountRejected"), 1)

    def test_technician_maintenance_status_filter(self):
        code_re = re.compile(r'<td class="fw-semibold">([^<]+)</td>')

        with self.app.app_context():
            tech1 = query_one(
                "SELECT t.id FROM technicians t JOIN users u ON u.id = t.user_id WHERE u.username = 'tech1'"
            )
            tech2 = query_one(
                "SELECT t.id FROM technicians t JOIN users u ON u.id = t.user_id WHERE u.username = 'tech2'"
            )
            execute_db("DELETE FROM maintenance_records")
            execute_db(
                """
                INSERT INTO maintenance_records (request_code, technician_id, title, priority, status, created_at)
                VALUES
                    ('FLT-P-1', ?, 'Pending Low', 'low', 'Pending', '2026-01-01 09:00:00'),
                    ('FLT-P-2', ?, 'Pending Critical', 'critical', 'Pending', '2026-02-01 09:00:00'),
                    ('FLT-A-1', ?, 'Assigned Task', 'medium', 'Assigned', '2026-03-01 09:00:00'),
                    ('FLT-I-1', ?, 'In Progress Task', 'high', 'In Progress', '2026-04-01 09:00:00'),
                    ('FLT-C-1', ?, 'Completed Task', 'low', 'Completed', '2026-05-01 09:00:00'),
                    ('FLT-R-1', ?, 'Rejected Task', 'medium', 'Rejected', '2026-06-01 09:00:00'),
                    ('FLT-OTHER-P', ?, 'Other Tech Pending', 'critical', 'Pending', '2026-07-01 09:00:00'),
                    ('FLT-OTHER-R', ?, 'Other Tech Rejected', 'high', 'Rejected', '2026-08-01 09:00:00')
                """,
                (
                    tech1["id"], tech1["id"], tech1["id"],
                    tech1["id"], tech1["id"], tech1["id"],
                    tech2["id"], tech2["id"],
                ),
            )

        self.login("tech1", "Tech@123")

        # Dropdown renders all required options
        resp_all = self.client.get("/technician/tasks")
        self.assertEqual(resp_all.status_code, 200)
        html_all = resp_all.get_data(as_text=True)
        for option_label in ("All Statuses", "Pending", "Assigned", "In Progress", "Completed", "Rejected"):
            self.assertIn(option_label, html_all)
        self.assertIn("Filter by Status", html_all)
        self.assertIn('<option value="" selected>All Statuses</option>', html_all)
        self.assertEqual(
            set(code_re.findall(html_all)),
            {"FLT-P-1", "FLT-P-2", "FLT-A-1", "FLT-I-1", "FLT-C-1", "FLT-R-1"},
        )
        self.assertNotIn("FLT-OTHER-P", html_all)
        self.assertNotIn("FLT-OTHER-R", html_all)

        # Each individual status filters strictly to tech1's matching records and stays selected
        status_expectations = [
            ("Pending", {"FLT-P-1", "FLT-P-2"}),
            ("Assigned", {"FLT-A-1"}),
            ("In Progress", {"FLT-I-1"}),
            ("Completed", {"FLT-C-1"}),
            ("Rejected", {"FLT-R-1"}),
        ]
        for status_value, expected_codes in status_expectations:
            resp = self.client.get(f"/technician/tasks?status={status_value.replace(' ', '+')}")
            self.assertEqual(resp.status_code, 200)
            html = resp.get_data(as_text=True)
            self.assertEqual(set(code_re.findall(html)), expected_codes)
            self.assertIn(f'<option value="{status_value}" selected>{status_value}</option>', html)
            self.assertNotIn("FLT-OTHER-", html)

        # Explicit status overrides view_mode so choosing Rejected from Pending tab works
        resp_override = self.client.get("/technician/tasks?view=pending&status=Rejected")
        self.assertEqual(resp_override.status_code, 200)
        self.assertEqual(code_re.findall(resp_override.get_data(as_text=True)), ["FLT-R-1"])

        # Combined status filter + sorting (newest / oldest / priority)
        resp_prio = self.client.get("/technician/tasks?status=Pending&sort=priority")
        self.assertEqual(resp_prio.status_code, 200)
        html_prio = resp_prio.get_data(as_text=True)
        self.assertEqual(code_re.findall(html_prio), ["FLT-P-2", "FLT-P-1"])
        self.assertIn('<option value="Pending" selected>Pending</option>', html_prio)
        self.assertIn('<option value="priority" selected>', html_prio)

        resp_oldest = self.client.get("/technician/tasks?status=Pending&sort=oldest")
        self.assertEqual(resp_oldest.status_code, 200)
        self.assertEqual(code_re.findall(resp_oldest.get_data(as_text=True)), ["FLT-P-1", "FLT-P-2"])

        # Invalid status falls back safely to All Statuses
        resp_invalid = self.client.get("/technician/tasks?status=InvalidStatus")
        self.assertEqual(resp_invalid.status_code, 200)
        html_invalid = resp_invalid.get_data(as_text=True)
        self.assertIn('<option value="" selected>All Statuses</option>', html_invalid)
        self.assertEqual(len(code_re.findall(html_invalid)), 6)
        self.assertNotIn("FLT-OTHER-", html_invalid)

        # Empty-state message when no work orders match the selected status
        with self.app.app_context():
            execute_db("DELETE FROM maintenance_records WHERE status = 'Rejected'")
        resp_empty = self.client.get("/technician/tasks?status=Rejected")
        self.assertEqual(resp_empty.status_code, 200)
        html_empty = resp_empty.get_data(as_text=True)
        self.assertIn("No Rejected work orders found", html_empty)
        self.assertIn("Show All Statuses", html_empty)

        # Tech2 isolation
        self.logout()
        self.login("tech2", "Tech@123")
        resp_t2 = self.client.get("/technician/tasks?status=Pending")
        self.assertEqual(resp_t2.status_code, 200)
        self.assertEqual(code_re.findall(resp_t2.get_data(as_text=True)), ["FLT-OTHER-P"])

    def test_technician_work_order_search_and_isolation(self):
        code_re = re.compile(r'<td class="fw-semibold">([^<]+)</td>')

        with self.app.app_context():
            tech1 = query_one(
                "SELECT t.id FROM technicians t JOIN users u ON u.id = t.user_id WHERE u.username = 'tech1'"
            )
            tech2 = query_one(
                "SELECT t.id FROM technicians t JOIN users u ON u.id = t.user_id WHERE u.username = 'tech2'"
            )
            consumer = query_one(
                """
                SELECT con.id, con.consumer_code, con.service_area, u.full_name, c.id AS conn_id
                FROM consumers con
                JOIN users u ON u.id = con.user_id
                JOIN connections c ON c.consumer_id = con.id
                ORDER BY con.id ASC
                LIMIT 1
                """
            )
            execute_db("DELETE FROM maintenance_records")
            cmp_id = execute_db(
                """
                INSERT INTO complaints (complaint_code, consumer_id, connection_id, subject, description, status)
                VALUES ('CMP-SRCH-1', ?, ?, 'Flickering Lamp Issue', 'Transformer humming loudly at midnight', 'Assigned')
                """,
                (consumer["id"], consumer["conn_id"]),
            )
            t1_id = execute_db(
                """
                INSERT INTO maintenance_records (
                    request_code, technician_id, consumer_id, connection_id, complaint_id,
                    title, description, priority, status, created_at
                ) VALUES ('MNT-SRCH-101', ?, ?, ?, ?, 'Check Flicker', 'Inspect panel breaker', 'high', 'Pending', '2026-06-01 09:00:00')
                """,
                (tech1["id"], consumer["id"], consumer["conn_id"], cmp_id),
            )
            execute_db(
                """
                INSERT INTO maintenance_records (
                    request_code, technician_id, title, description, priority, status, created_at
                ) VALUES ('MNT-SRCH-202', ?, 'Routine Pole Audit', 'Visual line check', 'critical', 'Pending', '2026-07-01 09:00:00')
                """,
                (tech1["id"],),
            )
            execute_db(
                """
                INSERT INTO maintenance_records (
                    request_code, technician_id, consumer_id, connection_id, complaint_id,
                    title, description, priority, status, created_at
                ) VALUES ('MNT-T2-SECRET', ?, ?, ?, ?, 'Secret Task', 'Transformer humming loudly at midnight', 'critical', 'Pending', '2026-08-01 09:00:00')
                """,
                (tech2["id"], consumer["id"], consumer["conn_id"], cmp_id),
            )

        self.login("tech1", "Tech@123")

        # 1. Search by numeric work order ID
        resp_id = self.client.get(f"/technician/tasks?q={t1_id}")
        self.assertEqual(resp_id.status_code, 200)
        self.assertEqual(code_re.findall(resp_id.get_data(as_text=True)), ["MNT-SRCH-101"])

        # 2. Case-insensitive partial search by work order code
        resp_code = self.client.get("/technician/tasks?q=srch-10")
        self.assertEqual(resp_code.status_code, 200)
        html_code = resp_code.get_data(as_text=True)
        self.assertEqual(code_re.findall(html_code), ["MNT-SRCH-101"])
        self.assertIn('value="srch-10"', html_code)

        # 3. Case-insensitive search by consumer name
        resp_name = self.client.get(f"/technician/tasks?q={consumer['full_name'].split()[0].upper()}")
        self.assertEqual(resp_name.status_code, 200)
        self.assertEqual(code_re.findall(resp_name.get_data(as_text=True)), ["MNT-SRCH-101"])

        # 4. Case-insensitive search by consumer code
        resp_ccode = self.client.get(f"/technician/tasks?q={consumer['consumer_code'].lower()}")
        self.assertEqual(resp_ccode.status_code, 200)
        self.assertEqual(code_re.findall(resp_ccode.get_data(as_text=True)), ["MNT-SRCH-101"])

        # 5. Case-insensitive partial search by linked complaint description (must isolate tech2!)
        resp_desc = self.client.get("/technician/tasks?q=transformer+humming")
        self.assertEqual(resp_desc.status_code, 200)
        html_desc = resp_desc.get_data(as_text=True)
        self.assertEqual(code_re.findall(html_desc), ["MNT-SRCH-101"])
        self.assertNotIn("MNT-T2-SECRET", html_desc)

        # 6. Case-insensitive search by service area (must isolate tech2!)
        resp_area = self.client.get(f"/technician/tasks?q={consumer['service_area'].lower()}")
        self.assertEqual(resp_area.status_code, 200)
        html_area = resp_area.get_data(as_text=True)
        self.assertEqual(code_re.findall(html_area), ["MNT-SRCH-101"])
        self.assertNotIn("MNT-T2-SECRET", html_area)

        # 7. Combined search + status filter + sorting + clear-search link preserving status & sort
        resp_combo = self.client.get("/technician/tasks?q=srch&status=Pending&sort=priority")
        self.assertEqual(resp_combo.status_code, 200)
        html_combo = resp_combo.get_data(as_text=True)
        self.assertEqual(code_re.findall(html_combo), ["MNT-SRCH-202", "MNT-SRCH-101"])
        self.assertIn('id="clearTaskSearch"', html_combo)
        self.assertIn('href="/technician/tasks?status=Pending&amp;sort=priority"', html_combo)

        # 8. Clear search button hidden when search is empty
        resp_plain = self.client.get("/technician/tasks?status=Pending&sort=priority")
        self.assertEqual(resp_plain.status_code, 200)
        self.assertNotIn('id="clearTaskSearch"', resp_plain.get_data(as_text=True))

        # 9. Empty search results message
        resp_empty = self.client.get("/technician/tasks?q=no-match-task-999")
        self.assertEqual(resp_empty.status_code, 200)
        html_empty = resp_empty.get_data(as_text=True)
        self.assertIn("No matching work orders found", html_empty)
        self.assertIn("no-match-task-999", html_empty)
        self.assertIn("Clear Search", html_empty)

        # 10. Technician 2 sees only their own record for the same query
        self.logout()
        self.login("tech2", "Tech@123")
        resp_t2 = self.client.get("/technician/tasks?q=transformer+humming")
        self.assertEqual(resp_t2.status_code, 200)
        self.assertEqual(code_re.findall(resp_t2.get_data(as_text=True)), ["MNT-T2-SECRET"])

    def test_technician_inline_task_status_update_and_security(self):
        def card_value(html, card_id):
            m = re.search(rf'id="{card_id}".*?<div class="pg-kpi-value">(\d+)</div>', html, re.S)
            self.assertIsNotNone(m, f"Missing counter card {card_id}")
            return int(m.group(1))

        with self.app.app_context():
            tech1 = query_one(
                "SELECT t.id FROM technicians t JOIN users u ON u.id = t.user_id WHERE u.username = 'tech1'"
            )
            tech2 = query_one(
                "SELECT t.id FROM technicians t JOIN users u ON u.id = t.user_id WHERE u.username = 'tech2'"
            )
            execute_db("DELETE FROM maintenance_records")
            task_id = execute_db(
                """
                INSERT INTO maintenance_records (
                    request_code, technician_id, title, visit_notes, inspection_details,
                    priority, status, created_at
                ) VALUES ('MNT-UPD-1', ?, 'Breaker Check', 'Existing note', 'Existing details', 'high', 'Pending', '2026-09-01 09:00:00')
                """,
                (tech1["id"],),
            )
            other_task_id = execute_db(
                """
                INSERT INTO maintenance_records (request_code, technician_id, title, priority, status)
                VALUES ('MNT-UPD-T2', ?, 'Other Tech Task', 'medium', 'Pending')
                """,
                (tech2["id"],),
            )

        self.login("tech1", "Tech@123")
        token = self.get_csrf("/technician/tasks")

        # 1 & 2. Update through every allowed status while preserving search, filter, sort, and notes
        for new_status in ("Assigned", "In Progress", "Completed", "Rejected", "Pending"):
            resp = self.client.post(
                f"/technician/tasks/{task_id}",
                data={
                    "csrf_token": token,
                    "return_to": "tasks",
                    "status": new_status,
                    "q": "MNT-UPD",
                    "filter_status": new_status,
                    "sort": "priority",
                },
                follow_redirects=False,
            )
            self.assertEqual(resp.status_code, 302)
            self.assertIn("/technician/tasks?", resp.headers["Location"])
            self.assertIn("q=MNT-UPD", resp.headers["Location"])
            self.assertIn(f"status={new_status.replace(' ', '+')}", resp.headers["Location"].replace("%20", "+"))
            self.assertIn("sort=priority", resp.headers["Location"])

            follow = self.client.get(resp.headers["Location"])
            self.assertEqual(follow.status_code, 200)
            html = follow.get_data(as_text=True)
            self.assertIn(f"Task MNT-UPD-1 updated to {new_status}.", html)
            self.assertIn('value="MNT-UPD"', html)
            self.assertIn('<option value="priority" selected>', html)
            self.assertIn(f">{new_status}</span>", html)

            with self.app.app_context():
                row = query_one(
                    "SELECT status, visit_notes, inspection_details FROM maintenance_records WHERE id = ?",
                    (task_id,),
                )
                self.assertEqual(row["status"], new_status)
                self.assertEqual(row["visit_notes"], "Existing note")
                self.assertEqual(row["inspection_details"], "Existing details")

        # 3. Invalid status rejected and leaves DB unchanged
        resp_invalid = self.client.post(
            f"/technician/tasks/{task_id}",
            data={
                "csrf_token": token,
                "return_to": "tasks",
                "status": "InvalidStatus",
                "q": "MNT-UPD",
                "sort": "oldest",
            },
            follow_redirects=True,
        )
        self.assertEqual(resp_invalid.status_code, 200)
        self.assertIn("Invalid maintenance status.", resp_invalid.get_data(as_text=True))
        with self.app.app_context():
            self.assertEqual(
                query_one("SELECT status FROM maintenance_records WHERE id = ?", (task_id,))["status"],
                "Pending",
            )

        # 4. Unauthorized update to another technician's task rejected (403)
        resp_unauth = self.client.post(
            f"/technician/tasks/{other_task_id}",
            data={"csrf_token": token, "return_to": "tasks", "status": "Completed"},
        )
        self.assertEqual(resp_unauth.status_code, 403)
        with self.app.app_context():
            self.assertEqual(
                query_one("SELECT status FROM maintenance_records WHERE id = ?", (other_task_id,))["status"],
                "Pending",
            )

        # 5. Nonexistent work order returns 404
        resp_missing = self.client.post(
            "/technician/tasks/999999",
            data={"csrf_token": token, "return_to": "tasks", "status": "Completed"},
        )
        self.assertEqual(resp_missing.status_code, 404)

        # 7. Dashboard Task Summary counters reflect updated status immediately
        self.client.post(
            f"/technician/tasks/{task_id}",
            data={"csrf_token": token, "return_to": "tasks", "status": "Completed"},
        )
        dash_html = self.client.get("/technician/dashboard").get_data(as_text=True)
        self.assertEqual(card_value(dash_html, "taskCountTotal"), 1)
        self.assertEqual(card_value(dash_html, "taskCountPending"), 0)
        self.assertEqual(card_value(dash_html, "taskCountCompleted"), 1)

    def test_technician_recent_maintenance_section(self):
        with self.app.app_context():
            tech1 = query_one(
                "SELECT t.id FROM technicians t JOIN users u ON u.id = t.user_id WHERE u.username = 'tech1'"
            )
            tech2 = query_one(
                "SELECT t.id FROM technicians t JOIN users u ON u.id = t.user_id WHERE u.username = 'tech2'"
            )
            consumer = query_one(
                """
                SELECT con.id, u.full_name
                FROM consumers con
                JOIN users u ON u.id = con.user_id
                ORDER BY con.id ASC
                LIMIT 1
                """
            )
            execute_db("DELETE FROM maintenance_records")

        # Empty state when technician has no maintenance records
        self.login("tech1", "Tech@123")
        resp_empty = self.client.get("/technician/dashboard")
        self.assertEqual(resp_empty.status_code, 200)
        html_empty = resp_empty.get_data(as_text=True)
        self.assertIn('id="recentMaintenanceSection"', html_empty)
        self.assertIn("No maintenance records yet", html_empty)
        self.assertEqual(html_empty.count("data-recent-maintenance-row"), 0)

        # Insert 6 records for tech1 and 1 newer record for tech2
        with self.app.app_context():
            for idx in range(1, 7):
                execute_db(
                    """
                    INSERT INTO maintenance_records (
                        request_code, technician_id, consumer_id, title,
                        maintenance_type, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'meter_repair', ?, ?, ?)
                    """,
                    (
                        f"MNT-REC-{idx}",
                        tech1["id"],
                        consumer["id"],
                        f"Maintenance {idx}",
                        "Completed" if idx % 2 == 0 else "In Progress",
                        f"2026-0{idx}-01 10:00:00",
                        f"2026-0{idx}-15 14:30:00",
                    ),
                )
            execute_db(
                """
                INSERT INTO maintenance_records (
                    request_code, technician_id, consumer_id, title,
                    maintenance_type, status, created_at, updated_at
                ) VALUES ('MNT-T2-LATEST', ?, ?, 'Other Tech Latest', 'line_fault', 'Pending', '2026-12-01 10:00:00', '2026-12-20 16:45:00')
                """,
                (tech2["id"], consumer["id"]),
            )

        resp = self.client.get("/technician/dashboard")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        section_match = re.search(r'id="recentMaintenanceSection".*?</table>', html, re.S)
        self.assertIsNotNone(section_match)
        section_html = section_match.group(0)

        # Exactly latest 5 records for tech1, newest updated_at first, excluding oldest (MNT-REC-1) and tech2
        self.assertEqual(section_html.count("data-recent-maintenance-row"), 5)
        rendered_codes = re.findall(r">(MNT-REC-\d+)</a>", section_html)
        self.assertEqual(
            rendered_codes,
            ["MNT-REC-6", "MNT-REC-5", "MNT-REC-4", "MNT-REC-3", "MNT-REC-2"],
        )
        self.assertNotIn("MNT-REC-1", section_html)
        self.assertNotIn("MNT-T2-LATEST", section_html)
        self.assertIn(consumer["full_name"], section_html)
        self.assertIn("Meter Repair", section_html)
        self.assertIn("2026-06-15 14:30", section_html)
        self.assertIn("Completed", section_html)

        # Existing dashboard sections remain intact
        self.assertIn("Active Maintenance Assignments", html)
        self.assertIn("Assigned Service Areas", html)
        self.assertIn('id="technicianTaskSummary"', html)

    def test_consumer_monthly_usage_percentage_indicator(self):
        from routes.consumer import _calculate_usage_comparison

        # Unit checks covering increase, decrease, flat, missing, zero, and empty data
        up = _calculate_usage_comparison(["2026-11", "2026-12"], [100.0, 125.0])
        self.assertEqual(up["direction"], "up")
        self.assertEqual(up["percent_change"], 25.0)

        down = _calculate_usage_comparison(["2026-11", "2026-12"], [200.0, 150.0])
        self.assertEqual(down["direction"], "down")
        self.assertEqual(down["percent_change"], -25.0)

        flat = _calculate_usage_comparison(["2026-11", "2026-12"], [150.0, 150.0])
        self.assertEqual(flat["direction"], "flat")
        self.assertEqual(flat["percent_change"], 0.0)

        single = _calculate_usage_comparison(["2026-12"], [180.0])
        self.assertEqual(single["direction"], "none")
        self.assertEqual(single["status_note"], "No previous month data")

        zero_prev = _calculate_usage_comparison(["2026-11", "2026-12"], [0.0, 150.0])
        self.assertEqual(zero_prev["direction"], "none")
        self.assertEqual(zero_prev["status_note"], "Previous month usage was 0 kWh")

        empty = _calculate_usage_comparison([], [])
        self.assertEqual(empty["current_units"], 0.0)
        self.assertEqual(empty["direction"], "none")

        # End-to-end Consumer dashboard rendering with real SQLite meter_readings
        with self.app.app_context():
            con = query_one(
                """
                SELECT con.id, c.id AS conn_id, m.id AS meter_id
                FROM consumers con
                JOIN users u ON u.id = con.user_id
                JOIN connections c ON c.consumer_id = con.id
                LEFT JOIN meters m ON m.connection_id = c.id
                WHERE u.username = 'consumer1'
                LIMIT 1
                """
            )
            execute_db("DELETE FROM bills WHERE connection_id = ?", (con["conn_id"],))
            execute_db("DELETE FROM meter_readings WHERE connection_id = ?", (con["conn_id"],))
            execute_db(
                """
                INSERT INTO meter_readings (connection_id, meter_id, billing_period, reading_date, previous_reading, current_reading, consumption_units, status)
                VALUES
                    (?, ?, '2026-11', '2026-11-28', 0, 100, 100, 'verified'),
                    (?, ?, '2026-12', '2026-12-28', 100, 225, 125, 'verified')
                """,
                (con["conn_id"], con["meter_id"], con["conn_id"], con["meter_id"]),
            )

        self.login("consumer1", "Consumer@123")
        resp_up = self.client.get("/consumer/dashboard")
        self.assertEqual(resp_up.status_code, 200)
        html_up = resp_up.get_data(as_text=True)
        self.assertIn('id="monthlyUsagePercentage"', html_up)
        self.assertIn("125.0", html_up)
        self.assertIn("bi-arrow-up-right", html_up)
        self.assertIn("+25.0% vs 2026-11", html_up)

        # Reduced usage shows downward indicator
        with self.app.app_context():
            execute_db(
                "UPDATE meter_readings SET current_reading = 180, consumption_units = 80 WHERE connection_id = ? AND billing_period = '2026-12'",
                (con["conn_id"],),
            )
        resp_down = self.client.get("/consumer/dashboard")
        self.assertEqual(resp_down.status_code, 200)
        html_down = resp_down.get_data(as_text=True)
        self.assertIn("bi-arrow-down-right", html_down)
        self.assertIn("-20.0% vs 2026-11", html_down)

        # Zero previous-month usage handled safely
        with self.app.app_context():
            execute_db(
                "UPDATE meter_readings SET current_reading = 0, consumption_units = 0 WHERE connection_id = ? AND billing_period = '2026-11'",
                (con["conn_id"],),
            )
        resp_zero = self.client.get("/consumer/dashboard")
        self.assertEqual(resp_zero.status_code, 200)
        self.assertIn("Previous month usage was 0 kWh", resp_zero.get_data(as_text=True))

        # Single month reading handled safely
        with self.app.app_context():
            execute_db(
                "DELETE FROM meter_readings WHERE connection_id = ? AND billing_period = '2026-11'",
                (con["conn_id"],),
            )
        resp_single = self.client.get("/consumer/dashboard")
        self.assertEqual(resp_single.status_code, 200)
        self.assertIn("No previous month data", resp_single.get_data(as_text=True))

    def test_consumer_bill_status_badges(self):
        from routes.consumer import _consumer_bill_status_badge

        # Direct helper checks for all supported, empty, and unknown statuses
        self.assertEqual(_consumer_bill_status_badge("paid"), ("success", "bi-check-circle-fill", "Paid"))
        self.assertEqual(_consumer_bill_status_badge("PAID"), ("success", "bi-check-circle-fill", "Paid"))
        self.assertEqual(_consumer_bill_status_badge("pending"), ("warning", "bi-hourglass-split", "Pending"))
        self.assertEqual(_consumer_bill_status_badge("overdue"), ("danger", "bi-exclamation-octagon-fill", "Overdue"))
        self.assertEqual(_consumer_bill_status_badge("cancelled"), ("secondary", "bi-x-circle-fill", "Cancelled"))
        self.assertEqual(_consumer_bill_status_badge("partial"), ("info", "bi-pie-chart-fill", "Partial"))
        self.assertEqual(_consumer_bill_status_badge("  mystery "), ("secondary", "bi-question-circle", "Mystery"))
        self.assertEqual(_consumer_bill_status_badge(""), ("secondary", "bi-question-circle", "Unknown"))
        self.assertEqual(_consumer_bill_status_badge(None), ("secondary", "bi-question-circle", "Unknown"))

        # End-to-end rendered badges in /consumer/bills from real SQLite records
        with self.app.app_context():
            con = query_one(
                """
                SELECT con.id, c.id AS conn_id, c.tariff_id, m.id AS meter_id
                FROM consumers con
                JOIN users u ON u.id = con.user_id
                JOIN connections c ON c.consumer_id = con.id
                LEFT JOIN meters m ON m.connection_id = c.id
                WHERE u.username = 'consumer1'
                LIMIT 1
                """
            )
            execute_db("DELETE FROM bills WHERE consumer_id = ?", (con["id"],))
            execute_db("DELETE FROM meter_readings WHERE connection_id = ?", (con["conn_id"],))
            for idx, (st, amt_paid) in enumerate(
                [("paid", 500), ("pending", 0), ("overdue", 0), ("cancelled", 0), ("partial", 200)],
                start=1,
            ):
                period = f"2026-0{idx}"
                due = "2020-01-01" if st == "overdue" else "2099-12-31"
                rid = execute_db(
                    """
                    INSERT INTO meter_readings (connection_id, meter_id, billing_period, reading_date, previous_reading, current_reading, consumption_units, status)
                    VALUES (?, ?, ?, ?, 0, 100, 100, 'pending')
                    """,
                    (con["conn_id"], con["meter_id"], period, f"{period}-20"),
                )
                execute_db(
                    """
                    INSERT INTO bills (
                        bill_number, connection_id, consumer_id, meter_reading_id, tariff_id,
                        billing_period, issue_date, due_date, previous_reading, current_reading,
                        units_consumed, energy_charge, fixed_charge, additional_charge,
                        tax_amount, late_fee, total_amount, amount_paid, breakdown_json, status
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 100, 100, 400, 50, 0, 50, 0, 500, ?, '{}', ?)
                    """,
                    (
                        f"PG-BADGE-{idx}", con["conn_id"], con["id"], rid, con["tariff_id"],
                        period, f"{period}-21", due, amt_paid, st,
                    ),
                )

        self.login("consumer1", "Consumer@123")
        resp = self.client.get("/consumer/bills")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        self.assertIn("badge-soft-success", html)
        self.assertIn("bi-check-circle-fill", html)
        self.assertIn("Paid", html)
        self.assertIn("badge-soft-warning", html)
        self.assertIn("bi-hourglass-split", html)
        self.assertIn("Pending", html)
        self.assertIn("badge-soft-danger", html)
        self.assertIn("bi-exclamation-octagon-fill", html)
        self.assertIn("Overdue", html)
        self.assertIn("badge-soft-secondary", html)
        self.assertIn("bi-x-circle-fill", html)
        self.assertIn("Cancelled", html)
        self.assertIn("badge-soft-info", html)
        self.assertIn("bi-pie-chart-fill", html)
        self.assertIn("Partial", html)

        # Pay button preserved for unpaid statuses, filter works, global status_badge filter untouched
        self.assertIn("/pay", html)
        resp_paid = self.client.get("/consumer/bills?status=paid")
        self.assertEqual(resp_paid.status_code, 200)
        self.assertIn("PG-BADGE-1", resp_paid.get_data(as_text=True))
        self.assertNotIn("PG-BADGE-2", resp_paid.get_data(as_text=True))
        self.assertEqual(self.app.jinja_env.filters["status_badge"]("cancelled"), "dark")

    def test_consumer_bill_prev_next_navigation_and_isolation(self):
        with self.app.app_context():
            con1_bills = query_all(
                """
                SELECT b.id, b.bill_number, b.billing_period
                FROM bills b
                JOIN consumers con ON con.id = b.consumer_id
                JOIN users u ON u.id = con.user_id
                WHERE u.username = 'consumer1'
                ORDER BY b.billing_period ASC, b.id ASC
                """
            )
            con2_bill = query_one(
                """
                SELECT b.id
                FROM bills b
                JOIN consumers con ON con.id = b.consumer_id
                JOIN users u ON u.id = con.user_id
                WHERE u.username = 'consumer2'
                LIMIT 1
                """
            )
        self.assertGreaterEqual(len(con1_bills), 3)
        oldest, middle, newest = con1_bills[0], con1_bills[1], con1_bills[-1]
        prev_of_middle = con1_bills[0]
        next_of_middle = con1_bills[2]

        self.login("consumer1", "Consumer@123")

        # Oldest bill: Previous disabled, Next links to second-oldest
        resp_old = self.client.get(f"/consumer/bills/{oldest['id']}")
        self.assertEqual(resp_old.status_code, 200)
        html_old = resp_old.get_data(as_text=True)
        self.assertIn('id="prevBillDisabled"', html_old)
        self.assertNotIn('id="prevBillLink"', html_old)
        self.assertIn(f'href="/consumer/bills/{middle["id"]}" id="nextBillLink"', html_old)
        self.assertIn("Download PDF", html_old)

        # Middle bill: both Previous and Next enabled and point to consumer1's adjacent bills
        resp_mid = self.client.get(f"/consumer/bills/{middle['id']}")
        self.assertEqual(resp_mid.status_code, 200)
        html_mid = resp_mid.get_data(as_text=True)
        self.assertIn(f'href="/consumer/bills/{prev_of_middle["id"]}" id="prevBillLink"', html_mid)
        self.assertIn(f'href="/consumer/bills/{next_of_middle["id"]}" id="nextBillLink"', html_mid)
        self.assertNotIn(f"/consumer/bills/{con2_bill['id']}", html_mid)

        # Newest bill: Previous enabled, Next disabled
        resp_new = self.client.get(f"/consumer/bills/{newest['id']}")
        self.assertEqual(resp_new.status_code, 200)
        html_new = resp_new.get_data(as_text=True)
        self.assertIn(f'href="/consumer/bills/{con1_bills[-2]["id"]}" id="prevBillLink"', html_new)
        self.assertIn('id="nextBillDisabled"', html_new)
        self.assertNotIn('id="nextBillLink"', html_new)

        # Isolation: consumer1 still cannot open consumer2's bill directly
        self.assertEqual(self.client.get(f"/consumer/bills/{con2_bill['id']}").status_code, 403)

    def test_consumer_consumption_sorting(self):
        period_re = re.compile(r'<tr><td class="fw-semibold">(\d{4}-\d{2})</td>')

        with self.app.app_context():
            con = query_one(
                """
                SELECT con.id, c.id AS conn_id, m.id AS meter_id
                FROM consumers con
                JOIN users u ON u.id = con.user_id
                JOIN connections c ON c.consumer_id = con.id
                LEFT JOIN meters m ON m.connection_id = c.id
                WHERE u.username = 'consumer1'
                LIMIT 1
                """
            )
            execute_db("DELETE FROM bills WHERE connection_id = ?", (con["conn_id"],))
            execute_db("DELETE FROM meter_readings WHERE connection_id = ?", (con["conn_id"],))
            execute_db(
                """
                INSERT INTO meter_readings (connection_id, meter_id, billing_period, reading_date, previous_reading, current_reading, consumption_units, status)
                VALUES
                    (?, ?, '2026-01', '2026-01-28', 0, 200, 200, 'verified'),
                    (?, ?, '2026-02', '2026-02-28', 200, 280, 80, 'verified'),
                    (?, ?, '2026-03', '2026-03-28', 280, 630, 350, 'verified')
                """,
                (con["conn_id"], con["meter_id"], con["conn_id"], con["meter_id"], con["conn_id"], con["meter_id"]),
            )

        self.login("consumer1", "Consumer@123")

        # Default: Billing Period descending
        resp_default = self.client.get("/consumer/consumption")
        self.assertEqual(resp_default.status_code, 200)
        html_default = resp_default.get_data(as_text=True)
        self.assertEqual(period_re.findall(html_default), ["2026-03", "2026-02", "2026-01"])
        self.assertIn('<option value="period_desc" selected>', html_default)

        # Billing Period ascending
        resp_pasc = self.client.get("/consumer/consumption?sort=period_asc")
        self.assertEqual(resp_pasc.status_code, 200)
        html_pasc = resp_pasc.get_data(as_text=True)
        self.assertEqual(period_re.findall(html_pasc), ["2026-01", "2026-02", "2026-03"])
        self.assertIn('<option value="period_asc" selected>', html_pasc)
        self.assertIn('aria-sort="ascending"', html_pasc)

        # Units consumed descending (350, 200, 80)
        resp_udesc = self.client.get("/consumer/consumption?sort=units_desc")
        self.assertEqual(resp_udesc.status_code, 200)
        html_udesc = resp_udesc.get_data(as_text=True)
        self.assertEqual(period_re.findall(html_udesc), ["2026-03", "2026-01", "2026-02"])
        self.assertIn('<option value="units_desc" selected>', html_udesc)

        # Units consumed ascending (80, 200, 350)
        resp_uasc = self.client.get("/consumer/consumption?sort=units_asc")
        self.assertEqual(resp_uasc.status_code, 200)
        html_uasc = resp_uasc.get_data(as_text=True)
        self.assertEqual(period_re.findall(html_uasc), ["2026-02", "2026-01", "2026-03"])
        self.assertIn('<option value="units_asc" selected>', html_uasc)

        # Invalid sort safely falls back to period_desc
        resp_invalid = self.client.get("/consumer/consumption?sort=invalid;DROP TABLE meter_readings")
        self.assertEqual(resp_invalid.status_code, 200)
        html_invalid = resp_invalid.get_data(as_text=True)
        self.assertEqual(period_re.findall(html_invalid), ["2026-03", "2026-02", "2026-01"])
        self.assertIn('<option value="period_desc" selected>', html_invalid)

        # Totals and chart remain intact
        self.assertIn("630.00 kWh", html_default)
        self.assertIn("210.00 kWh", html_default)
        self.assertIn('id="consChart"', html_default)

    def test_consumer_bill_search_and_invalid_inputs(self):
        with self.app.app_context():
            con1_bill = query_one(
                """
                SELECT b.id, b.bill_number, b.billing_period, b.status
                FROM bills b
                JOIN consumers con ON con.id = b.consumer_id
                JOIN users u ON u.id = con.user_id
                WHERE u.username = 'consumer1' AND b.status = 'paid'
                ORDER BY b.billing_period DESC
                LIMIT 1
                """
            )
            con1_all = query_all(
                """
                SELECT b.bill_number FROM bills b
                JOIN consumers con ON con.id = b.consumer_id
                JOIN users u ON u.id = con.user_id
                WHERE u.username = 'consumer1'
                """
            )
            con2_bill = query_one(
                """
                SELECT b.id, b.bill_number
                FROM bills b
                JOIN consumers con ON con.id = b.consumer_id
                JOIN users u ON u.id = con.user_id
                WHERE u.username = 'consumer2'
                LIMIT 1
                """
            )

        self.assertIsNotNone(con1_bill)
        self.login("consumer1", "Consumer@123")

        # 1. Search by billing period (partial)
        resp_period = self.client.get(f"/consumer/bills?q={con1_bill['billing_period']}")
        self.assertEqual(resp_period.status_code, 200)
        html_period = resp_period.get_data(as_text=True)
        self.assertIn(con1_bill["bill_number"], html_period)
        self.assertIn(f'value="{con1_bill["billing_period"]}"', html_period)
        self.assertIn('id="clearBillSearch"', html_period)
        self.assertNotIn(con2_bill["bill_number"], html_period)

        # 2. Search by numeric bill ID (must isolate consumer2)
        resp_id = self.client.get(f"/consumer/bills?q={con1_bill['id']}")
        self.assertEqual(resp_id.status_code, 200)
        self.assertIn(con1_bill["bill_number"], resp_id.get_data(as_text=True))

        resp_other_id = self.client.get(f"/consumer/bills?q={con2_bill['id']}")
        self.assertEqual(resp_other_id.status_code, 200)
        self.assertNotIn(con2_bill["bill_number"], resp_other_id.get_data(as_text=True))

        # 3. Case-insensitive partial search by bill number
        partial_num = con1_bill["bill_number"].lower()[-6:]
        resp_num = self.client.get(f"/consumer/bills?q={partial_num}")
        self.assertEqual(resp_num.status_code, 200)
        self.assertIn(con1_bill["bill_number"], resp_num.get_data(as_text=True))
        self.assertIn(f"/consumer/bills/{con1_bill['id']}", resp_num.get_data(as_text=True))

        # 4. Case-insensitive search by payment status
        resp_status_q = self.client.get("/consumer/bills?q=PAID")
        self.assertEqual(resp_status_q.status_code, 200)
        html_status_q = resp_status_q.get_data(as_text=True)
        self.assertIn(con1_bill["bill_number"], html_status_q)
        self.assertNotIn(con2_bill["bill_number"], html_status_q)

        # 5. Combined search + status filter; clear-search preserves status filter
        resp_combo = self.client.get(f"/consumer/bills?q={con1_bill['billing_period']}&status=paid")
        self.assertEqual(resp_combo.status_code, 200)
        html_combo = resp_combo.get_data(as_text=True)
        self.assertIn(con1_bill["bill_number"], html_combo)
        self.assertIn('href="/consumer/bills?status=paid" id="clearBillSearch"', html_combo)

        # 6. Clear-search button hidden when no search query is active
        resp_plain = self.client.get("/consumer/bills?status=paid")
        self.assertEqual(resp_plain.status_code, 200)
        self.assertNotIn('id="clearBillSearch"', resp_plain.get_data(as_text=True))

        # 7. Invalid / SQL-injection-like search shows empty state safely
        bad_query = "' OR 1=1 --"
        resp_bad = self.client.get(f"/consumer/bills?q={bad_query}")
        self.assertEqual(resp_bad.status_code, 200)
        html_bad = resp_bad.get_data(as_text=True)
        self.assertIn("No matching bills found", html_bad)
        self.assertIn("Clear Search", html_bad)
        self.assertNotIn(con2_bill["bill_number"], html_bad)

        # 8. Invalid status filter falls back safely to All Status
        resp_invalid_status = self.client.get("/consumer/bills?status=invalidstatus")
        self.assertEqual(resp_invalid_status.status_code, 200)
        html_invalid_status = resp_invalid_status.get_data(as_text=True)
        self.assertIn('<option value="" selected>All Status</option>', html_invalid_status)
        for b in con1_all:
            self.assertIn(b["bill_number"], html_invalid_status)

    def test_consumer_dashboard_copy_id_button(self):
        with self.app.app_context():
            con1 = query_one(
                """
                SELECT con.consumer_code
                FROM consumers con
                JOIN users u ON u.id = con.user_id
                WHERE u.username = 'consumer1'
                """
            )
            con2 = query_one(
                """
                SELECT con.consumer_code
                FROM consumers con
                JOIN users u ON u.id = con.user_id
                WHERE u.username = 'consumer2'
                """
            )

        self.login("consumer1", "Consumer@123")
        resp = self.client.get("/consumer/dashboard")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)

        self.assertIn('id="copyConsumerIdBtn"', html)
        self.assertIn(f'data-consumer-id="{con1["consumer_code"]}"', html)
        self.assertNotIn(f'data-consumer-id="{con2["consumer_code"]}"', html)
        self.assertIn('title="Copy Consumer ID"', html)
        self.assertIn('aria-label="Copy Consumer ID"', html)
        self.assertIn('id="copyConsumerIdFeedback"', html)
        self.assertIn("navigator.clipboard.writeText(consumerId)", html)
        self.assertIn("Consumer ID copied!", html)
        self.assertIn("Unable to copy Consumer ID. Please copy it manually.", html)

    def test_consumer_consumption_summary_cards_and_isolation(self):
        def card_value(html, card_id):
            m = re.search(rf'id="{card_id}".*?<div class="pg-kpi-value">([^<]+)</div>', html, re.S)
            self.assertIsNotNone(m, f"Missing summary card {card_id}")
            return m.group(1).strip()

        with self.app.app_context():
            con1 = query_one(
                """
                SELECT con.id, c.id AS conn_id, m.id AS meter_id
                FROM consumers con
                JOIN users u ON u.id = con.user_id
                JOIN connections c ON c.consumer_id = con.id
                LEFT JOIN meters m ON m.connection_id = c.id
                WHERE u.username = 'consumer1'
                LIMIT 1
                """
            )
            con2 = query_one(
                """
                SELECT con.id, c.id AS conn_id, m.id AS meter_id
                FROM consumers con
                JOIN users u ON u.id = con.user_id
                JOIN connections c ON c.consumer_id = con.id
                LEFT JOIN meters m ON m.connection_id = c.id
                WHERE u.username = 'consumer2'
                LIMIT 1
                """
            )
            execute_db("DELETE FROM bills WHERE connection_id IN (?, ?)", (con1["conn_id"], con2["conn_id"]))
            execute_db("DELETE FROM meter_readings WHERE connection_id IN (?, ?)", (con1["conn_id"], con2["conn_id"]))

        # Empty state for consumer1
        self.login("consumer1", "Consumer@123")
        resp_empty = self.client.get("/consumer/consumption")
        self.assertEqual(resp_empty.status_code, 200)
        html_empty = resp_empty.get_data(as_text=True)
        for cid in ("summaryTotalUsage", "summaryAverageUsage", "summaryHighestUsage", "summaryLowestUsage"):
            self.assertEqual(card_value(html_empty, cid), "0.00 kWh")
        self.assertIn("No readings yet", html_empty)

        # Seed 3 months for consumer1 and an extreme outlier for consumer2 to verify isolation
        with self.app.app_context():
            execute_db(
                """
                INSERT INTO meter_readings (connection_id, meter_id, billing_period, reading_date, previous_reading, current_reading, consumption_units, status)
                VALUES
                    (?, ?, '2026-01', '2026-01-28', 0, 120, 120, 'verified'),
                    (?, ?, '2026-02', '2026-02-28', 120, 200, 80, 'verified'),
                    (?, ?, '2026-03', '2026-03-28', 200, 510, 310, 'verified'),
                    (?, ?, '2026-03', '2026-03-28', 0, 9999, 9999, 'verified')
                """,
                (
                    con1["conn_id"], con1["meter_id"],
                    con1["conn_id"], con1["meter_id"],
                    con1["conn_id"], con1["meter_id"],
                    con2["conn_id"], con2["meter_id"],
                ),
            )

        resp = self.client.get("/consumer/consumption?sort=units_desc")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertEqual(card_value(html, "summaryTotalUsage"), "510.00 kWh")
        self.assertEqual(card_value(html, "summaryAverageUsage"), "170.00 kWh")
        self.assertEqual(card_value(html, "summaryHighestUsage"), "310.00 kWh")
        self.assertEqual(card_value(html, "summaryLowestUsage"), "80.00 kWh")
        self.assertIn("Period: 2026-03", html)
        self.assertIn("Period: 2026-02", html)
        self.assertNotIn("9999", html)
        self.assertIn('<option value="units_desc" selected>', html)

    def test_consumer_bills_csv_export_filters_and_isolation(self):
        import csv
        import io

        with self.app.app_context():
            con1 = query_one(
                "SELECT con.id, con.consumer_code FROM consumers con JOIN users u ON u.id = con.user_id WHERE u.username = 'consumer1'"
            )
            con1_paid = query_one(
                """
                SELECT b.id, b.bill_number, b.billing_period, b.units_consumed, b.total_amount, b.due_date,
                       (SELECT MAX(p.payment_date) FROM payments p WHERE p.bill_id = b.id AND p.consumer_id = b.consumer_id AND p.status = 'Paid') AS payment_date
                FROM bills b
                WHERE b.consumer_id = ? AND b.status = 'paid'
                ORDER BY b.billing_period DESC
                LIMIT 1
                """,
                (con1["id"],),
            )
            con1_all = query_all("SELECT bill_number FROM bills WHERE consumer_id = ?", (con1["id"],))
            con2_bill = query_one(
                """
                SELECT b.bill_number FROM bills b
                JOIN consumers con ON con.id = b.consumer_id
                JOIN users u ON u.id = con.user_id
                WHERE u.username = 'consumer2'
                LIMIT 1
                """
            )

        self.assertIsNotNone(con1_paid)
        self.login("consumer1", "Consumer@123")

        # Button link on /consumer/bills carries active search and status filters
        page_resp = self.client.get(f"/consumer/bills?q={con1_paid['billing_period']}&status=paid")
        self.assertEqual(page_resp.status_code, 200)
        page_html = page_resp.get_data(as_text=True)
        self.assertIn('id="downloadBillsCsvBtn"', page_html)
        self.assertIn(f"/consumer/bills/export-csv?q={con1_paid['billing_period']}&amp;status=paid", page_html)

        # Unfiltered CSV export returns only consumer1 bills with expected headers
        csv_all_resp = self.client.get("/consumer/bills/export-csv")
        self.assertEqual(csv_all_resp.status_code, 200)
        self.assertIn("text/csv", csv_all_resp.content_type)
        self.assertIn("attachment; filename=", csv_all_resp.headers.get("Content-Disposition", ""))
        self.assertIn(".csv", csv_all_resp.headers.get("Content-Disposition", ""))

        parsed_all = list(csv.reader(io.StringIO(csv_all_resp.get_data(as_text=True))))
        self.assertEqual(
            parsed_all[0],
            [
                "Bill ID", "Bill Number", "Billing Period", "Units Consumed",
                "Total Amount", "Payment Status", "Due Date", "Payment Date",
            ],
        )
        exported_numbers = {row[1] for row in parsed_all[1:]}
        self.assertEqual(exported_numbers, {b["bill_number"] for b in con1_all})
        self.assertNotIn(con2_bill["bill_number"], exported_numbers)

        # Filtered CSV export respects search + status filter and includes payment date when paid
        csv_filtered_resp = self.client.get(
            f"/consumer/bills/export-csv?q={con1_paid['billing_period']}&status=paid"
        )
        self.assertEqual(csv_filtered_resp.status_code, 200)
        parsed_filtered = list(csv.reader(io.StringIO(csv_filtered_resp.get_data(as_text=True))))
        self.assertEqual(len(parsed_filtered), 2)
        data_row = parsed_filtered[1]
        self.assertEqual(data_row[0], str(con1_paid["id"]))
        self.assertEqual(data_row[1], con1_paid["bill_number"])
        self.assertEqual(data_row[2], con1_paid["billing_period"])
        self.assertEqual(data_row[3], f"{float(con1_paid['units_consumed']):.2f}")
        self.assertEqual(data_row[4], f"{float(con1_paid['total_amount']):.2f}")
        self.assertEqual(data_row[5], "Paid")
        self.assertEqual(data_row[6], con1_paid["due_date"])
        self.assertEqual(data_row[7], con1_paid["payment_date"][:16] if con1_paid["payment_date"] else "")

        # Searching consumer2's bill number yields only the header row
        csv_empty = self.client.get(f"/consumer/bills/export-csv?q={con2_bill['bill_number']}")
        self.assertEqual(csv_empty.status_code, 200)
        self.assertEqual(len(list(csv.reader(io.StringIO(csv_empty.get_data(as_text=True))))), 1)

    def test_billing_invoice_number_sorting_and_invalid_sort(self):
        bill_re = re.compile(r'<a href="/billing/bills/\d+" class="fw-semibold">([^<]+)</a>')

        with self.app.app_context():
            officer = query_one("SELECT id FROM users WHERE username = 'billing1'")
            expected_default = [
                r["bill_number"]
                for r in query_all(
                    """
                    SELECT b.bill_number FROM bills b
                    JOIN consumers con ON con.id = b.consumer_id
                    WHERE con.assigned_billing_officer_id = ?
                    ORDER BY b.billing_period DESC, b.created_at DESC
                    LIMIT 10
                    """,
                    (officer["id"],),
                )
            ]
            expected_asc = [
                r["bill_number"]
                for r in query_all(
                    """
                    SELECT b.bill_number FROM bills b
                    JOIN consumers con ON con.id = b.consumer_id
                    WHERE con.assigned_billing_officer_id = ?
                    ORDER BY b.bill_number COLLATE NOCASE ASC, b.id ASC
                    LIMIT 10
                    """,
                    (officer["id"],),
                )
            ]
            expected_desc = [
                r["bill_number"]
                for r in query_all(
                    """
                    SELECT b.bill_number FROM bills b
                    JOIN consumers con ON con.id = b.consumer_id
                    WHERE con.assigned_billing_officer_id = ?
                    ORDER BY b.bill_number COLLATE NOCASE DESC, b.id DESC
                    LIMIT 10
                    """,
                    (officer["id"],),
                )
            ]
            expected_paid_asc = [
                r["bill_number"]
                for r in query_all(
                    """
                    SELECT b.bill_number FROM bills b
                    JOIN consumers con ON con.id = b.consumer_id
                    WHERE con.assigned_billing_officer_id = ? AND b.status = 'paid'
                    ORDER BY b.bill_number COLLATE NOCASE ASC, b.id ASC
                    LIMIT 10
                    """,
                    (officer["id"],),
                )
            ]

        self.login("billing1", "Billing@123")

        # Ascending
        resp_asc = self.client.get("/billing/bills?sort=bill_asc")
        self.assertEqual(resp_asc.status_code, 200)
        html_asc = resp_asc.get_data(as_text=True)
        self.assertEqual(bill_re.findall(html_asc), expected_asc)
        self.assertIn('aria-sort="ascending"', html_asc)
        self.assertIn('<option value="bill_asc" selected>', html_asc)
        self.assertIn("sort=bill_asc", html_asc)

        # Descending
        resp_desc = self.client.get("/billing/bills?sort=bill_desc")
        self.assertEqual(resp_desc.status_code, 200)
        html_desc = resp_desc.get_data(as_text=True)
        self.assertEqual(bill_re.findall(html_desc), expected_desc)
        self.assertIn('aria-sort="descending"', html_desc)
        self.assertIn('<option value="bill_desc" selected>', html_desc)

        # Preserves search and status filters alongside sorting
        resp_combo = self.client.get("/billing/bills?q=PG-BILL&status=paid&sort=bill_asc")
        self.assertEqual(resp_combo.status_code, 200)
        html_combo = resp_combo.get_data(as_text=True)
        self.assertEqual(bill_re.findall(html_combo), expected_paid_asc)
        self.assertIn("q=PG-BILL", html_combo)
        self.assertIn("status=paid", html_combo)
        self.assertIn("sort=bill_desc", html_combo)

        # Invalid sort value safely falls back to default ordering
        resp_invalid = self.client.get("/billing/bills?sort=bad;DROP TABLE bills")
        self.assertEqual(resp_invalid.status_code, 200)
        html_invalid = resp_invalid.get_data(as_text=True)
        self.assertEqual(bill_re.findall(html_invalid), expected_default)
        self.assertIn('aria-sort="none"', html_invalid)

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
