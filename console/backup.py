"""Снимок базы преподавателя и восстановление в новый файл."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import tempfile
from time import monotonic
from uuid import uuid4

DEFAULT = Path(__file__).resolve().parents[1] / "data/makeups.sqlite3"


def verify(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute(
            "PRAGMA foreign_key_check").fetchone():
        raise ValueError("Повреждена база или нарушены связи.")
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    legacy = {"rounds", "reports"}
    if tables not in (legacy, legacy | {"access_keys"}, legacy | {"access_keys", "progress"}):
        raise ValueError("Неизвестная структура базы отработок.")
    for query in (
        "SELECT id, revision, assignment, status, comment FROM rounds",
        "SELECT assignment_id, revision, digest FROM access_keys",
        "SELECT assignment_id, revision, sequence, document, received_at FROM progress",
        "SELECT id, assignment_id, revision, document, received_at, channel FROM reports",
    ):
        if query.split()[-1] in tables:
            db.execute(query + " LIMIT 0")
    return tables


def snapshot(source, target, restore=False):
    source, target = Path(source).resolve(strict=True), Path(target).absolute()
    if target.exists() or any(Path(str(target) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise FileExistsError("Выберите новое имя базы.")
    target.parent.mkdir(parents=True, exist_ok=True)
    deadline = monotonic() + 60

    def progress(status, remaining, total):
        if monotonic() > deadline:
            raise TimeoutError("Не удалось снять копию за минуту.")

    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / "snapshot.sqlite3"
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src, closing(
                sqlite3.connect(stage)) as dest:
            src.backup(dest, pages=128, progress=progress)
            dest.execute("PRAGMA journal_mode=DELETE")
            dest.execute("PRAGMA trusted_schema=OFF")
            tables = verify(dest)
            if restore and "access_keys" in tables:
                with dest:
                    dest.execute("DELETE FROM access_keys")
                verify(dest)
        # Публикуем только готовый файл, без замены существующего даже при гонке.
        os.link(stage, target)
    return target


def backup(source):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")
    return snapshot(source, Path(source).parent / "backups" / f"makeups-{stamp}-{uuid4().hex[:8]}.sqlite3")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT)
    parser.add_argument("--restore", type=Path, metavar="COPY")
    args = parser.parse_args()
    print(snapshot(args.restore, args.db, restore=True) if args.restore else backup(args.db))
