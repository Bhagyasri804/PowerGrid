from database import query_one, execute_db
from tests.test_base import PowerGridTestCase


class TestTechnicianTaskListCoverage(PowerGridTestCase):

    def setUp(self):
        super().setUp()
        self.login("tech1", "Tech@123")

    def test_pending_view_shows_assigned_pending_task(self):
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
            """, ("MNT-LIST-TEST", tech["id"],
                  "Pending List Coverage", "medium", "Pending"))

        response = self.client.get("/technician/tasks?view=pending&q=Pending%20List")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Pending List Coverage", response.data)
