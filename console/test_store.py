"""Регрессии приёма одного отчёта и возврата в следующий раунд."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from store import AccessError, ROOT, Store, SyncConflict, checked, encode, now


class StoreTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.sqlite3"
        self.store = Store(self.path)
        self.template = checked((ROOT / "examples/template.json").read_bytes(), "template")
        self.assignment = self.store.issue(self.template, "Ученик 07", False, None)
        self.report = dict(schemaVersion=1, kind="report", assignmentId=self.assignment["assignmentId"],
                           revision=1, reportId=str(uuid4()), submittedAt=now(),
                           items=[dict(taskId=task["id"], code="pass", passed=True, attempts=1,
                                       activeSeconds=0, hintsOpened=0) for task in self.template["tasks"]])

    def send(self, report):
        return self.store.import_report(encode(report).encode("utf-8"))

    def test_cancel_keeps_progress_and_closes_both_channels(self):
        uid = self.assignment["assignmentId"]
        key = self.store.issue_key(uid, 1)
        progress = dict(schemaVersion=1, kind="progress", assignmentId=uid, revision=1,
                        sequence=1, updatedAt=now(), items=self.report["items"])
        self.store.save_progress(encode(progress).encode(), key)
        self.assertTrue(self.store.history()[0]["hasLink"])
        self.store.cancel(uid, 1)
        row = self.store.history()[0]
        self.assertEqual(row["status"], "revoked")
        self.assertEqual(row["progress"], progress)
        self.assertFalse(row["hasLink"])
        with self.assertRaises(AccessError):
            self.store.linked_assignment(key)
        with self.assertRaises(ValueError):
            self.send(self.report)
        with self.assertRaises(ValueError):
            self.store.cancel(uid, 1)

    def test_cannot_cancel_after_submission(self):
        uid = self.assignment["assignmentId"]
        self.send(self.report)
        with self.assertRaises(ValueError):
            self.store.cancel(uid, 1)
        self.store.decide(uid, 1, "accepted", "")
        with self.assertRaises(ValueError):
            self.store.cancel(uid, 1)

    def test_receipt_is_idempotent_and_rejects_conflict(self):
        receipt = self.send(self.report)
        duplicate = self.send(self.report)
        self.assertFalse(receipt["duplicate"])
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(receipt["receivedAt"], duplicate["receivedAt"])
        conflict = deepcopy(self.report)
        conflict["items"][0]["code"] = "print(2)"
        with self.assertRaises(ValueError):
            self.send(conflict)
        with self.assertRaises(ValueError):
            self.send(dict(self.report, reportId=str(uuid4())))

    def test_incomplete_and_forbidden_hints_leave_round_open(self):
        with self.assertRaises(ValueError):
            self.send(dict(self.report, items=self.report["items"][:-1]))
        self.report["items"][0]["hintsOpened"] = 1
        with self.assertRaises(ValueError):
            self.send(self.report)
        self.assertEqual(self.store.history()[0]["status"], "issued")

    def test_personal_key_rotation_and_report_scope(self):
        assignment_id = self.assignment["assignmentId"]
        first = self.store.issue_key(assignment_id, 1)
        second = self.store.issue_key(assignment_id, 1)
        with self.assertRaises(AccessError):
            self.store.linked_assignment(first)
        self.assertEqual(self.store.linked_assignment(second), self.assignment)
        other = self.store.issue(self.template, "Ученик 08", False, None)
        with self.assertRaises(AccessError):
            self.store.import_report(encode(dict(self.report, assignmentId=other["assignmentId"])).encode(), second)
        data = encode(self.report).encode()
        self.assertFalse(self.store.import_report(data, second)["duplicate"])
        self.assertTrue(self.store.import_report(data, second)["duplicate"])
        self.store.revoke_key(assignment_id, 1)
        with self.assertRaises(AccessError):
            self.store.import_report(data, second)

    def test_progress_order_and_final_report_priority(self):
        assignment_id = self.assignment["assignmentId"]
        key = self.store.issue_key(assignment_id, 1)
        snapshot = dict(schemaVersion=1, kind="progress", assignmentId=assignment_id,
                        revision=1, sequence=2, updatedAt=now(), items=self.report["items"])
        payload = encode(snapshot).encode()
        receipt = self.store.save_progress(payload, key)
        self.assertEqual(self.store.save_progress(payload, key), receipt)
        self.assertEqual(self.store.history()[0]["status"], "in_progress")
        self.assertEqual(self.store.history()[0]["progress"], snapshot)
        for previous in (dict(snapshot, sequence=1), dict(snapshot, updatedAt="2026-01-01T00:00:00Z")):
            with self.assertRaises(SyncConflict):
                self.store.save_progress(encode(previous).encode(), key)

        first = self.send(self.report)
        duplicate = self.store.import_report(encode(self.report).encode(), key)
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(first["receivedAt"], duplicate["receivedAt"])
        history = self.store.history()
        self.assertEqual(len(history), 1)
        self.assertIsNone(history[0]["progress"])
        with self.assertRaises(SyncConflict):
            self.store.save_progress(payload, key)

    def test_return_and_accept_persist_after_reopen(self):
        assignment_id = self.assignment["assignmentId"]
        self.send(self.report)
        with self.assertRaises(ValueError):
            self.store.decide(assignment_id, 1, "returned", "")
        next_round = self.store.decide(assignment_id, 1, "returned", "Проверь имена.")
        self.assertEqual(next_round["revision"], 2)
        self.assertEqual(next_round["template"], self.template)
        self.assertEqual(next_round["assignmentId"], assignment_id)
        with self.assertRaises(ValueError):
            self.store.decide(assignment_id, 1, "accepted", "")
        self.send(dict(self.report, revision=2, reportId=str(uuid4())))
        self.store.decide(assignment_id, 2, "accepted", "")
        history = Store(self.path).history()
        self.assertEqual([entry["status"] for entry in history], ["accepted", "returned"])
        self.assertEqual(history[1]["comment"], "Проверь имена.")
        self.assertEqual(history[1]["report"], self.report)


if __name__ == "__main__":
    unittest.main()
