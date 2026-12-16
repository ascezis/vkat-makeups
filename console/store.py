"""Хранилище выдач и приём отчётов v1."""
import hashlib
import json
import secrets
import keyword
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4


class AccessError(ValueError):
    pass


class SyncConflict(ValueError):
    pass

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 2 * 1024 * 1024
SCHEMA = json.loads((ROOT / "contracts/v1.schema.json").read_text(encoding="utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())


def require(test, message):
    if not test:
        raise ValueError(message)


def encode(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def checked(data, kind):
    require(len(data) <= LIMIT, "Файл превышает 2 МиБ.")

    def fields(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "В JSON повторяется ключ.")
        return result

    def reject_number(_):
        raise ValueError("JSON поддерживает только безопасные целые числа.")

    try:
        doc = json.loads(data.decode("utf-8"), object_pairs_hook=fields,
                         parse_float=reject_number, parse_constant=reject_number)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("Ожидается валидный документ JSON UTF-8.") from None

    def values(value, depth=0):
        if isinstance(value, (dict, list)):
            require(depth < 20, "JSON содержит слишком глубокое вложение.")
            for item in (value.values() if isinstance(value, dict) else value):
                values(item, depth + 1)
        elif type(value) is int:
            require(abs(value) <= 9007199254740991, "Число выходит за диапазон безопасных целых.")
        elif isinstance(value, str):
            value.encode("utf-8")

    values(doc)
    require(isinstance(doc, dict) and doc.get("kind") == kind and doc.get("schemaVersion") == 1,
            "Неподдерживаемый тип или версия файла.")
    require(VALIDATOR.is_valid(doc), "Файл не соответствует схеме " + kind + " v1.")
    if kind == "template":
        ids = {task["id"] for task in doc["tasks"]}
        require(len(ids) == len(doc["tasks"]), "В шаблоне повторяются задания.")
        for task in doc["tasks"]:
            require(not keyword.iskeyword(task["functionName"]), "Имя функции является ключевым словом Python.")
    if kind == "report":
        for key in ("assignmentId", "reportId"):
            require(UUID(doc[key]).version == 4, "Идентификатор отчёта или выдачи должен быть UUID v4.")
    return doc


def compare(left, right):
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


class Store:
    def __init__(self, path):
        self.path = path
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS rounds (
                    id TEXT NOT NULL, revision INTEGER NOT NULL, assignment TEXT NOT NULL,
                    status TEXT NOT NULL, comment TEXT,
                    PRIMARY KEY (id, revision)
                );
                CREATE TABLE IF NOT EXISTS access_keys (
                    assignment_id TEXT NOT NULL, revision INTEGER NOT NULL, digest TEXT NOT NULL UNIQUE,
                    PRIMARY KEY (assignment_id, revision),
                    FOREIGN KEY (assignment_id, revision) REFERENCES rounds(id, revision)
                );
                CREATE TABLE IF NOT EXISTS progress (
                    assignment_id TEXT NOT NULL, revision INTEGER NOT NULL,
                    sequence INTEGER NOT NULL, document TEXT NOT NULL, received_at TEXT NOT NULL,
                    PRIMARY KEY (assignment_id, revision),
                    FOREIGN KEY (assignment_id, revision) REFERENCES rounds(id, revision)
                );
                CREATE TABLE IF NOT EXISTS reports (
                    id TEXT PRIMARY KEY, assignment_id TEXT NOT NULL, revision INTEGER NOT NULL,
                    document TEXT NOT NULL, received_at TEXT NOT NULL, channel TEXT NOT NULL,
                    UNIQUE (assignment_id, revision),
                    FOREIGN KEY (assignment_id, revision) REFERENCES rounds(id, revision)
                );
            """)

    @contextmanager
    def db(self, write=False):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def insert(self, db, assignment):
        data = encode(assignment)
        checked(data.encode("utf-8"), "assignment")
        db.execute("INSERT INTO rounds VALUES (?, ?, ?, 'issued', NULL)",
                   (assignment["assignmentId"], assignment["revision"], data))
        return assignment

    def issue(self, template, label, hints, due):
        issued = now()
        if due is not None:
            checked_date = parse_date(due)
            require(checked_date > parse_date(issued), "Срок должен быть позже момента выдачи.")
        assignment = dict(schemaVersion=1, kind="assignment", assignmentId=str(uuid4()), revision=1,
                          studentLabel=label.strip(), issuedAt=issued, dueAt=due, allowHints=hints,
                          template=template)
        with self.db(write=True) as db:
            return self.insert(db, assignment)

    def history(self):
        with self.db() as db:
            rows = db.execute("""
                SELECT rounds.*, reports.document, reports.received_at,
                       progress.document AS snapshot, progress.received_at AS synced_at
                FROM rounds LEFT JOIN reports ON rounds.id = reports.assignment_id
                AND rounds.revision = reports.revision
                LEFT JOIN progress ON rounds.id = progress.assignment_id
                AND rounds.revision = progress.revision ORDER BY rounds.rowid DESC
            """).fetchall()
        return [dict(assignment=json.loads(row["assignment"]), status=row["status"], comment=row["comment"],
                     report=json.loads(row["document"]) if row["document"] else None,
                     receivedAt=row["received_at"], syncedAt=row["synced_at"],
                     progress=json.loads(row["snapshot"]) if row["snapshot"] else None) for row in rows]

    def get_round(self, db, assignment_id, revision):
        row = db.execute("SELECT * FROM rounds WHERE id=? AND revision=?", (assignment_id, revision)).fetchone()
        require(row, "Выдача или раунд отсутствует в базе.")
        return row

    def export(self, assignment_id, revision):
        with self.db() as db:
            return json.loads(self.get_round(db, assignment_id, revision)["assignment"])

    def issue_key(self, assignment_id, revision):
        key = secrets.token_urlsafe(32)
        with self.db(write=True) as db:
            row = self.get_round(db, assignment_id, revision)
            require(row["status"] in ("issued", "in_progress"), "Раунд уже сдан или закрыт.")
            db.execute("""
                INSERT INTO access_keys VALUES (?, ?, ?)
                ON CONFLICT(assignment_id, revision) DO UPDATE SET digest=excluded.digest
            """, (assignment_id, revision, self.digest(key)))
        return key

    def revoke_key(self, assignment_id, revision):
        with self.db(write=True) as db:
            db.execute("DELETE FROM access_keys WHERE assignment_id=? AND revision=?", (assignment_id, revision))

    @staticmethod
    def digest(key):
        return hashlib.sha256(key.encode("ascii")).hexdigest()

    def authorize(self, db, key):
        row = db.execute("""
            SELECT rounds.* FROM access_keys JOIN rounds
            ON rounds.id=access_keys.assignment_id AND rounds.revision=access_keys.revision
            WHERE digest=?
        """, (self.digest(key),)).fetchone()
        if row is None:
            raise AccessError("Ссылка недействительна или отозвана.")
        return row

    def linked_assignment(self, key):
        with self.db() as db:
            row = self.authorize(db, key)
            if row["status"] not in ("issued", "in_progress"):
                raise AccessError("Раунд уже сдан или закрыт.")
            return json.loads(row["assignment"])

    @staticmethod
    def validate_items(items, assignment):
        expected = {task["id"] for task in assignment["template"]["tasks"]}
        actual = {item["taskId"] for item in items}
        require(expected == actual and len(actual) == len(items),
                "Задания документа не совпадают с выданным комплектом.")
        require(assignment["allowHints"] or all(not item["hintsOpened"] for item in items),
                "Счётчик подсказок не соответствует условиям выдачи.")

    def save_progress(self, data, key):
        snapshot = checked(data, "progress")
        identity = snapshot["assignmentId"], snapshot["revision"]
        with self.db(write=True) as db:
            row = self.authorize(db, key)
            if (row["id"], row["revision"]) != identity:
                raise AccessError("Ссылка относится к другой выдаче.")
            if row["status"] not in ("issued", "in_progress"):
                raise SyncConflict("Раунд уже сдан или закрыт.")
            items = snapshot["items"]
            self.validate_items(items, json.loads(row["assignment"]))
            require(all(not item["passed"] or item["attempts"] > 0 and item["code"].strip() for item in items),
                    "Для решённого задания нужны код и попытка.")
            previous = db.execute("SELECT * FROM progress WHERE assignment_id=? AND revision=?", identity).fetchone()
            sequence = snapshot["sequence"]
            if previous and sequence <= previous["sequence"]:
                if sequence == previous["sequence"] and compare(snapshot, json.loads(previous["document"])):
                    return dict(sequence=sequence, receivedAt=previous["received_at"])
                raise SyncConflict("На сервере уже есть другой снимок прогресса.")
            received = now()
            db.execute("""
                INSERT INTO progress VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(assignment_id, revision) DO UPDATE SET
                    sequence=excluded.sequence, document=excluded.document, received_at=excluded.received_at
            """, (*identity, sequence, encode(snapshot), received))
            db.execute("UPDATE rounds SET status='in_progress' WHERE id=? AND revision=?", identity)
            return dict(sequence=sequence, receivedAt=received)

    def import_report(self, data, key=None):
        report = checked(data, "report")
        assignment_id, revision = report["assignmentId"], report["revision"]
        with self.db(write=True) as db:
            if key is not None:
                row = self.authorize(db, key)
                if (row["id"], row["revision"]) != (assignment_id, revision):
                    raise AccessError("Ссылка относится к другой выдаче.")
            else:
                row = self.get_round(db, assignment_id, revision)
            saved = db.execute("SELECT * FROM reports WHERE id=?", (report["reportId"],)).fetchone()
            if saved:
                require(compare(json.loads(saved["document"]), report), "Этот reportId уже сохранён с другим содержимым.")
                return dict(duplicate=True, receivedAt=saved["received_at"], reportId=report["reportId"])
            require(row["status"] in ("issued", "in_progress"), "Раунд уже сдан или закрыт.")
            assignment = json.loads(row["assignment"])
            self.validate_items(report["items"], assignment)
            received = now()
            db.execute("INSERT INTO reports VALUES (?, ?, ?, ?, ?, ?)",
                       (report["reportId"], assignment_id, revision, encode(report), received,
                        "link" if key is not None else "file"))
            db.execute("UPDATE rounds SET status='submitted' WHERE id=? AND revision=?", (assignment_id, revision))
            db.execute("DELETE FROM progress WHERE assignment_id=? AND revision=?", (assignment_id, revision))
            return dict(duplicate=False, receivedAt=received, reportId=report["reportId"])

    def decide(self, assignment_id, revision, decision, comment):
        require(decision in ("accepted", "returned"), "Неизвестное решение.")
        comment = comment.strip()
        require(decision != "returned" or 0 < len(comment) <= 4000, "Введите комментарий к доработке.")
        with self.db(write=True) as db:
            row = self.get_round(db, assignment_id, revision)
            require(row["status"] == "submitted", "Решение доступно после импорта отчёта.")
            db.execute("UPDATE rounds SET status=?, comment=? WHERE id=? AND revision=?",
                       (decision, comment if decision == "returned" else None, assignment_id, revision))
            if decision == "returned":
                assignment = json.loads(row["assignment"])
                issued = now()
                due = assignment["dueAt"]
                if due is not None and parse_date(due) <= parse_date(issued):
                    due = None
                return self.insert(db, dict(assignment, revision=revision + 1, issuedAt=issued, dueAt=due))
        return None


def parse_date(value):
    require(isinstance(value, str) and value.endswith("Z"), "Укажите срок в UTC.")
    return datetime.fromisoformat(value)
