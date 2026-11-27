# Код написан при помощи ИИ.
"""Воронка, время контакта, сегменты и показатели контроля на pandas."""

import json
from datetime import timedelta

import pandas as pd

from common import (
    MSK, ROOT, SEED, SNAPSHOT, VERSION, dt, dump, iso, read, visible,
)
from rules import control


FUNNEL_COLUMNS = [
    "application_id", "source", "employee", "week", "created_at",
    "n0", "n1", "n2", "n3", "n4",
    "first_attempt_minutes", "first_contact_minutes",
]
CONTROL_FLAGS = [
    "eligible_sla", "on_time", "active", "missing", "overdue",
    "false_completion", "wrong_task",
]
SLA_ACTIONS = {
    "first": ["first_contact"],
    "repeat": ["retry", "callback"],
    "confirmation": ["confirm_before", "confirm_day"],
    "followup": ["followup"],
}


def _next_stage(events, event_type, previous):
    if previous is None:
        return None
    return next(
        (
            event for event in events
            if event["event_type"] == event_type
            and event["occurred_at"] >= previous["occurred_at"]
        ),
        None,
    )


def _attributed_payment(events, attendance, payments, as_of):
    """Покупка в пределах 14 дней от посещения, без известного возврата."""
    if attendance is None:
        return None
    attended_at = dt(attendance["occurred_at"])
    for event in events:
        if event["event_type"] != "subscription_paid":
            continue
        delay = dt(event["occurred_at"]) - attended_at
        if not timedelta(0) <= delay <= timedelta(days=14):
            continue
        payment = payments[event["payment_id"]]
        reversed_at = dt(payment["reversed_at"])
        if (
            payment["amount"] > 0
            and payment["product_code"] == "subscription"
            and not (reversed_at and reversed_at <= as_of)
        ):
            return event
    return None


def funnel_rows(data, as_of=SNAPSHOT):
    """Одна строка на основную заявку с полными 30 днями наблюдения."""
    visible_events = visible(data["events"], as_of)
    payments = {payment["payment_id"]: payment for payment in data["payments"]}
    rows = []
    for application in data["applications"]:
        if application["duplicate_of_id"] or application["is_test"]:
            continue
        created_at = dt(application["created_at"])
        horizon = created_at + timedelta(days=30)
        if horizon > as_of:
            continue

        events = [
            event for event in visible_events
            if event["application_id"] == application["application_id"]
            and created_at <= dt(event["occurred_at"]) <= horizon
        ]
        contact = next(
            (
                event for event in events
                if event["event_type"] == "contact_succeeded"
            ),
            None,
        )
        booking = _next_stage(events, "trial_booked", contact)
        attendance = _next_stage(events, "trial_attended", booking)
        payment = _attributed_payment(events, attendance, payments, as_of)
        attempt = next(
            (
                event for event in events
                if event["event_type"] == "contact_attempted"
                and event["payload"]["context"] == "initial"
            ),
            None,
        )
        rows.append({
            "application_id": application["application_id"],
            "source": application["source"],
            "employee": application["initial_owner_id"],
            "week": created_at.astimezone(MSK).strftime("%G-W%V"),
            "created_at": application["created_at"],
            "n0": 1,
            "n1": int(bool(contact)),
            "n2": int(bool(booking)),
            "n3": int(bool(attendance)),
            "n4": int(bool(payment)),
            "first_attempt_minutes": (
                (dt(attempt["occurred_at"]) - created_at).total_seconds() / 60
                if attempt else None
            ),
            "first_contact_minutes": (
                (dt(contact["occurred_at"]) - created_at).total_seconds() / 60
                if contact else None
            ),
        })
    return rows


def _number_or_none(value):
    return None if pd.isna(value) else float(value)


