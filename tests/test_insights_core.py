import sqlite3
import unittest

from services.insights.core import Report, csv_cell, export_csv, fetch_page


class InsightEngineTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE demo (label TEXT, score INTEGER)")
        self.db.executemany(
            "INSERT INTO demo VALUES (?, ?)", [("Beta", 2), ("Alpha", 1), ("=formula", 3)]
        )
        self.report = Report(
            "demo", "Demo", "Test report", ("admin",),
            ("Label", "Score"), "SELECT label, score FROM demo"
        )

    def test_literal_search(self):
        self.assertEqual(fetch_page(self.db, self.report, "admin", 1, "ALP")["rows"], [("Alpha", 1)])
        self.assertEqual(fetch_page(self.db, self.report, "admin", 1, "%")["total"], 0)

    def test_pagination(self):
        result = fetch_page(self.db, self.report, "admin", 1, page=99, per_page=1)
        self.assertEqual((result["page"], result["pages"]), (3, 3))
        self.assertEqual(result["rows"], [("Beta", 2)])

    def test_export_formula_safety(self):
        self.assertIn("'=formula", export_csv(self.db, self.report, "admin", 1))
        self.assertEqual(csv_cell(-5), -5)

    def test_export_limit(self):
        with self.assertRaises(OverflowError):
            export_csv(self.db, self.report, "admin", 1, limit=2)

    def test_role_denial(self):
        with self.assertRaises(PermissionError):
            fetch_page(self.db, self.report, "consumer", 1)
