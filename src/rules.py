# Код написан при помощи ИИ.
"""Обязательные действия выводятся из событий, независимо от таблицы задач."""

from datetime import timedelta

from common import (
    MSK, SNAPSHOT, VERSION, add_work, dt, iso, months, visible, work,
)


RETRY_GAPS = {
    "initial": [1, 2, 3, 7, 14, 30],
    "callback": [2, 4, 7, 10, 30],
    "followup": [1, 3, 7],
}
CONTACT_ACTIONS = {"first_contact", "retry", "callback", "followup"}


def _confirmation_evidence(event, event_lookup):
    """Отбросить скрытые, заменённые и несвязанные evidence."""
    event_time = dt(event["occurred_at"])
    references = []
    for event_id in dict.fromkeys(event["payload"]["evidence_event_ids"]):
        reference = event_lookup.get(event_id)
        if reference is None or dt(reference["occurred_at"]) > event_time:
            return []
        if (
            reference["occurred_at"] == event["occurred_at"]
            and reference["event_seq"] > event["event_seq"]
        ):
            return []
        if (
            reference["application_id"] != event["application_id"]
            or reference.get("trial_id") != event["trial_id"]
        ):
            return []
        references.append(reference)
    return references


def _confirmation_is_complete(event, references):
    checkpoint = event["payload"]["checkpoint"]
    checks = [
        reference for reference in references
        if reference["event_type"] == "confirmation_checked"
        and reference["payload"].get("checkpoint") == checkpoint
    ]
    calls = [
        reference for reference in references
        if reference["event_type"] == "contact_attempted"
        and reference["payload"].get("context") == checkpoint
    ]
    enough_calls = False
    if calls:
        calls.sort(key=lambda reference: reference["occurred_at"])
        first_call = dt(calls[0]["occurred_at"]).astimezone(MSK)
        hours_left = first_call.replace(hour=21, minute=0) - first_call
        required = (
            1 if checkpoint == "confirm_day"
            else min(3, 1 + int(hours_left.total_seconds() // 7200))
        )
        reached = any(
            call["payload"]["outcome"] == "reached" for call in calls
        )
        spaced = all(
            dt(later["occurred_at"]) - dt(earlier["occurred_at"])
            >= timedelta(hours=2)
            for earlier, later in zip(calls, calls[1:])
        )
        enough_calls = reached or (len(calls) >= required and spaced)
    return bool(
        checks
        and (
            checks[-1]["payload"]["response"] in ["yes", "no"] or enough_calls
        )
    )


def derive(data, as_of=SNAPSHOT):
    """Восстановить обязательства и фактическое выполнение на дату среза."""
    applications = {
        app["application_id"]: app
        for app in data["applications"] if not app.get("duplicate_of_id")
    }
    trials = {trial["trial_id"]: trial for trial in data["trial_lessons"]}
    obligations = []
    banned_households = set()
    owners = {
        application_id: app["initial_owner_id"]
        for application_id, app in applications.items()
    }
    visible_events = visible(data["events"], as_of)
    event_lookup = {event["event_id"]: event for event in visible_events}

    def add(
        event, action, due_at, context="", trial_id=None, start=None, index=0,
    ):
        application_id = event["application_id"]
        if applications[application_id]["household_id"] in banned_households:
            return
        # Один ключ обозначает конкретную обязанность от конкретного события.
        key = f"{application_id}/{event['event_id']}/{action}/{index}"
        obligations.append({
            "obligation_key": key,
            "application_id": application_id,
            "trigger_event_id": event["event_id"],
            "action_type": action,
            "context": context,
            "trial_id": trial_id,
            "required_since": event["occurred_at"],
            "start_due_at_original": iso(start),
            "due_at_original": iso(due_at),
            "due_at_current": iso(due_at),
            "owner_id": owners[application_id],
            "rule_version": VERSION,
            "satisfied_at": None,
            "started_at": None,
            "cancelled_at": None,
            "cancel_reason": None,
            "evidence_event_ids": [],
        })

    def pending(application_id, actions=None, trial_id=None):
        return [
            obligation for obligation in obligations
            if obligation["application_id"] == application_id
            and not obligation["satisfied_at"]
            and not obligation["cancelled_at"]
            and (actions is None or obligation["action_type"] in actions)
            and (trial_id is None or obligation["trial_id"] == trial_id)
        ]

    def cancel(event, actions=None, trial_id=None, reason=None):
        for obligation in pending(event["application_id"], actions, trial_id):
            obligation.update(
                cancelled_at=event["occurred_at"],
                cancel_reason=reason or event["event_type"],
            )

    def booking(event, trial_id):
        trial = trials[trial_id]
        event_time = dt(event["occurred_at"])
        lesson = dt(trial["scheduled_at"]).astimezone(MSK)
        before = (lesson - timedelta(days=1)).replace(hour=18, minute=0)
        same_day = max(
            lesson.replace(hour=9, minute=0),
            min(
                lesson.replace(hour=10, minute=0), lesson - timedelta(hours=1)
            ),
        )
        missed_checkpoint = False
        checkpoints = [("confirm_before", before), ("confirm_day", same_day)]
        for action, start in checkpoints:
            if start < event_time:
                missed_checkpoint = True
                continue
            due_at = (
                min(
                    start + timedelta(hours=4),
                    start.replace(hour=21, minute=0)
                )
                if action == "confirm_before" else start
            )
            add(event, action, due_at, action, trial_id, start, index=trial_id)
        if missed_checkpoint and event_time < lesson:
            add(
                event, "confirm_day", event_time, "immediate", trial_id,
                event_time, index="immediate-" + trial_id,
            )

    for event in visible_events:
        application_id = event["application_id"]
        if application_id not in applications:
            continue
        payload = event["payload"]
        event_time = dt(event["occurred_at"])
        event_type = event["event_type"]

        if event_type == "owner_changed":
            owners[application_id] = payload["new_owner_id"]
            for obligation in pending(application_id):
                if event_time <= dt(obligation["due_at_original"]):
                    obligation["owner_id"] = owners[application_id]
        elif event_type == "application_created":
            add(event, "first_contact", add_work(event_time, 120), "initial")
        elif (
            event_type == "contact_attempted"
            and not payload["context"].startswith("confirm")
        ):
            candidates = [
                obligation
                for obligation in pending(application_id, CONTACT_ACTIONS)
                if obligation["context"] == payload["context"]
            ]
            if candidates:
                obligation = min(
                    candidates, key=lambda row: row["required_since"]
                )
                obligation.update(
                    satisfied_at=event["occurred_at"],
                    evidence_event_ids=[event["event_id"]],
                )
            if payload["outcome"] == "no_answer":
                gaps = RETRY_GAPS[payload["context"]]
                attempt_index = payload["attempt_no"] - 1
                if attempt_index < len(gaps):
                    add(
                        event, "retry",
                        work(event_time + timedelta(days=gaps[attempt_index])),
                        payload["context"], index=attempt_index + 1,
                    )
        elif event_type == "contact_succeeded":
            # Входящий разговор также закрывает первый контакт.
            for obligation in pending(application_id, {"first_contact"}):
                obligation.update(
                    satisfied_at=event["occurred_at"],
                    evidence_event_ids=[event["event_id"]],
                )
            cancel(
                event, {"retry", "callback", "followup"},
                reason="successful_contact",
            )
        elif event_type == "callback_agreed":
            cancel(
                event, {"retry", "callback", "followup"},
                reason="new_agreement"
            )
            add(event, "callback", dt(payload["agreed_at"]), "callback")
        elif event_type == "trial_booked":
            cancel(event, {"retry", "callback", "followup"}, reason="booking")
            booking(event, event["trial_id"])
        elif event_type == "trial_rescheduled":
            cancel(
                event, trial_id=payload["old_trial_id"], reason="rescheduled"
            )
            booking(event, payload["new_trial_id"])
        elif event_type == "confirmation_checked":
            for obligation in pending(
                application_id, {payload["checkpoint"]}, event["trial_id"]
            ):
                obligation["started_at"] = event["occurred_at"]
                obligation["evidence_event_ids"].append(event["event_id"])
        elif event_type == "confirmation_processed":
            references = _confirmation_evidence(event, event_lookup)
            if _confirmation_is_complete(event, references):
                for obligation in pending(
                    application_id, {payload["checkpoint"]}, event["trial_id"]
                ):
                    obligation.update(
                        satisfied_at=event["occurred_at"],
                        evidence_event_ids=(
                            payload["evidence_event_ids"] + [event["event_id"]]
                        ),
                    )
        elif event_type == "trial_cancelled":
            cancel(event, trial_id=event["trial_id"], reason="trial_cancelled")
        elif event_type in ["trial_attended", "trial_no_show"]:
            trial = trials[event["trial_id"]]
            lesson_end = dt(trial["scheduled_end_at"])
            if event_type == "trial_attended" and trial["admin_present"]:
                due_at = (
                    lesson_end.astimezone(MSK) + timedelta(days=1)
                ).replace(hour=12, minute=0)
            else:
                anchor = (
                    event_time if event_type == "trial_no_show" else lesson_end
                )
                due_at = add_work(anchor, 120)
            add(event, "followup", due_at, "followup", event["trial_id"])
        elif event_type == "application_closed":
            cancel(event, reason="application_closed")
            no_outreach = payload["reason_code"] in [
                "wrong_number", "do_not_contact",
            ]
            if not no_outreach:
                add(event, "reactivation", months(event_time), "reactivation")
        elif event_type == "subscription_paid":
            cancel(event, reason="purchase")
        elif (
            event_type == "contact_permission_changed"
            and payload["permission"] != "allowed"
        ):
            targets = [application_id]
            if payload["scope"] == "household":
                household_id = applications[application_id]["household_id"]
                banned_households.add(household_id)
                targets = [
                    target for target, app in applications.items()
                    if app["household_id"] == household_id
                ]
            for target in targets:
                cancel(
                    dict(event, application_id=target),
                    reason=payload["permission"],
                )

    for obligation in obligations:
        due_at = dt(obligation["due_at_original"])
        cancelled_at = dt(obligation["cancelled_at"])
        completed_at = dt(obligation["satisfied_at"])
        obligation["eligible_sla"] = due_at <= as_of and not (
            cancelled_at and cancelled_at <= due_at
        )
        obligation["on_time"] = bool(
            completed_at and completed_at <= due_at
            and (
                not obligation["start_due_at_original"]
                or obligation["started_at"]
                and dt(obligation["started_at"])
                <= dt(obligation["start_due_at_original"])
            )
        )
        obligation["active"] = not completed_at and not cancelled_at
        obligation["overdue"] = obligation["active"] and due_at < as_of
    return obligations


def control(data, as_of=SNAPSHOT):
    """Сопоставить ожидаемые действия с подходящими задачами на дату среза."""
    obligations = derive(data, as_of)
    tasks = data["tasks"]
    changes = visible(data["events"], as_of)

    def valid_due(task, obligation):
        if dt(task["due_at_original"]) != dt(obligation["due_at_original"]):
            return False
        if dt(task["due_at_current"]) == dt(obligation["due_at_current"]):
            return True
        return any(
            event["event_type"] == "task_rescheduled"
            and event.get("task_id") == task["task_id"]
            and event["payload"].get("new_due_at") == task["due_at_current"]
            and event["payload"].get("reason")
            for event in changes
        )

    for obligation in obligations:
        candidates = [
            task for task in tasks
            if task["obligation_key"] == obligation["obligation_key"]
            and dt(task["created_at"]) <= as_of
        ]
        valid = [
            task for task in candidates
            if task["application_id"] == obligation["application_id"]
            and task["action_type"] == obligation["action_type"]
            and task["trial_id"] == obligation["trial_id"]
            and task["rule_version"] == obligation["rule_version"]
            and task["owner_id"]
            and valid_due(task, obligation)
        ]
        open_tasks = [
            task for task in valid
            if not (task["completed_at"] and dt(task["completed_at"]) <= as_of)
            and not (
                task["cancelled_at"] and dt(task["cancelled_at"]) <= as_of
            )
        ]
        obligation["missing"] = bool(obligation["active"] and not open_tasks)
        obligation["false_completion"] = bool(
            obligation["active"]
            and any(
                task["completed_at"] and dt(task["completed_at"]) <= as_of
                for task in candidates
            )
        )
        obligation["wrong_task"] = bool(
            obligation["active"] and candidates and not valid
        )
        obligation["task_id"] = (
            open_tasks[0]["task_id"] if open_tasks else None
        )
    return obligations