def analyze(data, as_of=SNAPSHOT):
    rows = funnel_rows(data, as_of)
    funnel = pd.DataFrame(rows, columns=FUNNEL_COLUMNS)
    funnel["created_at"] = pd.to_datetime(funnel["created_at"], utc=True)

    # Контроль опирается на Python-правила, а не на независимый расчёт SQL.
    obligations = control(data, as_of)
    columns = (
        list(obligations[0]) if obligations
        else ["application_id", "action_type", *CONTROL_FLAGS]
    )
    actions = pd.DataFrame(obligations, columns=columns)
    for column in CONTROL_FLAGS:
        actions[column] = actions[column].astype(bool)

    stages = [int(funnel[f"n{index}"].sum()) for index in range(5)]
    rates = [None] + [
        stages[index] / stages[index - 1] if stages[index - 1] else None
        for index in range(1, 5)
    ]
    segments = {}
    for dimension in ["source", "employee", "week"]:
        grouped = funnel.groupby(dimension, dropna=False).agg(
            applications=("n0", "sum"),
            contacts=("n1", "sum"),
            bookings=("n2", "sum"),
            attended=("n3", "sum"),
            purchases=("n4", "sum"),
            median_first_attempt=("first_attempt_minutes", "median"),
        ).reset_index()
        grouped["conversion"] = grouped["purchases"] / grouped["applications"]
        segments[dimension] = json.loads(grouped.to_json(orient="records"))

    sla = {}
    for name, action_types in SLA_ACTIONS.items():
        eligible = actions[
            actions["action_type"].isin(action_types) & actions["eligible_sla"]
        ]
        sla[name] = {
            "eligible": len(eligible),
            "on_time": int(eligible["on_time"].sum()),
            "rate": (
                float(eligible["on_time"].mean()) if len(eligible) else None
            ),
        }
    active = actions[actions["active"]]
    exceptions = actions[
        actions["missing"] | actions["overdue"]
        | actions["false_completion"] | actions["wrong_task"]
    ]
    canonical_count = sum(
        not application["duplicate_of_id"]
        for application in data["applications"]
    )
    metrics = {
        "data_kind": "SYNTHETIC",
        "snapshot": iso(as_of),
        "seed": SEED,
        "rule_version": VERSION,
        "canonical_applications": canonical_count,
        "mature_applications": len(funnel),
        "preliminary_applications": canonical_count - len(funnel),
        "stages": stages,
        "step_rates": rates,
        "overall_conversion": stages[4] / stages[0] if stages[0] else None,
        "first_attempt_median": _number_or_none(
            funnel["first_attempt_minutes"].median()
        ),
        "first_attempt_p90": _number_or_none(
            funnel["first_attempt_minutes"].quantile(0.9)
        ),
        "first_contact_median": _number_or_none(
            funnel["first_contact_minutes"].median()
        ),
        "without_attempt": int(funnel["first_attempt_minutes"].isna().sum()),
        "sla": sla,
        "active_obligations": len(active),
        "missing_obligations": int(actions["missing"].sum()),
        "overdue_obligations": int(actions["overdue"].sum()),
        "missing_applications": int(
            actions[actions["missing"]]["application_id"].nunique()
        ),
        "active_applications": int(active["application_id"].nunique()),
        "exceptions": len(exceptions),
        "segments": segments,
    }
    dump(ROOT / "reports/metrics.json", metrics)
    dump(ROOT / "reports/funnel_rows.json", rows)
    dump(ROOT / "reports/obligations.json", obligations)
    dump(
        ROOT / "reports/exceptions.json",
        json.loads(exceptions.to_json(orient="records")),
    )
    for dimension, records in segments.items():
        pd.DataFrame(records).to_csv(
            ROOT / f"reports/segment_{dimension}.csv",
            index=False,
            encoding="utf-8-sig",
        )
    return metrics


if __name__ == "__main__":
    print(json.dumps(
        analyze(read(ROOT / "data/clean/dataset.json")),
        ensure_ascii=False,
        indent=2,
    ))
