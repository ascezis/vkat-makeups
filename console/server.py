"""Локальная консоль. Запуск из корня: python console/server.py."""
import argparse
import json
import secrets
import sqlite3
from backup import backup
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from store import LIMIT, ROOT, Store, checked, encode, require
from student import StudentServer

WEB = Path(__file__).with_name("web")
ASSETS = {
    "/": ("index.html", "text/html"),
    "/console.js": ("console.js", "text/javascript"),
    "/console.css": ("console.css", "text/css"),
}


def handler(store, bank, token, student=None):
    def templates():
        catalog = {}
        files = sorted(bank.glob("*.json"))
        if not files and bank == ROOT / "bank":
            files = [ROOT / "examples/template.json"]
        for file in files:
            template = checked(file.read_bytes(), "template")
            key = template["templateId"], template["templateVersion"]
            require(key not in catalog, "В банке повторяется версия шаблона.")
            catalog[key] = template
        return catalog

    class Handler(BaseHTTPRequestHandler):
        def reply(self, body, content_type, status=200, filename=None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
            if filename:
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.end_headers()
            self.wfile.write(body)

        def json(self, value, status=200):
            self.reply(encode(value).encode(), "application/json; charset=utf-8", status)

        def route(self, method):
            host = self.headers.get("Host")
            port = self.server.server_port
            if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                self.json({"error": "Откройте консоль по локальному адресу."}, 403)
                return
            path = urlsplit(self.path).path
            try:
                if method == "GET":
                    if path in ASSETS:
                        name, mime = ASSETS[path]
                        self.reply((WEB / name).read_bytes(), mime + "; charset=utf-8")
                    elif path == "/state":
                        catalog = [dict(id=t["templateId"], version=t["templateVersion"], title=t["title"],
                                        count=len(t["tasks"]), tasks=[dict(title=x["title"], assignment=x["assignment"])
                                        for x in t["tasks"]]) for t in templates().values()]
                        self.json(dict(token=token, templates=catalog, rounds=store.history(), studentUrl=student.url if student else None,
                                       interface=str(student.interface) if student else None))
                    elif path.startswith("/export/"):
                        _, _, assignment_id, revision = path.split("/")
                        payload = store.export(assignment_id, int(revision))
                        filename = f'{payload["template"]["templateId"]}-{payload["assignmentId"]}-r{revision}.vkat'
                        self.reply(encode(payload).encode(), "application/json; charset=utf-8", filename=filename)
                    else:
                        self.json({"error": "Страница не найдена."}, 404)
                    return

                if self.headers.get("Origin") != f"http://{host}" or self.headers.get("X-Console-Token") != token:
                    self.json({"error": "Запрос должен исходить из локальной консоли."}, 403)
                    return
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 <= size <= LIMIT:
                    self.json({"error": "Файл превышает 2 МиБ."}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
                    return
                data = self.rfile.read(size)
                if path == "/reports":
                    self.json(store.import_report(data))
                    return
                payload = json.loads(data)
                if path == "/backup":
                    self.json({"file": backup(store.path).name}, 201)
                elif path == "/student":
                    require(student, "Ученический сервер не настроен.")
                    action = payload["action"]
                    if action == "start":
                        self.json({"url": student.start()})
                    elif action == "stop":
                        student.stop()
                        self.json({"url": None})
                    elif action in ("link", "revoke"):
                        assignment_id, revision = payload["assignmentId"], payload["revision"]
                        if action == "link":
                            require(student.url, "Сначала запустите ученический сервер.")
                            key = store.issue_key(assignment_id, revision)
                            self.json({"link": student.url + "/#makeup=" + key})
                        else:
                            store.revoke_key(assignment_id, revision)
                            self.json({})
                    else:
                        self.json({"error": "Неизвестное действие."}, 422)
                elif path == "/issue":
                    key = payload["templateId"], payload["templateVersion"]
                    template = templates().get(key)
                    require(template, "Шаблон отсутствует в банке.")
                    self.json(store.issue(template, payload["studentLabel"], payload["allowHints"], payload["dueAt"]), 201)
                elif path == "/cancel":
                    store.cancel(payload["assignmentId"], payload["revision"])
                    self.json({})
                elif path == "/decision":
                    self.json(store.decide(payload["assignmentId"], payload["revision"],
                                           payload["decision"], payload["comment"]))
                else:
                    self.json({"error": "Действие не найдено."}, 404)
            except (ValueError, KeyError, TypeError) as error:
                self.json({"error": str(error)}, 422)
            except sqlite3.Error:
                self.json({"error": "Ошибка SQLite. Проверьте диск и базу."}, 503)
            except OSError as error:
                self.json({"error": str(error)}, 500)

        def do_GET(self):
            self.route("GET")

        def do_POST(self):
            self.route("POST")

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8840)
    parser.add_argument("--db", type=Path, default=ROOT / "data/makeups.sqlite3")
    parser.add_argument("--bank", type=Path, default=ROOT / "bank")
    parser.add_argument("--vkat", type=Path, default=ROOT.parent / "CONNECT-SYSTEM")
    parser.add_argument("--student-port", type=int, default=8841)
    parser.add_argument("--student-lan", metavar="IPv4/PREFIX", help="Адрес преподавателя и подсеть класса")
    args = parser.parse_args()
    args.db.parent.mkdir(parents=True, exist_ok=True)
    store = Store(args.db)
    student = StudentServer(store, args.vkat, args.student_port, args.student_lan)
    with ThreadingHTTPServer(("127.0.0.1", args.port),
                             handler(store, args.bank, secrets.token_urlsafe(32), student)) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            student.stop()


if __name__ == "__main__":
    main()
