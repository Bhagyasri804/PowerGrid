"""Database contract tests for technician capture log."""
import csv
import io
import unittest

from services.insights.technician_reading_log import REPORT
from services.insights.core import export_csv, fetch_page
from tests.insight_fixture import sample_db


class ReportQueryTests(unittest.TestCase):
    def setUp(self):
        self.db = sample_db()
        self.addCleanup(self.db.close)

    def test_expected_record_and_column_contract(self):
        result = fetch_page(self.db, REPORT, 'technician', 6, search='CON-A / 2025-01')
        self.assertGreater(result["total"], 0)
        self.assertIn('CON-A / 2025-01', [row[0] for row in result["rows"]])
        for row in result["rows"]:
            self.assertEqual(len(row), len(REPORT.columns))

    def test_empty_search_result(self):
        result = fetch_page(self.db, REPORT, 'technician', 6, search="nonexistent-record")
        self.assertEqual(result["rows"], [])
        self.assertEqual(result["total"], 0)
        self.assertEqual(result["pages"], 1)

    def test_export_preserves_visible_rows_and_headers(self):
        result = fetch_page(self.db, REPORT, 'technician', 6, search='CON-A / 2025-01')
        exported = export_csv(self.db, REPORT, 'technician', 6, search='CON-A / 2025-01')
        records = list(csv.reader(io.StringIO(exported)))
        self.assertEqual(records[0], list(REPORT.columns))
        self.assertEqual(len(records) - 1, result["total"])
        self.assertIn('CON-A / 2025-01', [record[0] for record in records[1:]])

    def test_invalid_role_is_rejected(self):
        with self.assertRaises(PermissionError):
            fetch_page(self.db, REPORT, "anonymous", 1)
        with self.assertRaises(PermissionError):
            export_csv(self.db, REPORT, "anonymous", 1)

    def test_catalog_access_is_role_aware(self):
        from services.insights.catalog import REPORTS, available_reports

        self.assertIs(REPORTS[REPORT.slug], REPORT)
        for allowed in REPORT.roles:
            self.assertIn(REPORT, available_reports(allowed))
        self.assertNotIn(REPORT, available_reports("anonymous"))

    def test_literal_filter_cannot_expand_scope(self):
        result = fetch_page(self.db, REPORT, 'technician', 6, search="' OR 1=1 --")
        self.assertEqual(result["total"], 0)
        self.assertEqual(result["rows"], [])

    def test_cross_account_scope_is_enforced(self):
        first = fetch_page(self.db, REPORT, 'technician', 6, search='CON-B / 2025-02')
        self.assertEqual(first["total"], 0)
        second = fetch_page(self.db, REPORT, 'technician', 7, search='CON-B / 2025-02')
        self.assertIn('CON-B / 2025-02', [row[0] for row in second["rows"]])
        admin = fetch_page(self.db, REPORT, "admin", 1, search='CON-B / 2025-02')
        self.assertIn('CON-B / 2025-02', [row[0] for row in admin["rows"]])
        exported = export_csv(self.db, REPORT, 'technician', 6, search='CON-B / 2025-02')
        self.assertEqual(len(list(csv.reader(io.StringIO(exported)))), 1)
