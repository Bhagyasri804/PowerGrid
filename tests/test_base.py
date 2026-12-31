"""Shared test base using an isolated temporary SQLite database."""

import os
import re
import tempfile
import unittest

from app import create_app
from services.seed_service import seed_sample_data

CSRF_RE = re.compile(r'name="csrf_token"\s+value="([^"]+)"')


class PowerGridTestCase(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmpdir.name, "test_powergrid.db")
        self.app = create_app(
            "testing",
            config_overrides={
                "DATABASE_PATH": self.db_path,
                "TESTING": True,
                "CSRF_ENABLED": True,
            },
        )
        with self.app.app_context():
            seed_sample_data()
        self.client = self.app.test_client()

    def tearDown(self):
        self._tmpdir.cleanup()

    def get_csrf(self, url="/login") -> str:
        resp = self.client.get(url)
        html = resp.get_data(as_text=True)
        match = CSRF_RE.search(html)
        if not match:
            # Fallback directly from session if current route has no form
            with self.client.session_transaction() as sess:
                return sess.get("_csrf_token", "")
        return match.group(1)

    def login(self, username: str, password: str, follow_redirects: bool = True):
        token = self.get_csrf("/login")
        return self.client.post(
            "/login",
            data={"username": username, "password": password, "csrf_token": token},
            follow_redirects=follow_redirects,
        )

    def logout(self):
        token = self.get_csrf("/profile")
        return self.client.post("/logout", data={"csrf_token": token}, follow_redirects=True)
