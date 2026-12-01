"""Точка входа: python app.py --port 8765 --seed-demo"""

import argparse
from pathlib import Path

from ticketdesk.server import make_server
from ticketdesk.service import TicketService
from ticketdesk.storage import TicketRepository

ROOT = Path(__file__).resolve().parent
VERSION = "Учебная версия"


def seed_demo(service):
    if service.report()["total"]:
        return
    items = [
        ("Не работает принтер", "В кабинете 205 принтер не печатает", "high", "in_progress"),
        ("Настроить почту", "Новый сотрудник: создать почтовый профиль", "medium", "new"),
        ("Сбросить пароль", "Учетная запись учебного портала", "low", "done"),
        ("Проверить Wi-Fi", "Нестабильное подключение в библиотеке", "high", "new"),
        ("Установить редактор", "Установить среду разработки", "medium", "cancelled"),
    ]
    for title, description, priority, state in items:
        ticket = service.create_ticket({"title": title, "description": description, "priority": priority})
        if state == "in_progress":
            service.change_ticket_status(ticket["id"], "in_progress")
        elif state == "done":
            service.change_ticket_status(ticket["id"], "in_progress")
            service.change_ticket_status(ticket["id"], "done")
        elif state == "cancelled":
            service.change_ticket_status(ticket["id"], "cancelled")


def main():
    parser = argparse.ArgumentParser(description="TicketDesk — учебная система заявок")
    parser.add_argument("--host", default="127.0.0.1", help="Интерфейс (по умолчанию localhost)")
    parser.add_argument("--port", type=int, default=8765, help="HTTP-порт (по умолчанию 8765)")
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "tickets.sqlite3", help="Путь к SQLite")
    parser.add_argument("--seed-demo", action="store_true", help="Создать демонстрационные заявки при пустой БД")
    args = parser.parse_args()
    service = TicketService(TicketRepository(args.db))
    if args.seed_demo:
        seed_demo(service)
    server = make_server(service, ROOT / "static", args.host, args.port, VERSION)
    url = f"http://{args.host}:{server.server_address[1]}"
    print(f"TicketDesk: {VERSION}\nОткройте {url}\nДля остановки нажмите Ctrl+C", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nРабота завершена")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
