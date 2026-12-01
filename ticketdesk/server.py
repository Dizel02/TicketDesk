"""HTTP REST API и раздача статического интерфейса."""

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlparse

from .service import TicketNotFound, ValidationError

STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
}


def make_server(service, static_dir, host="127.0.0.1", port=8765, version_label="TicketDesk 1.0"):
    static_root = Path(static_dir).resolve()

    class TicketHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _json(self, code, payload):
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError as exc:
                raise ValidationError("Некорректный заголовок Content-Length") from exc
            if length <= 0 or length > 100_000:
                raise ValidationError("Тело JSON-запроса должно быть от 1 до 100000 байт")
            raw = self.rfile.read(length)
            try:
                return json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValidationError("Некорректный синтаксис JSON") from exc

        def _serve_static(self, raw_path):
            rel = "index.html" if raw_path == "/" else raw_path.lstrip("/")
            candidate = (static_root / rel).resolve()
            if not str(candidate).startswith(str(static_root)) or not candidate.is_file():
                self._json(HTTPStatus.NOT_FOUND, {"error": "Ресурс не найден"})
                return
            data = candidate.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", STATIC_TYPES.get(candidate.suffix, "application/octet-stream"))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _route(self, method):
            parsed = urlparse(self.path)
            path = parsed.path

            if not path.startswith("/api/"):
                if method == "GET":
                    self._serve_static(path)
                else:
                    self._json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "Метод не поддерживается"})
                return

            if path == "/api/health" and method == "GET":
                return self._json(200, {"ok": True})
            if path == "/api/meta" and method == "GET":
                return self._json(200, {"version": version_label})
            if path == "/api/report" and method == "GET":
                return self._json(200, service.report())

            if path == "/api/tickets":
                if method == "GET":
                    params = parse_qs(parsed.query, keep_blank_values=True)
                    return self._json(200, {"tickets": service.list_tickets(
                        status=next(iter(params.get("status", (None,)))),
                        priority=next(iter(params.get("priority", (None,)))),
                        query=next(iter(params.get("query", (None,)))),
                        assignee=next(iter(params.get("assignee", (None,)))),
                    )})
                if method == "POST":
                    ticket = service.create_ticket(self._read_json())
                    return self._json(201, {"ticket": ticket})

            match_status = re.fullmatch(r"/api/tickets/(\d+)/status", path)
            if match_status and method == "PATCH":
                payload = self._read_json()
                if not isinstance(payload, dict):
                    raise ValidationError("Ожидается JSON-объект")
                ticket = service.change_ticket_status(int(match_status.group(1)), payload.get("status"))
                return self._json(200, {"ticket": ticket})

            match_history = re.fullmatch(r"/api/tickets/(\d+)/history", path)
            if match_history and method == "GET":
                history = service.ticket_history(int(match_history.group(1)))
                return self._json(200, {"history": history})

            match_item = re.fullmatch(r"/api/tickets/(\d+)", path)
            if match_item:
                ticket_id = int(match_item.group(1))
                if method == "GET":
                    return self._json(200, {"ticket": service.get_ticket(ticket_id)})
                if method == "PATCH":
                    return self._json(200, {"ticket": service.update_ticket(ticket_id, self._read_json())})
                if method == "DELETE":
                    service.delete_ticket(ticket_id)
                    return self._json(200, {"deleted": ticket_id})

            self._json(HTTPStatus.NOT_FOUND, {"error": "Маршрут API не найден"})

        def _handle(self, method):
            try:
                self._route(method)
            except ValidationError as exc:
                self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except TicketNotFound as exc:
                self._json(HTTPStatus.NOT_FOUND, {"error": str(exc)})

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def do_PATCH(self):
            self._handle("PATCH")

        def do_DELETE(self):
            self._handle("DELETE")

    return ThreadingHTTPServer((host, port), TicketHandler)
