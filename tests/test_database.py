import sqlite3
import tempfile
import unittest
from pathlib import Path
from flask import Flask, g

import database
from models.schema import SCHEMA_SQL


class DatabaseTests(unittest.TestCase):

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmpdir.name) / "test.db")
        self.app = Flask(__name__)
        self.app.config["DATABASE_PATH"] = self.db_path
        database.init_app(self.app)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_connect_enables_foreign_keys_and_row_factory(self):
        conn = database._connect(self.db_path)
        self.assertIsInstance(conn.row_factory, type(sqlite3.Row))
        self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        conn.close()

    def test_connect_creates_missing_parent_directory(self):
        path = str(Path(self.tmpdir.name) / "nested" / "database.db")
        conn = database._connect(path)
        self.assertTrue(Path(path).exists())
        conn.close()

    def test_init_db_creates_schema(self):
        with self.app.app_context():
            database.init_db()
            conn = database.get_db()
            tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            self.assertIn("users", tables)
            self.assertIn("consumers", tables)
            self.assertIn("bills", tables)

    def test_init_db_preserves_existing_data(self):
        with self.app.app_context():
            database.init_db()
            database.get_db().execute(
                """INSERT INTO users
                (username, email, password_hash, full_name, role)
                VALUES (?, ?, ?, ?, ?)""",
                ("testuser", "test@example.com", "hash", "Test User", "admin"),
            )
            database.get_db().commit()

            database.init_db()

            user = database.get_db().execute(
                "SELECT username FROM users WHERE username = ?",
                ("testuser",),
            ).fetchone()
            self.assertEqual(user["username"], "testuser")

    def test_safe_migrations_add_missing_columns(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE consumers (id INTEGER PRIMARY KEY)")
        conn.execute("CREATE TABLE meters (id INTEGER PRIMARY KEY)")

        database._apply_safe_migrations(conn)

        consumer_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(consumers)")
        }
        meter_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(meters)")
        }

        self.assertIn("assigned_billing_officer_id", consumer_columns)
        self.assertIn("fault_notes", meter_columns)
        conn.close()

    def test_safe_migrations_are_idempotent(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE consumers (id INTEGER PRIMARY KEY)")

        database._apply_safe_migrations(conn)
        database._apply_safe_migrations(conn)

        columns = [
            row["name"]
            for row in conn.execute("PRAGMA table_info(consumers)")
        ]
        self.assertEqual(columns.count("assigned_billing_officer_id"), 1)
        conn.close()

    def test_get_db_reuses_request_scoped_connection(self):
        with self.app.app_context():
            first = database.get_db()
            second = database.get_db()
            self.assertIs(first, second)

    def test_close_db_removes_connection_from_context(self):
        with self.app.app_context():
            conn = database.get_db()
            database.close_db()
            self.assertNotIn("db", g)
            with self.assertRaises(sqlite3.ProgrammingError):
                conn.execute("SELECT 1")

    def test_query_helpers_and_execute_db(self):
        with self.app.app_context():
            database.init_db()

            row_id = database.execute_db(
                """INSERT INTO users
                (username, email, password_hash, full_name, role)
                VALUES (?, ?, ?, ?, ?)""",
                ("helper", "helper@example.com", "hash", "Helper", "admin"),
            )

            self.assertGreater(row_id, 0)
            row = database.query_one(
                "SELECT username FROM users WHERE id = ?", (row_id,)
            )
            rows = database.query_all(
                "SELECT username FROM users WHERE id = ?", (row_id,)
            )

            self.assertEqual(row["username"], "helper")
            self.assertEqual(len(rows), 1)

    def test_paginate_query_returns_correct_metadata(self):
        with self.app.app_context():
            database.init_db()
            conn = database.get_db()

            conn.executemany(
                """INSERT INTO users
                (username, email, password_hash, full_name, role)
                VALUES (?, ?, ?, ?, ?)""",
                [
                    (f"user{i}", f"user{i}@example.com", "hash",
                     f"User {i}", "admin")
                    for i in range(1, 6)
                ],
            )
            conn.commit()

            result = database.paginate_query(
                "SELECT username FROM users ORDER BY id",
                "SELECT COUNT(*) FROM users",
                page=2,
                per_page=2,
            )

            self.assertEqual(result.page, 2)
            self.assertEqual(result.per_page, 2)
            self.assertEqual(result.total, 5)
            self.assertEqual(result.pages, 3)
            self.assertEqual(len(result.items), 2)
            self.assertTrue(result.has_prev)
            self.assertTrue(result.has_next)

    def test_paginate_query_clamps_invalid_boundaries(self):
        with self.app.app_context():
            database.init_db()
            conn = database.get_db()
            conn.executemany(
                """INSERT INTO users
                (username, email, password_hash, full_name, role)
                VALUES (?, ?, ?, ?, ?)""",
                [
                    (f"user{i}", f"user{i}@example.com", "hash",
                     f"User {i}", "admin")
                    for i in range(1, 4)
                ],
            )
            conn.commit()

            first = database.paginate_query(
                "SELECT * FROM users",
                "SELECT COUNT(*) FROM users",
                page=0,
                per_page=0,
            )
            self.assertEqual(first.page, 1)
            self.assertEqual(first.per_page, 10)

            last = database.paginate_query(
                "SELECT * FROM users ORDER BY id",
                "SELECT COUNT(*) FROM users",
                page=99,
                per_page=2,
            )
            self.assertEqual(last.page, 2)
            self.assertFalse(last.has_next)
            self.assertTrue(last.has_prev)


if __name__ == "__main__":
    unittest.main()
