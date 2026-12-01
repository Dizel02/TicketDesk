import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app import seed_demo
from ticketdesk.server import make_server
from ticketdesk.service import TicketNotFound, TicketService, ValidationError
from ticketdesk.storage import TicketRepository


class BaseTicketTest(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test.sqlite3"
        self.repo = TicketRepository(self.db_path)
        self.service = TicketService(self.repo)

    def tearDown(self):
        self.tmp_dir.cleanup()


class TestTicketServiceUnit(BaseTicketTest):
    """Модульные тесты бизнес-логики (FR-01 — FR-20, FR-24)."""

    def test_01_create_valid_ticket_defaults(self):
        t = self.service.create_ticket({"title": "  Принтер не печатает  "})
        self.assertEqual(t["title"], "Принтер не печатает")
        self.assertEqual(t["description"], "")
        self.assertEqual(t["priority"], "medium")
        self.assertEqual(t["status"], "new")
        self.assertTrue(t["created_at"])
        self.assertEqual(t["created_at"], t["updated_at"])

    def test_02_title_min_boundary_after_strip_fails(self):
        with self.assertRaises(ValidationError):
            self.service.create_ticket({"title": "   АБ   "})

    def test_03_title_max_boundary_after_strip_passes(self):
        raw_title = "  " + ("П" * 100) + "  "
        t = self.service.create_ticket({"title": raw_title})
        self.assertEqual(len(t["title"]), 100)

    def test_04_title_invalid_types_and_overflow(self):
        for bad in ("", "  ", "аб", "я" * 101, 123, None):
            with self.subTest(title=bad):
                with self.assertRaises(ValidationError):
                    self.service.create_ticket({"title": bad})

    def test_05_description_trim_and_length_limits(self):
        t = self.service.create_ticket({"title": "Тест", "description": "  Описание  "})
        self.assertEqual(t["description"], "Описание")

        t_max = self.service.create_ticket({"title": "Макс", "description": "О" * 500})
        self.assertEqual(len(t_max["description"]), 500)

        with self.assertRaises(ValidationError):
            self.service.create_ticket({"title": "Перебор", "description": "О" * 501})

    def test_06_priority_validation(self):
        for pr in ("low", "medium", "high"):
            t = self.service.create_ticket({"title": f"Заявка {pr}", "priority": pr})
            self.assertEqual(t["priority"], pr)

        with self.assertRaises(ValidationError):
            self.service.create_ticket({"title": "Тест", "priority": "critical"})

    def test_07_update_ticket_preserves_and_changes_priority(self):
        t = self.service.create_ticket({"title": "Старое", "description": "Текст", "priority": "low"})
        updated = self.service.update_ticket(t["id"], {"priority": "high"})
        self.assertEqual(updated["priority"], "high")
        self.assertEqual(updated["title"], "Старое")
        self.assertEqual(updated["description"], "Текст")

    def test_08_update_rejects_empty_unknown_or_status(self):
        t = self.service.create_ticket({"title": "Заявка"})
        for bad_payload in ({}, {"unknown": 1}, {"status": "in_progress"}):
            with self.subTest(payload=bad_payload):
                with self.assertRaises(ValidationError):
                    self.service.update_ticket(t["id"], bad_payload)

    def test_09_status_transitions_lifecycle(self):
        t = self.service.create_ticket({"title": "Жизненный цикл"})
        t = self.service.change_ticket_status(t["id"], "in_progress")
        self.assertEqual(t["status"], "in_progress")
        t = self.service.change_ticket_status(t["id"], "done")
        self.assertEqual(t["status"], "done")

    def test_10_final_status_done_forbids_transitions(self):
        t = self.service.create_ticket({"title": "Конечный статус"})
        self.service.change_ticket_status(t["id"], "in_progress")
        self.service.change_ticket_status(t["id"], "done")
        with self.assertRaises(ValidationError):
            self.service.change_ticket_status(t["id"], "in_progress")

    def test_11_history_records_real_previous_status_and_order(self):
        t = self.service.create_ticket({"title": "История"})
        self.assertEqual(self.service.ticket_history(t["id"]), [])

        self.service.change_ticket_status(t["id"], "in_progress")
        self.service.change_ticket_status(t["id"], "done")
        latest, first = self.service.ticket_history(t["id"])

        self.assertEqual(latest["previous_status"], "in_progress")
        self.assertEqual(latest["new_status"], "done")
        self.assertEqual(first["previous_status"], "new")
        self.assertEqual(first["new_status"], "in_progress")

    def test_12_filter_by_priority_and_status(self):
        t1 = self.service.create_ticket({"title": "Низкий", "priority": "low"})
        t2 = self.service.create_ticket({"title": "Высокий", "priority": "high"})
        self.service.change_ticket_status(t2["id"], "in_progress")

        high_only = self.service.list_tickets(priority="high")
        self.assertEqual([x["id"] for x in high_only], [t2["id"]])

        combo = self.service.list_tickets(status="in_progress", priority="high")
        self.assertEqual([x["id"] for x in combo], [t2["id"]])
        self.assertEqual(self.service.list_tickets(status="new", priority="high"), [])

    def test_13_search_query_substring_casefold_title_and_description(self):
        t1 = self.service.create_ticket({"title": "Не работает принтер HP", "description": "Этаж 1"})
        t2 = self.service.create_ticket({"title": "Сеть", "description": "В кабинете 205 пропал Wi-Fi"})

        by_title = self.service.list_tickets(query="ПРИНТЕР")
        self.assertEqual([x["id"] for x in by_title], [t1["id"]])

        by_desc = self.service.list_tickets(query="205")
        self.assertEqual([x["id"] for x in by_desc], [t2["id"]])
    def test_14_report_counts_done_and_invariants(self):
        t1 = self.service.create_ticket({"title": "Заявка 1", "priority": "low"})
        t2 = self.service.create_ticket({"title": "Заявка 2", "priority": "high"})
        self.service.change_ticket_status(t2["id"], "in_progress")
        self.service.change_ticket_status(t2["id"], "done")

        rep = self.service.report()
        self.assertEqual(rep["total"], 2)
        self.assertEqual(rep["by_status"], {"new": 1, "in_progress": 0, "done": 1, "cancelled": 0})
        self.assertEqual(rep["by_priority"], {"low": 1, "medium": 0, "high": 1})

    def test_15_delete_cascades_history_and_raises_not_found(self):
        t = self.service.create_ticket({"title": "На удаление"})
        self.service.change_ticket_status(t["id"], "cancelled")
        self.assertTrue(self.service.delete_ticket(t["id"]))

        with self.assertRaises(TicketNotFound):
            self.service.get_ticket(t["id"])
        with self.assertRaises(TicketNotFound):
            self.service.ticket_history(t["id"])

    def test_16_persistence_across_repository_reinit(self):
        t = self.service.create_ticket({"title": "Сохранение БД"})
        reopened_service = TicketService(TicketRepository(self.db_path))
        loaded = reopened_service.get_ticket(t["id"])
        self.assertEqual(loaded["title"], "Сохранение БД")

    def test_17_seed_demo_runs_only_on_empty_db(self):
        seed_demo(self.service)
        self.assertEqual(self.service.report()["total"], 5)
        seed_demo(self.service)
        self.assertEqual(self.service.report()["total"], 5)


class TestTicketHttpIntegration(BaseTicketTest):
    """Интеграционные HTTP API тесты (FR-21 — FR-23)."""

    def setUp(self):
        super().setUp()
        static_dir = Path(__file__).resolve().parent.parent / "static"
        self.server = make_server(self.service, static_dir, host="127.0.0.1", port=0, version_label="Тест")
        _, self.port = self.server.server_address
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def _req(self, method, path, data=None, raw_bytes=None):
        headers = {}
        body = None
        if raw_bytes is not None:
            body = raw_bytes
            headers["Content-Type"] = "application/json"
        elif data is not None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = Request(self.base_url + path, data=body, headers=headers, method=method)
        try:
            with urlopen(req) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def test_18_health_and_meta_endpoints(self):
        code, health = self._req("GET", "/api/health")
        self.assertEqual(code, 200)
        self.assertEqual(health, {"ok": True})

        code, meta = self._req("GET", "/api/meta")
        self.assertEqual(code, 200)
        self.assertEqual(meta["version"], "Тест")

    def test_19_crud_and_history_via_http(self):
        code, created = self._req("POST", "/api/tickets", {"title": "HTTP заявка", "priority": "high"})
        self.assertEqual(code, 201)
        tid = created["ticket"]["id"]

        code, patched = self._req("PATCH", f"/api/tickets/{tid}", {"priority": "low"})
        self.assertEqual(code, 200)
        self.assertEqual(patched["ticket"]["priority"], "low")

        code, st = self._req("PATCH", f"/api/tickets/{tid}/status", {"status": "in_progress"})
        self.assertEqual(code, 200)
        self.assertEqual(st["ticket"]["status"], "in_progress")

        code, hist = self._req("GET", f"/api/tickets/{tid}/history")
        self.assertEqual(code, 200)
        (first_item,) = hist["history"]
        self.assertEqual(first_item["previous_status"], "new")

        code, deleted = self._req("DELETE", f"/api/tickets/{tid}")
        self.assertEqual(code, 200)
        self.assertEqual(deleted, {"deleted": tid})

    def test_20_not_found_returns_404(self):
        for method, path, payload in (
            ("GET", "/api/tickets/999", None),
            ("PATCH", "/api/tickets/999", {"title": "Новое"}),
            ("PATCH", "/api/tickets/999/status", {"status": "in_progress"}),
            ("GET", "/api/tickets/999/history", None),
            ("DELETE", "/api/tickets/999", None),
        ):
            with self.subTest(method=method, path=path):
                code, body = self._req(method, path, payload)
                self.assertEqual(code, 404)
                self.assertIn("error", body)

    def test_21_malformed_json_and_empty_body_return_400(self):
        code, body = self._req("POST", "/api/tickets", raw_bytes=b"{invalid_json")
        self.assertEqual(code, 400)
        self.assertIn("error", body)

        code, body = self._req("POST", "/api/tickets", raw_bytes=b"")
        self.assertEqual(code, 400)
        self.assertIn("error", body)

    def test_22_invalid_query_filters_return_400(self):
        code, body = self._req("GET", "/api/tickets?status=bad_status")
        self.assertEqual(code, 400)
        self.assertIn("error", body)


class TestAssigneeExtension(TestTicketHttpIntegration):
    """Тесты модернизации: Исполнитель заявки (EX-01 — EX-06)."""

    def test_23_assignee_create_trim_and_max_length(self):
        t = self.service.create_ticket({"title": "Заявка", "assignee": "  Иванов И.И.  "})
        self.assertEqual(t["assignee"], "Иванов И.И.")

        t_max = self.service.create_ticket({"title": "Макс", "assignee": "А" * 80})
        self.assertEqual(len(t_max["assignee"]), 80)

        with self.assertRaises(ValidationError):
            self.service.create_ticket({"title": "Перебор", "assignee": "А" * 81})

    def test_24_assignee_update_and_clear(self):
        t = self.service.create_ticket({"title": "Смена исполнителя", "assignee": "Петров"})
        t = self.service.update_ticket(t["id"], {"assignee": "Сидоров"})
        self.assertEqual(t["assignee"], "Сидоров")

        t = self.service.update_ticket(t["id"], {"assignee": ""})
        self.assertEqual(t["assignee"], "")

    def test_25_assignee_exact_filter_via_http(self):
        self._req("POST", "/api/tickets", {"title": "Заявка 1", "assignee": "Ivanov"})
        self._req("POST", "/api/tickets", {"title": "Заявка 2", "assignee": "Ivanov Petr"})
        self._req("POST", "/api/tickets", {"title": "Заявка 3"})

        code, res = self._req("GET", "/api/tickets?assignee=Ivanov")
        self.assertEqual(code, 200)
        (found,) = res["tickets"]
        self.assertEqual(found["title"], "Заявка 1")

    def test_26_sqlite_migration_from_legacy_schema(self):
        legacy_db = Path(self.tmp_dir.name) / "legacy.sqlite3"
        conn = sqlite3.connect(str(legacy_db))
        conn.executescript("""
            CREATE TABLE tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                priority TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            INSERT INTO tickets (title, description, priority, status, created_at, updated_at)
            VALUES ('Старая заявка', 'Из базовой версии', 'medium', 'new', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z');
        """)
        conn.commit()
        conn.close()

        migrated_service = TicketService(TicketRepository(legacy_db))
        (only_ticket,) = migrated_service.list_tickets()
        self.assertEqual(only_ticket["title"], "Старая заявка")
        self.assertEqual(only_ticket["assignee"], "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
