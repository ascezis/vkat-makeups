"""Проверки выдачи и отказов контракта v2."""
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from store import ROOT, Store, checked, encode, now, VALIDATORS


class V2Tests(unittest.TestCase):
    def setUp(self):
        self.template = checked((ROOT / "examples/template-v2.json").read_bytes(), "template")
        self.steps = self.template["tasks"][-1]["tests"][0]["steps"]

    def reject(self):
        with self.assertRaises(ValueError):
            checked(encode(self.template).encode(), "template")

    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / "qa.sqlite3")
            self.template["topicId"] = "lists-dicts"
            packet = store.issue(self.template, "QA", False, None)
            self.assertEqual(packet["schemaVersion"], 2)
            uid = packet["assignmentId"]
            key = store.issue_key(uid, 1)
            self.assertEqual(packet, store.linked_assignment(key))
            items = [dict(taskId=t["id"], attempts=1, hintsOpened=0, activeSeconds=1,
                          code="pass", passed=True) for t in self.template["tasks"]]
            progress = dict(schemaVersion=1, kind="progress", sequence=1, updatedAt=now(),
                            items=items, assignmentId=uid, revision=1)
            store.save_progress(encode(progress).encode(), key)
            report = dict(schemaVersion=1, kind="report", reportId=str(uuid4()), submittedAt=now(),
                          items=items, assignmentId=uid, revision=1)
            data = encode(report).encode()
            self.assertFalse(store.import_report(data, key)["duplicate"])
            self.assertTrue(store.import_report(data)["duplicate"])
            second = store.decide(uid, 1, "returned", "Проверь результат")
            self.assertEqual(second["schemaVersion"], 2)
            self.assertEqual(store.export(uid, 2)["template"], self.template)
            second["schemaVersion"] = 1
            with self.assertRaises(ValueError):
                checked(encode(second).encode(), "assignment")

    def test_schema(self):
        for validator in VALIDATORS.values():
            validator.check_schema(validator.schema)

    def test_refs(self):
        self.steps[1]["args"] = [{"$ref": "first"}]
        self.reject()

    def test_duplicate(self):
        self.steps[2]["as"] = "first"
        self.reject()

    def test_private(self):
        self.steps[4]["field"] = "__class__"
        self.reject()

    def test_mixed(self):
        self.steps[-1]["returns"] = None
        self.reject()

    def test_no_assertions(self):
        self.steps[:] = self.steps[1:3]
        self.reject()

    def test_expression(self):
        self.steps[5]["invoke"] = "factory()"
        self.reject()

    def test_tuple(self):
        self.template["tasks"][0]["tests"][0]["returns"] = {"$tuple": "ab"}
        self.reject()

    def test_invalid_key(self):
        self.template["tasks"][1]["tests"][0]["call"] = "f()"
        self.reject()


if __name__ == "__main__":
    unittest.main()
