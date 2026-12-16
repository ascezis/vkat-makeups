"""Проверки сетевых границ и восстановления."""
from http.client import HTTPConnection
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from backup import backup, snapshot
from store import AccessError, ROOT, Store, checked
from student import StudentServer, lan_interface


class OperationsTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.store = Store(self.folder / "db.sqlite3")
        template = checked((ROOT / "examples/template.json").read_bytes(), "template")
        self.assignment = self.store.issue(template, "QA", False, None)
        self.key = self.store.issue_key(self.assignment["assignmentId"], 1)

    def test_scope(self):
        for invalid in ("0.0.0.0/0", "127.0.0.1/8", "192.168.10.1/8", "192.168.1.255/24",
                        "192.168.1.0/24", "10.1.2.3", "203.0.113.1/24"):
            with self.assertRaises(ValueError):
                lan_interface(invalid)
        self.assertEqual(str(lan_interface("192.168.1.10/24").network), "192.168.1.0/24")

    def test_boundary(self):
        (self.folder / "app").mkdir()
        (self.folder / "index.html").write_text("demo")
        (self.folder / "app/makeups.js").write_text("// demo")
        student = StudentServer(self.store, self.folder, 0)
        origin = student.start()
        self.addCleanup(student.stop)
        self.assertFalse(student.server.verify_request(None, ("192.168.0.1", 1234)))

        def status(path, headers=None, method="GET"):
            conn = HTTPConnection(*student.server.server_address, timeout=3)
            try:
                conn.request(method, path, headers=headers or {})
                response = conn.getresponse()
                response.read()
                return response.status
            finally:
                conn.close()

        for path in ("/state", "/data/makeups.sqlite3", "/app/%2e%2e/index.html",
                     "/app/a%5cb", "/app/.git/config", "/app/file%3astream", "/backup"):
            self.assertEqual(status(path), 404)
        self.assertEqual(status("/", {"Host": "invalid"}), 403)
        self.assertEqual(status("/api/v1/assignment"), 401)
        auth = {"Authorization": "Bearer " + self.key}
        self.assertEqual(status("/api/v1/assignment", auth), 200)
        self.assertEqual(status("/api/v1/reports", auth, "POST"), 403)
        self.assertEqual(status("/api/v1/reports", {"Origin": origin,
                         "Authorization": "Bearer " + "x"*43}, "POST"), 403)
        self.assertEqual(status("/api/v1/reports", dict(auth, Origin=origin,
                         **{"Content-Length": "2097153"}), "POST"), 413)
        self.assertEqual(self.store.history()[0]["status"], "issued")

    def test_restore(self):
        with self.store.db(write=True) as db:
            db.execute("UPDATE rounds SET comment='pending'")
            copy = backup(self.store.path)
        dest = self.folder / "restored.sqlite3"
        restored = Store(snapshot(copy, dest, restore=True))
        self.assertIsNone(restored.history()[0]["comment"])
        self.assertEqual(self.store.linked_assignment(self.key), self.assignment)
        with self.assertRaises(AccessError):
            restored.linked_assignment(self.key)
        with self.assertRaises(FileExistsError):
            snapshot(copy, self.store.path, restore=True)

    def test_legacy(self):
        with self.store.db(write=True) as db:
            db.execute("DROP TABLE progress")
            db.execute("DROP TABLE access_keys")
        dest = self.folder / "legacy.sqlite3"
        restored = Store(snapshot(backup(self.store.path), dest, restore=True))
        self.assertEqual(restored.history()[0]["assignment"], self.assignment)

    def test_corruption(self):
        bad = self.folder / "bad.sqlite3"
        bad.write_bytes(b"bad database")
        dest = self.folder / "dest.sqlite3"
        with self.assertRaises(sqlite3.Error):
            snapshot(bad, dest, restore=True)
        self.assertFalse(dest.exists())


if __name__ == "__main__":
    unittest.main()
