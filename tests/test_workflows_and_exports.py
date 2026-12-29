"""Tests for end-to-end payments, complaints, analytics, CSV export, and PDF download."""

import unittest
from database import query_one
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
