from database import query_one, execute_db
from tests.test_base import PowerGridTestCase


class TestTechnicianDashboardAssignmentsCoverage(PowerGridTestCase):

    def setUp(self):
        super().setUp()
        self.login("tech1", "Tech@123")

    def test_dashboard_displays_service_assignment(self):
        with self.app.app_context():
            tech = query_one("""
                SELECT t.id FROM technicians t
                JOIN users u ON u.id = t.user_id
                WHERE u.username = 'tech1'
            """)
            execute_db("""
                INSERT INTO service_assignments
                    (technician_id, service_area, assignment_type, status)
                VALUES (?, ?, ?, ?)
            """, (tech["id"], "Dashboard Coverage Area",
                  "area_coverage", "active"))

        response = self.client.get("/technician/dashboard")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Dashboard Coverage Area", response.data)
