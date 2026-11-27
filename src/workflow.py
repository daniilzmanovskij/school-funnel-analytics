# Код написан при помощи ИИ.
"""Сохранение одной демонстрационной карточки с проверкой следующей задачи."""

import json
import sqlite3
from datetime import datetime, timedelta

from common import MSK, SNAPSHOT, dt, iso, months, work


OUTCOMES = {
    "no_answer": "retry",
    "thinking": "callback",
    "booked": "confirm_day",
    "refused": "reactivation",
    "do_not_contact": None,
    "paid": None,
}


class WorkflowError(Exception):
    """Ошибка формы, которую можно показать сотруднику без traceback."""

    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def connect(path):
    database = sqlite3.connect(path)
    database.execute(
        "CREATE TABLE IF NOT EXISTS card "
        "(id INTEGER PRIMARY KEY, version INTEGER, body TEXT)"
    )
    database.execute(
        "CREATE TABLE IF NOT EXISTS request_cache "
        "(key TEXT PRIMARY KEY, response TEXT, request_body TEXT)"
    )
    columns = {
        row[1] for row in database.execute("PRAGMA table_info(request_cache)")
    }
    if "request_body" not in columns:
        database.execute(
            "ALTER TABLE request_cache ADD COLUMN request_body TEXT"
        )

    initial = {
        "application_id": "DEMO-001",
        "version": 1,
        "outcome": "open",
        "contact_permission": "allowed",
        "tasks": [
            {"id": "current", "action_type": "first_contact", "status": "open"}
        ],
    }
    database.execute(
        "INSERT OR IGNORE INTO card VALUES (1, 1, ?)",
        (json.dumps(initial),),
    )
    database.commit()
    return database


def state(database):
    row = database.execute("SELECT body FROM card WHERE id = 1").fetchone()
    return json.loads(row[0])


def _cached_result(database, request_id, request_body):
    cached = database.execute(
        "SELECT response, request_body FROM request_cache WHERE key = ?",
        (request_id,),
    ).fetchone()
    if cached is None:
        return None
    if cached[1] != request_body:
        raise WorkflowError(
            "Этот ключ сохранения уже использован для другого запроса. "
            "Обновите карточку и создайте новый запрос.",
            409,
        )
    return json.loads(cached[0])


def _aware_datetime(value, message):
    try:
        parsed = dt(value)
        if not isinstance(parsed, datetime) or parsed.utcoffset() is None:
            raise ValueError("Expected datetime with timezone")
        return parsed
    except (TypeError, ValueError, AttributeError) as error:
        raise WorkflowError(message) from error


def save(database, body, now=SNAPSHOT, simulate_failure=False):
    """Проверить запрос и сохранить результат с задачей одной транзакцией."""
    request_id = body.get("request_id")
    if not request_id:
        raise WorkflowError("Не указан ключ сохранения.")

    request_body = json.dumps(body, sort_keys=True, ensure_ascii=False)
    cached = _cached_result(database, request_id, request_body)
    if cached is not None:
        return cached

    current = state(database)
    if body.get("version") != current["version"]:
        raise WorkflowError(
            "Карточка изменилась. Обновите её и проверьте действия.", 409
        )

    outcome = body.get("outcome")
    if outcome not in OUTCOMES:
        raise WorkflowError("Выберите результат контакта.")
    if (
        current["contact_permission"] == "do_not_contact"
        and outcome != "do_not_contact"
    ):
        raise WorkflowError(
            "Контакты запрещены. Этот экран не снимает запрет."
        )

    required_action = OUTCOMES[outcome]
    next_task = body.get("next_task")
    trial_id = body.get("trial_id")
    if required_action:
        if not next_task:
            raise WorkflowError(
                "Нельзя закрыть контакт: нужна следующая задача."
            )
        if next_task.get("action_type") != required_action:
            raise WorkflowError(
                "Вид следующей задачи не соответствует результату."
            )
        if not next_task.get("owner_id"):
            raise WorkflowError("Назначьте ответственного.")

        due_at = _aware_datetime(
            next_task.get("due_at"),
            "Укажите корректную дату со смещением часового пояса.",
        ).astimezone(MSK)
        if due_at < now or not 9 <= due_at.hour < 21:
            raise WorkflowError(
                "Дата должна быть в будущем, в рабочем окне 09:00-21:00."
            )

        original_due = due_at
        if outcome == "no_answer":
            original_due = work(now + timedelta(days=1))
        elif outcome == "refused":
            original_due = months(now)

        if outcome == "refused" and due_at != original_due:
            raise WorkflowError(
                "Для обычного отказа назначьте возврат "
                "через 6 календарных месяцев."
            )
        if due_at > original_due and not body.get("change_reason"):
            raise WorkflowError(
                "Для изменения срока требуется причина; "
                "исходный SLA сохранится."
            )

        if outcome == "booked":
            lesson_at = _aware_datetime(
                body.get("scheduled_at"),
                "Укажите корректную дату занятия с часовым поясом.",
            )
            if not trial_id or next_task.get("trial_id") != trial_id:
                raise WorkflowError(
                    "Подтверждение должно относиться к текущей версии записи."
                )
            if due_at >= lesson_at:
                raise WorkflowError(
                    "Подтверждение должно быть раньше занятия."
                )

        next_task = dict(
            next_task,
            status="open",
            due_at_original=iso(original_due),
            due_at_current=iso(due_at),
        )
    elif next_task:
        raise WorkflowError("Для этого результата задача связи не нужна.")

    if outcome == "paid" and body.get("payment_confirmed") is not True:
        raise WorkflowError("Покупка требует подтверждённой оплаты.")

    result = dict(
        current,
        version=current["version"] + 1,
        outcome=outcome,
        contact_permission=(
            "do_not_contact"
            if outcome == "do_not_contact"
            else current["contact_permission"]
        ),
        tasks=[next_task] if next_task else [],
        last_request_id=request_id,
    )
    try:
        database.execute("BEGIN IMMEDIATE")
        # Повтор мог завершиться в другом соединении после первой проверки.
        cached = _cached_result(database, request_id, request_body)
        if cached is not None:
            database.rollback()
            return cached

        changed = database.execute(
            "UPDATE card SET version = ?, body = ? "
            "WHERE id = 1 AND version = ?",
            (result["version"], json.dumps(result), current["version"]),
        ).rowcount
        if changed != 1:
            raise WorkflowError("Конфликт версии. Обновите карточку.", 409)
        if simulate_failure:
            raise RuntimeError("injected persistence failure")

        database.execute(
            "INSERT INTO request_cache (key, response, request_body) "
            "VALUES (?, ?, ?)",
            (request_id, json.dumps(result), request_body),
        )
        database.commit()
    except Exception:
        database.rollback()
        raise
    return result
