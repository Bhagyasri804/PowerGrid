from database import query_one
from tests.test_base import PowerGridTestCase


class TestTechnicianFaultReport(PowerGridTestCase):
    def get_meter(self):
        with self.app.app_context():
            return query_one("""
                SELECT m.id, m.status, m.fault_notes
                FROM meters m
                JOIN connections c ON c.id = m.connection_id
                WHERE c.service_area = 'North Zone'
                LIMIT 1
            """)

    def test_fault_report_rejects_invalid_condition(self):
        self.login("tech1", "Tech@123")
        meter = self.get_meter()
        token = self.get_csrf("/technician/report-fault")
        resp = self.client.post("/technician/report-fault", data={
            "csrf_token": token,
            "meter_id": meter["id"],
            "condition": "broken",
            "fault_notes": "Meter display issue",
        })
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"Select either faulty or damaged condition", resp.data)

    def test_fault_report_requires_description(self):
        self.login("tech1", "Tech@123")
        meter = self.get_meter()
        token = self.get_csrf("/technician/report-fault")
        resp = self.client.post("/technician/report-fault", data={
            "csrf_token": token,
            "meter_id": meter["id"],
            "condition": "faulty",
            "fault_notes": "   ",
        })
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"Please describe the fault or damage observed", resp.data)

    def test_fault_report_updates_meter(self):
        self.login("tech1", "Tech@123")
        meter = self.get_meter()
        token = self.get_csrf("/technician/report-fault")
        resp = self.client.post("/technician/report-fault", data={
            "csrf_token": token,
            "meter_id": meter["id"],
            "condition": "damaged",
            "fault_notes": "Display is cracked",
        })
        self.assertEqual(resp.status_code, 302)
        with self.app.app_context():
            updated = query_one(
                "SELECT status, fault_notes FROM meters WHERE id = ?",
                (meter["id"],),
            )
        self.assertEqual(updated["status"], "damaged")
        self.assertEqual(updated["fault_notes"], "Display is cracked")
