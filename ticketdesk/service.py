"""Бизнес-правила. Методы легко проверяются unit-тестами без HTTP."""


class ValidationError(ValueError):
    pass


class TicketNotFound(LookupError):
    pass


class TicketService:
    STATUSES = {"new", "in_progress", "done", "cancelled"}
    PRIORITIES = {"low", "medium", "high"}
    TRANSITIONS = {
        "new": {"in_progress", "cancelled"},
        "in_progress": {"done", "cancelled"},
        "done": set(),
        "cancelled": set(),
    }

    def __init__(self, repository):
        self.repository = repository

    @staticmethod
    def _require_object(value):
        if not isinstance(value, dict):
            raise ValidationError("Ожидается JSON-объект")

    @staticmethod
    def _validate_title(value):
        if not isinstance(value, str):
            raise ValidationError("Название должно быть строкой")
        title = value.strip()
        if not 3 <= len(title) <= 100:
            raise ValidationError("Название: от 3 до 100 символов без крайних пробелов")
        return title

    @staticmethod
    def _validate_description(value):
        if not isinstance(value, str) or len(value) > 500:
            raise ValidationError("Описание должно быть строкой до 500 символов")
        return value.strip()

    @staticmethod
    def _validate_assignee(value):
        if value is None:
            return ""
        if not isinstance(value, str):
            raise ValidationError("Исполнитель должен быть строкой")
        cleaned = value.strip()
        if len(cleaned) > 80:
            raise ValidationError("Исполнитель: не более 80 символов без крайних пробелов")
        return cleaned

    @classmethod
    def _validate_priority(cls, value):
        if not isinstance(value, str) or value not in cls.PRIORITIES:
            raise ValidationError("Приоритет: low, medium или high")
        return value

    @classmethod
    def _validate_status(cls, value):
        if not isinstance(value, str) or value not in cls.STATUSES:
            raise ValidationError("Неизвестный статус заявки")
        return value

    def _existing(self, ticket_id):
        ticket = self.repository.get(ticket_id)
        if ticket is None:
            raise TicketNotFound(f"Заявка №{ticket_id} не найдена")
        return ticket

    def list_tickets(self, status=None, priority=None, query=None, assignee=None):
        if status:
            self._validate_status(status)
        if priority:
            self._validate_priority(priority)
        if query is not None and (not isinstance(query, str) or len(query) > 200):
            raise ValidationError("Поисковая строка не должна превышать 200 символов")
        clean_assignee = None
        if assignee is not None:
            clean_assignee = self._validate_assignee(assignee) or None
        return self.repository.list_tickets(status, priority, query, clean_assignee)

    def get_ticket(self, ticket_id):
        return self._existing(ticket_id)

    def create_ticket(self, payload):
        self._require_object(payload)
        unknown = set(payload) - {"title", "description", "priority", "assignee"}
        if unknown:
            raise ValidationError("Неизвестные поля: " + ", ".join(sorted(unknown)))
        title = self._validate_title(payload.get("title"))
        description = self._validate_description(payload.get("description", ""))
        priority = self._validate_priority(payload.get("priority", "medium"))
        assignee = self._validate_assignee(payload.get("assignee", ""))
        return self.repository.create(title, description, priority, assignee)

    def update_ticket(self, ticket_id, payload):
        self._require_object(payload)
        self._existing(ticket_id)
        unknown = set(payload) - {"title", "description", "priority", "assignee"}
        if unknown:
            raise ValidationError("Неизвестные поля: " + ", ".join(sorted(unknown)))
        if not payload:
            raise ValidationError("Необходимо указать хотя бы одно поле")
        changes = {}
        if "title" in payload:
            changes["title"] = self._validate_title(payload["title"])
        if "description" in payload:
            changes["description"] = self._validate_description(payload["description"])
        if "priority" in payload:
            changes["priority"] = self._validate_priority(payload["priority"])
        if "assignee" in payload:
            changes["assignee"] = self._validate_assignee(payload["assignee"])
        return self.repository.update(ticket_id, changes)

    def change_ticket_status(self, ticket_id, new_status):
        self._validate_status(new_status)
        ticket = self._existing(ticket_id)
        current_status = ticket["status"]
        if new_status not in self.TRANSITIONS[current_status]:
            raise ValidationError(
                f"Переход {current_status} → {new_status} не допускается"
            )
        return self.repository.change_status(ticket_id, new_status)

    def ticket_history(self, ticket_id):
        self._existing(ticket_id)
        return self.repository.history(ticket_id)

    def delete_ticket(self, ticket_id):
        self._existing(ticket_id)
        return self.repository.delete(ticket_id)

    def report(self):
        return self.repository.report()
