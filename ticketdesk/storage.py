"""Изолированный слой доступа к SQLite (SQL-параметры, транзакции, FK, миграции)."""

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class TicketRepository:
    def __init__(self, database_path):
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(str(self.database_path), timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _initialize(self):
        with self._connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS tickets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    priority TEXT NOT NULL,
                    status TEXT NOT NULL,
                    assignee TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ticket_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ticket_id INTEGER NOT NULL,
                    previous_status TEXT NOT NULL,
                    new_status TEXT NOT NULL,
                    changed_at TEXT NOT NULL,
                    FOREIGN KEY (ticket_id) REFERENCES tickets(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS ix_tickets_status ON tickets(status);
                CREATE INDEX IF NOT EXISTS ix_tickets_priority ON tickets(priority);
                CREATE INDEX IF NOT EXISTS ix_history_ticket ON ticket_history(ticket_id);
            """)
            columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(tickets)").fetchall()
            }
            if "assignee" not in columns:
                conn.execute(
                    "ALTER TABLE tickets ADD COLUMN assignee TEXT NOT NULL DEFAULT ''"
                )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS ix_tickets_assignee ON tickets(assignee)"
            )

    def get(self, ticket_id):
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
            return dict(row) if row else None

    def list_tickets(self, status=None, priority=None, query=None, assignee=None):
        sql = "SELECT * FROM tickets WHERE 1 = 1"
        params = []
        if status:
            sql += " AND status = ?"
            params.append(status)
        if priority:
            sql += " AND priority = ?"
            params.append(priority)
        if assignee:
            sql += " AND assignee = ?"
            params.append(assignee)
        sql += " ORDER BY created_at DESC, id DESC"
        with self._connect() as conn:
            tickets = [dict(row) for row in conn.execute(sql, params)]
        if query:
            needle = query.casefold()
            tickets = [
                ticket for ticket in tickets
                if needle in ticket["title"].casefold()
                or needle in ticket["description"].casefold()
            ]
        return tickets

    def create(self, title, description, priority, assignee=""):
        now = utc_now()
        with self._connect() as conn:
            cursor = conn.execute("""
                INSERT INTO tickets (title, description, priority, status, assignee, created_at, updated_at)
                VALUES (?, ?, ?, 'new', ?, ?, ?)
            """, (title, description, priority, assignee, now, now))
            ticket_id = cursor.lastrowid
        return self.get(ticket_id)

    def update(self, ticket_id, fields):
        allowed_columns = {"title", "description", "priority", "assignee"}
        if not fields or not set(fields).issubset(allowed_columns):
            raise ValueError("Неподдерживаемый набор полей обновления")
        columns = list(fields.keys())
        assignments = ", ".join(f"{column} = ?" for column in columns)
        values = [fields[column] for column in columns] + [utc_now(), ticket_id]
        with self._connect() as conn:
            cursor = conn.execute(
                f"UPDATE tickets SET {assignments}, updated_at = ? WHERE id = ?", values
            )
            if cursor.rowcount != 1:
                return None
        return self.get(ticket_id)

    def change_status(self, ticket_id, new_status):
        with self._connect() as conn:
            old = conn.execute("SELECT status FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
            if old is None:
                return None
            previous_status = old["status"]
            now = utc_now()
            conn.execute(
                "UPDATE tickets SET status = ?, updated_at = ? WHERE id = ?",
                (new_status, now, ticket_id),
            )
            conn.execute("""
                INSERT INTO ticket_history (ticket_id, previous_status, new_status, changed_at)
                VALUES (?, ?, ?, ?)
            """, (ticket_id, previous_status, new_status, now))
        return self.get(ticket_id)

    def history(self, ticket_id):
        with self._connect() as conn:
            return [dict(row) for row in conn.execute("""
                SELECT id, ticket_id, previous_status, new_status, changed_at
                FROM ticket_history WHERE ticket_id = ? ORDER BY id DESC
            """, (ticket_id,))]

    def delete(self, ticket_id):
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM tickets WHERE id = ?", (ticket_id,))
            return cursor.rowcount == 1

    def report(self):
        with self._connect() as conn:
            (total,) = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()
            status_rows = conn.execute(
                "SELECT status, COUNT(*) AS amount FROM tickets GROUP BY status"
            ).fetchall()
            priority_rows = conn.execute(
                "SELECT priority, COUNT(*) AS amount FROM tickets GROUP BY priority"
            ).fetchall()
        stats = {row["status"]: row["amount"] for row in status_rows}
        priorities = {row["priority"]: row["amount"] for row in priority_rows}
        return {
            "total": total,
            "by_status": {name: stats.get(name, 0) for name in ("new", "in_progress", "done", "cancelled")},
            "by_priority": {name: priorities.get(name, 0) for name in ("low", "medium", "high")},
        }