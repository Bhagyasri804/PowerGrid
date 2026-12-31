from tests.test_base import PowerGridTestCase


class TestTechnicianTaskAccessCoverage(PowerGridTestCase):

    def test_unauthenticated_user_cannot_access_task_detail(self):
        response = self.client.get("/technician/tasks/1")
        self.assertEqual(response.status_code, 302)
