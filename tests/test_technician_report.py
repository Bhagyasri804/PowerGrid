import csv
import io
from tests.test_base import PowerGridTestCase


class TestTechnicianReport(PowerGridTestCase):

    def setUp(self):
        super().setUp()
        self.login("tech1", "Tech@123")

    def test_technician_report_page_loads(self):
        response = self.client.get("/technician/report")
        self.assertEqual(response.status_code, 200)

    def test_technician_report_export_returns_csv(self):
        response = self.client.get("/technician/report/export")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/csv", response.content_type)

        rows = list(csv.reader(io.StringIO(response.get_data(as_text=True))))
        self.assertEqual(rows[0], [
            "Request Code", "Title", "Type", "Priority", "Status",
            "Scheduled", "Completed", "Meter Condition", "Connection",
            "Consumer", "Visit Notes"
        ])
