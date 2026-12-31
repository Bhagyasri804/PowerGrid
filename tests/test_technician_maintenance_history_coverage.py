from database import query_one, execute_db
from tests.test_base import PowerGridTestCase


class TestTechnicianMaintenanceHistoryCoverage(PowerGridTestCase):

    def setUp(self):
        super().setUp()
        self.login("tech1", "Tech@123")

    def test_report_displays_technician_maintenance_history(self):
        with self.app.app_context():
            tech = query_one("""
                SELECT t.id FROM technicians t
                JOIN users u ON u.id = t.user_id
                WHERE u.username = 'tech1'
            """)
            execute_db("""
                INSERT INTO maintenance_records
                    (request_code, technician_id, title, priority, status)
                VALUES (?, ?, ?, ?, ?)
            """, ("MNT-HISTORY-COVERAGE", tech["id"],
                  "Maintenance History Coverage", "medium", "Completed"))

        response = self.client.get("/technician/report")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"MNT-HISTORY-COVERAGE", response.data)
