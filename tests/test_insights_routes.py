"""Exercise actual Flask endpoints with a two-account fixture."""
import csv
import io
import os
import tempfile
import unittest

from app import create_app
from database import get_db
from services.insights.catalog import REPORTS, available_reports
from tests.insight_fixture import populate


class InsightRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.app = create_app("testing", {
            "DATABASE_PATH": os.path.join(cls.temp.name, "insights.db"),
        })
        with cls.app.app_context():
            populate(get_db())

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def client_for(self, user_id):
        client = self.app.test_client()
        if user_id:
            with client.session_transaction() as session:
                session["user_id"] = user_id
        return client

    def test_anonymous_redirects(self):
        client = self.client_for(None)
        for path in ("/insights/", "/insights/bill-balances", "/insights/bill-balances/export"):
            response = client.get(path)
            self.assertEqual(response.status_code, 302)
            self.assertIn("/login", response.location)

    def test_every_authorized_dashboard_and_csv(self):
        for role, user_id in (("admin", 1), ("consumer", 2), ("billing_officer", 4), ("technician", 6)):
            client = self.client_for(user_id)
            index = client.get("/insights/")
            self.assertEqual(index.status_code, 200)
            names = [report.slug for report in available_reports(role)]
            for slug, report in REPORTS.items():
                with self.subTest(role=role, slug=slug):
                    page = client.get(f"/insights/{slug}")
                    exported = client.get(f"/insights/{slug}/export")
                    if slug in names:
                        self.assertEqual(page.status_code, 200)
                        self.assertIn(report.title, page.get_data(as_text=True))
                        self.assertEqual(exported.status_code, 200)
                        records = list(csv.reader(io.StringIO(exported.get_data(as_text=True))))
                        self.assertEqual(records[0], list(report.columns))
                        self.assertEqual(exported.headers["Cache-Control"], "private, no-store")
                    else:
                        self.assertEqual(page.status_code, 403)
                        self.assertEqual(exported.status_code, 403)

    def test_consumer_and_billing_account_isolation(self):
        for user_id, expected, excluded in ((2,"B-A","B-B"), (3,"B-B","B-A"), (4,"B-A","B-B"), (5,"B-B","B-A")):
            with self.subTest(user=user_id):
                client = self.client_for(user_id)
                page = client.get("/insights/bill-balances")
                self.assertIn(expected, page.get_data(as_text=True))
                self.assertNotIn(excluded, page.get_data(as_text=True))
                response = client.get("/insights/bill-balances/export", query_string={"q": excluded})
                self.assertEqual(len(list(csv.reader(io.StringIO(response.get_data(as_text=True))))), 1)

    def test_unknown_report(self):
        self.assertEqual(self.client_for(1).get("/insights/unknown").status_code, 404)
