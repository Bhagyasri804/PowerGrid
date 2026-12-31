from database import query_one, execute_db
from tests.test_base import PowerGridTestCase


class TestTechnicianTaskDetailCoverage(PowerGridTestCase):

    def setUp(self):
        super().setUp()
        self.login("tech1", "Tech@123")

    def test_assigned_task_detail_page_loads(self):
        with self.app.app_context():
            tech = query_one("""
                SELECT t.id
                FROM technicians t
                JOIN users u ON u.id = t.user_id
                WHERE u.username = 'tech1'
            """)
            task_id = execute_db("""
                INSERT INTO maintenance_records
                    (request_code, technician_id, title, priority, status)
                VALUES (?, ?, ?, ?, ?)
            """, ("MNT-DETAIL-TEST", tech["id"],
                  "Technician Detail Test", "medium", "Pending"))

        response = self.client.get(f"/technician/tasks/{task_id}")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Technician Detail Test", response.data)
