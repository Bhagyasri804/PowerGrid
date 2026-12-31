from tests.test_base import PowerGridTestCase


class TestTechnicianConsumers(PowerGridTestCase):

    def setUp(self):
        super().setUp()
        self.login("tech1", "Tech@123")

    def test_consumers_page_loads(self):
        response = self.client.get("/technician/consumers")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data)

    def test_consumers_page_requires_login(self):
        anonymous_client = self.app.test_client()
        response = anonymous_client.get("/technician/consumers")
        self.assertEqual(response.status_code, 302)