from database import query_one, execute_db
from tests.test_base import PowerGridTestCase


class TestTechnicianMaintenanceUpdateCoverage(PowerGridTestCase):

    def setUp(self):
        super().setUp()
        self.login("tech1", "Tech@123")

    def test_technician_can_complete_maintenance_task(self):
        with self.app.app_context():
            tech = query_one("""
                SELECT t.id FROM technicians t
                JOIN users u ON u.id = t.user_id
                WHERE u.username = 'tech1'
            """)
            task_id = execute_db("""
                INSERT INTO maintenance_records
                    (request_code, technician_id, title, priority, status)
                VALUES (?, ?, ?, ?, ?)
            """, ("MNT-UPDATE-COVERAGE", tech["id"],
                  "Maintenance Update Coverage", "medium", "Assigned"))

        url = f"/technician/tasks/{task_id}"
        token = self.get_csrf(url)
        response = self.client.post(url, data={
            "csrf_token": token,
            "status": "Completed",
            "visit_notes": "Maintenance completed successfully",
            "inspection_details": "Inspection passed",
            "meter_condition": "good",
        })

        self.assertEqual(response.status_code, 302)

        with self.app.app_context():
            task = query_one(
                "SELECT status, visit_notes FROM maintenance_records WHERE id = ?",
                (task_id,)
            )
        self.assertEqual(task["status"], "Completed")
        self.assertEqual(task["visit_notes"], "Maintenance completed successfully")
