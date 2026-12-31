"""Database contract tests for verified unbilled readings."""
import csv
import io
import unittest

from services.insights.verified_unbilled import REPORT
from services.insights.core import export_csv, fetch_page
from tests.insight_fixture import sample_db


class ReportQueryTests(unittest.TestCase):
    def setUp(self):
        self.db = sample_db()
        self.addCleanup(self.db.close)

    def test_expected_record_and_column_contract(self):
        result = fetch_page(self.db, REPORT, 'billing_officer', 4, search='CON-A / 2025-03')
        self.assertGreater(result["total"], 0)
        self.assertIn('CON-A / 2025-03', [row[0] for row in result["rows"]])
        for row in result["rows"]:
            self.assertEqual(len(row), len(REPORT.columns))

    def test_empty_search_result(self):
        result = fetch_page(self.db, REPORT, 'billing_officer', 4, search="nonexistent-record")
        self.assertEqual(result["rows"], [])
        self.assertEqual(result["total"], 0)
        self.assertEqual(result["pages"], 1)

    def test_export_preserves_visible_rows_and_headers(self):
        result = fetch_page(self.db, REPORT, 'billing_officer', 4, search='CON-A / 2025-03')
        exported = export_csv(self.db, REPORT, 'billing_officer', 4, search='CON-A / 2025-03')
        records = list(csv.reader(io.StringIO(exported)))
        self.assertEqual(records[0], list(REPORT.columns))
        self.assertEqual(len(records) - 1, result["total"])
        self.assertIn('CON-A / 2025-03', [record[0] for record in records[1:]])

    def test_invalid_role_is_rejected(self):
        with self.assertRaises(PermissionError):
            fetch_page(self.db, REPORT, "anonymous", 1)
        with self.assertRaises(PermissionError):
            export_csv(self.db, REPORT, "anonymous", 1)
