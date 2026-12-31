from database import execute_db, query_one
from tests.test_base import PowerGridTestCase


class TestTechnicianReadingRoutes(PowerGridTestCase):
    def get_tech_connection(self):
        with self.app.app_context():
            return query_one("""
                SELECT c.id, m.current_reading
                FROM connections c
                JOIN meters m ON m.connection_id = c.id
                WHERE c.service_area = 'North Zone'
                LIMIT 1
            """)

    def test_invalid_billing_period_rejected(self):
        self.login("tech1", "Tech@123")
        conn = self.get_tech_connection()
        token = self.get_csrf("/technician/readings/new")
        resp = self.client.post("/technician/readings/new", data={
            "csrf_token": token,
            "connection_id": conn["id"],
            "billing_period": "May-2029",
            "reading_date": "2029-05-20",
            "current_reading": conn["current_reading"] + 100,
        })
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"Billing period must use YYYY-MM format", resp.data)

    def test_duplicate_reading_rejected(self):
        self.login("tech1", "Tech@123")
        conn = self.get_tech_connection()
        with self.app.app_context():
            execute_db("""
                INSERT INTO meter_readings
                (connection_id, meter_id, billing_period, reading_date,
                 previous_reading, current_reading, consumption_units, status)
                SELECT c.id, m.id, '2029-05', '2029-05-10',
                       m.current_reading, m.current_reading + 50, 50, 'pending'
                FROM connections c JOIN meters m ON m.connection_id = c.id
                WHERE c.id = ?
            """, (conn["id"],))
        token = self.get_csrf("/technician/readings/new")
        resp = self.client.post("/technician/readings/new", data={
            "csrf_token": token,
            "connection_id": conn["id"],
            "billing_period": "2029-05",
            "reading_date": "2029-05-20",
            "current_reading": conn["current_reading"] + 100,
        })
        self.assertEqual(resp.status_code, 400)
        self.assertIn(b"meter reading already exists", resp.data)

    def test_valid_reading_saved_successfully(self):
        self.login("tech1", "Tech@123")
        conn = self.get_tech_connection()
        new_reading = conn["current_reading"] + 100
        token = self.get_csrf("/technician/readings/new")
        resp = self.client.post("/technician/readings/new", data={
            "csrf_token": token,
            "connection_id": conn["id"],
            "billing_period": "2029-06",
            "reading_date": "2029-06-20",
            "current_reading": new_reading,
            "notes": "Routine meter reading",
        })
        self.assertEqual(resp.status_code, 302)
        with self.app.app_context():
            saved = query_one("""
                SELECT * FROM meter_readings
                WHERE connection_id = ? AND billing_period = '2029-06'
            """, (conn["id"],))
            meter = query_one(
                "SELECT current_reading FROM meters WHERE connection_id = ?",
                (conn["id"],),
            )
        self.assertIsNotNone(saved)
        self.assertEqual(saved["status"], "pending")
        self.assertEqual(meter["current_reading"], new_reading)
