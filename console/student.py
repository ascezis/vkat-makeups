"""Временный сервер комплекта и приёма отчётов."""
import mimetypes
from ipaddress import IPv4Interface, IPv4Network, IPv4Address
from sqlite3 import Error as DatabaseError
from socketserver import TCPServer
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from urllib.parse import unquote

from store import AccessError, LIMIT, SyncConflict, encode


def lan_interface(value):
    interface = IPv4Interface(value)
    if "/" not in value or not any(interface.network.subnet_of(IPv4Network(block))
                                   for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        raise ValueError("Укажите частный IPv4 и префикс сети, например 192.168.1.10/24.")
    if interface.network.prefixlen < 31 and interface.ip in (
            interface.network.network_address, interface.network.broadcast_address):
        raise ValueError("Нужен адрес компьютера в выбранной сети.")
    return interface


class Listener(ThreadingHTTPServer):
    daemon_threads = False

    def server_bind(self):
        # Для IP-ссылок не нужен обратный DNS, в классе он может быть недоступен.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address

    def verify_request(self, request, client_address):
        return IPv4Address(client_address[0]) in self.network


class StudentServer:
    def __init__(self, store, root, port, lan=None):
        self.interface = lan_interface(lan) if lan else IPv4Interface('127.0.0.1/32')
        self.store = store
        self.root = Path(root).resolve()
        self.port = port
        self.server = None
        self.thread = None
        self.lock = Lock()

    @property
    def url(self):
        server = self.server
        return f"http://{self.interface.ip}:{server.server_port}" if server else None

    def start(self):
        with self.lock:
            if self.server is None:
                if not (self.root / "index.html").is_file() or not (self.root / "app/makeups.js").is_file():
                    raise ValueError("Укажите каталог ВКАТа через --vkat.")
                server = Listener((str(self.interface.ip), self.port), student_handler(self.store, self.root))
                server.network = self.interface.network
                self.server = server
                self.thread = Thread(target=server.serve_forever, daemon=True)
                self.thread.start()
            return self.url

    def stop(self):
        with self.lock:
            if self.server is not None:
                self.server.shutdown()
                self.server.server_close()
                self.thread.join()
                self.server = self.thread = None


def student_handler(store, root):
    class StudentHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            # Не записывать URL и данные запросов учеников.
            pass

        def setup(self):
            self.request.settimeout(10)
            super().setup()

        def reply(self, body, mime, status=200):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body)

        def json(self, value, status=200):
            self.reply(encode(value).encode(), "application/json; charset=utf-8", status)

        def allowed_host(self):
            if self.headers.get_all("Host") == [f"{self.server.server_address[0]}:{self.server.server_port}"]:
                return True
            self.json({"error": "Используйте адрес персональной ссылки."}, 403)
            return False

        def key(self):
            auth = self.headers.get("Authorization", "")
            match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", auth)
            if not match:
                raise AccessError("Не указан ключ выдачи.")
            return match.group(1)

        def do_GET(self):
            if not self.allowed_host():
                return
            path = unquote(self.path.partition("?")[0])
            if path == "/api/v1/assignment":
                try:
                    self.json(store.linked_assignment(self.key()))
                except AccessError as error:
                    self.json({"error": str(error)}, 401)
                return
            parts = path.split("/")[1:]
            if not parts:
                self.send_error(400)
                return
            if path in ("/", "/index.html"):
                parts = ["index.html"]
            elif (parts[0] not in ("app", "content", "assets")
                  or any(not part or part.startswith(".") or part.endswith((" ", "."))
                         or any(char in part for char in "\\:\x00") for part in parts)):
                self.json({"error": "Страница не найдена."}, 404)
                return
            file = root.joinpath(*parts)
            try:
                allowed = not file.is_reserved() and file.resolve() == file and file.is_file()
            except (OSError, RuntimeError):
                allowed = False
            if not allowed:
                self.json({"error": "Страница не найдена."}, 404)
                return
            mime = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            self.reply(file.read_bytes(), mime)

        def do_PUT(self):
            self.receive('/api/v1/progress')

        def do_POST(self):
            self.receive('/api/v1/reports')

        def receive(self, endpoint):
            if not self.allowed_host():
                return
            if self.path != endpoint:
                self.json({"error": "Действие не найдено."}, 404)
                return
            if self.headers.get_all("Origin") != ["http://" + self.headers["Host"]]:
                self.json({"error": "Откройте ВКАТ из персональной ссылки."}, 403)
                return
            try:
                key = self.key()
                with store.db() as db:
                    store.authorize(db, key)  # Повторно проверяется внутри транзакции записи.
                if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1:
                    self.json({"error": "Укажите размер документа."}, 400)
                    return
                length = int(self.headers["Content-Length"])
                if not 0 <= length <= LIMIT:
                    self.json({"error": "Документ превышает 2 МиБ."}, 413)
                    return
                data = self.rfile.read(length)
                if len(data) != length:
                    self.json({"error": "Документ получен не полностью."}, 400)
                    return
                if endpoint == '/api/v1/progress':
                    self.json(store.save_progress(data, key))
                    return
                result = store.import_report(data, key)
                self.json(dict(reportId=result["reportId"], receivedAt=result["receivedAt"], status="submitted"),
                          200 if result["duplicate"] else 201)
            except AccessError as error:
                self.json({"error": str(error)}, 403)
            except SyncConflict as error:
                self.json({"error": str(error)}, 409)
            except DatabaseError:
                self.json({"error": "Ошибка записи. Сохраните отчёт файлом."}, 503)
            except ValueError as error:
                self.json({"error": str(error)}, 422)

    return StudentHandler
