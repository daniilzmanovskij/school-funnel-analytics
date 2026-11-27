# Код написан при помощи ИИ.
"""Проверки учебной модели; четыре SQL-сверки включаются отдельно."""

import copy
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import sys
import unittest
from datetime import datetime, timedelta, timezone
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from analyze import funnel_rows
from common import MSK, ROOT, SNAPSHOT, add_work, dt, dump, iso, months, read
from daily_report import build
from database import query
from rules import control, derive
from workflow import WorkflowError, connect, save, state


requires_postgres = unittest.skipUnless(
    os.environ.get("RUN_SQL_TESTS") == "1",
    "Set RUN_SQL_TESTS=1 and configure PostgreSQL",
)


@contextmanager
def temporary_directory():
    runtime = ROOT / ".runtime"
    runtime.mkdir(exist_ok=True)
    directory = runtime / ("test-" + uuid4().hex)
    directory.mkdir()
    try:
        yield directory
    finally:
        assert directory.resolve().parent == runtime.resolve()
        for file in directory.iterdir():
            file.unlink()
        directory.rmdir()


def make_event(event_id, event_type, at, application_id="a", payload=None,
               trial_id=None, sequence=100):
    return {
        "event_id": event_id,
        "application_id": application_id,
        "event_type": event_type,
        "occurred_at": iso(at),
        "recorded_at": iso(at),
        "event_seq": sequence,
        "payload": payload or {},
        "trial_id": trial_id,
        "payment_id": None,
    }


class ProjectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = read(ROOT / "data/clean/dataset.json")
        cls.metrics = read(ROOT / "reports/metrics.json")

    def fixture(self, visit_day=3, pay_day=7):
        start = datetime(2026, 9, 1, 10, tzinfo=MSK)
        application = {
            "application_id": "a",
            "household_id": "h",
            "child_id": "c",
            "direction_code": "football",
            "created_at": iso(start),
            "source": "test_source",
            "initial_owner_id": "E01",
            "duplicate_of_id": None,
            "is_test": False,
            "contact_permission": "allowed",
        }
        events = []
        timeline = [
            ("application_created", 0, None),
            ("contact_succeeded", 0.01, None),
            ("trial_booked", 0.02, "t"),
            ("trial_attended", visit_day, "t"),
            ("subscription_paid", pay_day, None),
        ]
        for sequence, (event_type, days, trial_id) in enumerate(timeline):
            event = make_event(
                str(sequence), event_type, start + timedelta(days=days),
                trial_id=trial_id, sequence=sequence,
            )
            if event_type == "subscription_paid":
                event["payment_id"] = "p"
            events.append(event)
        return {
            "applications": [application],
            "events": events,
            "trial_lessons": [{
                "trial_id": "t",
                "application_id": "a",
                "scheduled_at": iso(start + timedelta(days=visit_day)),
                "scheduled_end_at": iso(
                    start + timedelta(days=visit_day, hours=1)
                ),
                "admin_present": True,
            }],
            "payments": [{
                "payment_id": "p", "amount": 6000,
                "product_code": "subscription", "reversed_at": None,
            }],
            "tasks": [],
        }

    def test_calendar_night(self):
        self.assertEqual(
            add_work(datetime(2026, 1, 1, 20, tzinfo=MSK), 120),
            datetime(2026, 1, 2, 10, tzinfo=MSK),
        )

    def test_six_calendar_months(self):
        self.assertEqual(
            months(datetime(2026, 8, 31, 12, tzinfo=MSK)),
            datetime(2027, 2, 28, 12, tzinfo=MSK),
        )

    def test_siblings_are_distinct(self):
        first, second = self.data["applications"][:2]
        self.assertEqual(first["household_id"], second["household_id"])
        self.assertNotEqual(first["child_id"], second["child_id"])

    def test_duplicate_count(self):
        count = sum(
            bool(app["duplicate_of_id"]) for app in self.data["applications"]
        )
        self.assertEqual(count, 3)

    def test_quality_truth(self):
        detected = {
            (row["kind"], row["id"])
            for row in read(ROOT / "reports/data_quality.json")
        }
        expected = {
            (row["kind"], row["id"])
            for row in read(ROOT / "data/defect_truth.json") if "id" in row
        }
        self.assertEqual(detected, expected)

    def test_operational_truth(self):
        actual = {row["obligation_key"]: row for row in control(self.data)}
        for defect in read(ROOT / "data/defect_truth.json"):
            if "obligation_key" in defect:
                flag = (
                    "missing" if defect["kind"] == "missing_task"
                    else defect["kind"]
                )
                self.assertTrue(actual[defect["obligation_key"]][flag])

    def test_missing_independent_of_tasks(self):
        data = copy.deepcopy(self.data)
        data["tasks"] = []
        obligations = control(data)
        self.assertTrue(all(
            row["missing"] for row in obligations if row["active"]
        ))

    def test_reactivation_not_covering_first_contact(self):
        self.assertTrue(any(
            row["wrong_task"] and row["missing"]
            and row["action_type"] == "first_contact"
            for row in control(self.data)
        ))

    def test_unlogged_date_change_not_valid(self):
        data = copy.deepcopy(self.data)
        task = next(
            row for row in data["tasks"]
            if row["status"] == "open"
            and row["action_type"] == "first_contact"
        )
        task["due_at_current"] = iso(months(dt(task["due_at_original"])))
        obligation = next(
            row for row in control(data)
            if row["obligation_key"] == task["obligation_key"]
        )
        self.assertTrue(obligation["missing"])

    def test_exact_14_days(self):
        self.assertEqual(funnel_rows(self.fixture(3, 17))[0]["n4"], 1)

    def test_after_14_days(self):
        self.assertEqual(funnel_rows(self.fixture(3, 17.001))[0]["n4"], 0)

    def test_exact_30_days(self):
        self.assertEqual(funnel_rows(self.fixture(16, 30))[0]["n4"], 1)

    def test_after_30_days(self):
        self.assertEqual(funnel_rows(self.fixture(17, 31))[0]["n4"], 0)

    def test_no_fake_contact(self):
        data = self.fixture()
        data["events"] = [
            event for event in data["events"]
            if event["event_type"] != "contact_succeeded"
        ]
        self.assertEqual(funnel_rows(data)[0]["n4"], 0)

    def test_refund_excluded(self):
        data = self.fixture()
        data["payments"][0]["reversed_at"] = iso(SNAPSHOT - timedelta(days=1))
        self.assertEqual(funnel_rows(data)[0]["n4"], 0)

    def test_future_refund_not_leaked(self):
        data = self.fixture()
        data["payments"][0]["reversed_at"] = iso(SNAPSHOT + timedelta(days=1))
        self.assertEqual(funnel_rows(data)[0]["n4"], 1)

    def test_late_record_not_visible(self):
        data = self.fixture()
        data["events"][-1]["recorded_at"] = iso(SNAPSHOT + timedelta(days=1))
        self.assertEqual(funnel_rows(data)[0]["n4"], 0)

    def test_immature_excluded(self):
        self.assertEqual(
            funnel_rows(self.fixture(), datetime(2026, 9, 20, tzinfo=MSK)), []
        )

    def test_early_cancel_excluded_sla(self):
        self.assertTrue(any(
            row["cancelled_at"] and not row["eligible_sla"]
            for row in derive(self.data)
        ))

    def test_late_cancel_retains_sla(self):
        data = self.fixture()
        created = data["events"][0]
        data["events"] = [created, make_event(
            "close", "application_closed",
            dt(created["occurred_at"]) + timedelta(days=1),
            payload={"reason_code": "not_now"},
        )]
        first_contact = derive(data)[0]
        self.assertTrue(first_contact["eligible_sla"])
        self.assertFalse(first_contact["on_time"])

    @requires_postgres
    def test_sql_funnel_parity(self):
        rows = query("""
            SELECT * FROM v_funnel_totals
            ORDER BY CASE stage
                WHEN 'Заявки' THEN 0 WHEN 'Контакт' THEN 1
                WHEN 'Запись' THEN 2 WHEN 'Посещение' THEN 3 ELSE 4
            END
        """)
        self.assertEqual(
            [row["count"] for row in rows], self.metrics["stages"]
        )

    @requires_postgres
    def test_sql_row_parity(self):
        def stages_by_application(rows):
            return {
                row["application_id"]: [row[f"n{index}"] for index in range(5)]
                for row in rows
            }

        self.assertEqual(
            stages_by_application(funnel_rows(self.data)),
            stages_by_application(query("SELECT * FROM v_funnel")),
        )

    @requires_postgres
    def test_sql_exception_parity(self):
        # Это сверка сопоставления задач с общей Python-витриной обязательств.
        python_flags = {
            row["obligation_key"]: (row["missing"], row["overdue"])
            for row in control(self.data)
        }
        sql_flags = {
            row["obligation_key"]: (row["missing"], row["overdue"])
            for row in query("SELECT * FROM v_control")
        }
        self.assertEqual(python_flags, sql_flags)

    @requires_postgres
    def test_sql_median_parity(self):
        rows = query("""
            SELECT percentile_cont(0.5)
                WITHIN GROUP (ORDER BY first_attempt_minutes) AS median
            FROM v_funnel
        """)
        self.assertAlmostEqual(
            rows[0]["median"], self.metrics["first_attempt_median"]
        )

    def test_alert_idempotence(self):
        with temporary_directory() as directory:
            path = Path(build(destination=directory)["path"])
            original = path.read_bytes()
            repeated = build(
                as_of=SNAPSHOT.astimezone(timezone.utc), destination=directory
            )
            self.assertEqual(str(path), repeated["path"])
            self.assertEqual(original, path.read_bytes())

    def test_household_ban_blocks_later_obligations(self):
        data = self.fixture()
        created = data["events"][0]
        start = dt(created["occurred_at"])
        later = start + timedelta(days=1)
        second_child = dict(
            data["applications"][0], application_id="b", child_id="c2",
            created_at=iso(later),
        )
        other_family = dict(
            second_child, application_id="other", household_id="h2"
        )
        data["applications"].extend([second_child, other_family])
        ban = make_event(
            "ban", "contact_permission_changed", start + timedelta(hours=1),
            payload={"permission": "do_not_contact", "scope": "household"},
        )
        data["trial_lessons"].append(dict(
            data["trial_lessons"][0], trial_id="t2", application_id="b",
        ))
        data["events"] = [
            created, ban,
            make_event("new", "application_created", later, "b"),
            make_event("other", "application_created", later, "other"),
            make_event(
                "retry", "contact_attempted", later, sequence=101,
                payload={"context": "initial", "attempt_no": 1,
                         "outcome": "no_answer"},
            ),
            make_event(
                "callback", "callback_agreed", later, "b", sequence=102,
                payload={"agreed_at": iso(later + timedelta(days=1))},
            ),
            make_event(
                "allowed", "contact_permission_changed", later, "b",
                payload={"permission": "allowed", "scope": "application"},
                sequence=103,
            ),
            make_event(
                "book", "trial_booked", later, "b",
                trial_id="t2", sequence=104,
            ),
            make_event(
                "visit", "trial_attended", later, "b",
                trial_id="t2", sequence=105,
            ),
            make_event(
                "closed", "application_closed", later, "b", sequence=106,
                payload={"reason_code": "not_now"},
            ),
        ]
        before_ban = derive(data, start + timedelta(minutes=30))
        self.assertTrue(before_ban[0]["active"])
        obligations = derive(data)
        family_rows = [
            row for row in obligations if row["application_id"] != "other"
        ]
        self.assertEqual(len(family_rows), 1)
        self.assertEqual(family_rows[0]["cancelled_at"], ban["occurred_at"])
        self.assertFalse(family_rows[0]["active"])
        self.assertTrue(any(
            row["application_id"] == "other" and row["active"]
            for row in obligations
        ))

    def test_confirmation_requires_visible_current_evidence(self):
        data = self.fixture()
        data["events"] = data["events"][:3]
        lesson = dt(data["trial_lessons"][0]["scheduled_at"])
        check_time = (lesson - timedelta(days=1)).replace(hour=18)
        checked = make_event(
            "checked", "confirmation_checked", check_time,
            payload={"checkpoint": "confirm_before", "response": "yes"},
            trial_id="t", sequence=10,
        )
        processed = make_event(
            "processed", "confirmation_processed",
            check_time + timedelta(minutes=1),
            payload={
                "checkpoint": "confirm_before",
                "evidence_event_ids": ["checked"],
            },
            trial_id="t", sequence=11,
        )
        data["events"].extend([checked, processed])

        def confirmation(dataset):
            return next(
                row for row in derive(dataset)
                if row["action_type"] == "confirm_before"
            )

        self.assertEqual(
            confirmation(data)["satisfied_at"], processed["occurred_at"]
        )
        for case in ["replaced", "not_recorded", "future", "unknown",
                     "other_application", "other_trial", "other_checkpoint"]:
            with self.subTest(case=case):
                changed = copy.deepcopy(data)
                evidence = changed["events"][-2]
                if case == "replaced":
                    replacement = dict(
                        evidence, event_id="replacement", event_seq=12,
                        payload={
                            "checkpoint": "confirm_before",
                            "response": "none",
                            "replaces_event_id": "checked",
                        },
                    )
                    changed["events"].append(replacement)
                elif case == "not_recorded":
                    evidence["recorded_at"] = iso(SNAPSHOT + timedelta(days=1))
                elif case == "future":
                    evidence["occurred_at"] = iso(
                        check_time + timedelta(hours=1)
                    )
                    evidence["recorded_at"] = evidence["occurred_at"]
                elif case == "unknown":
                    payload = changed["events"][-1]["payload"]
                    payload["evidence_event_ids"] = ["missing"]
                elif case == "other_application":
                    evidence["application_id"] = "other"
                elif case == "other_trial":
                    evidence["trial_id"] = "other"
                else:
                    evidence["payload"]["checkpoint"] = "confirm_day"
                self.assertIsNone(confirmation(changed)["satisfied_at"])


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")

    def tearDown(self):
        self.db.close()

    def body(self):
        return {
            "request_id": "one", "version": 1, "outcome": "no_answer",
            "next_task": {
                "action_type": "retry", "owner_id": "E01",
                "due_at": iso(SNAPSHOT + timedelta(days=1)),
            },
        }

    def test_missing_blocked(self):
        request = self.body()
        request["next_task"] = None
        with self.assertRaises(WorkflowError):
            save(self.db, request)
        self.assertEqual(state(self.db)["version"], 1)

    def test_wrong_type_blocked(self):
        request = self.body()
        request["next_task"]["action_type"] = "reactivation"
        with self.assertRaises(WorkflowError):
            save(self.db, request)

    def test_save_and_idempotency(self):
        first = save(self.db, self.body())
        repeated = save(self.db, self.body())
        self.assertEqual(first, repeated)
        self.assertEqual(first["version"], 2)

    def test_conflicting_version(self):
        save(self.db, self.body())
        request = self.body()
        request["request_id"] = "two"
        with self.assertRaises(WorkflowError):
            save(self.db, request)

    def test_atomic_rollback(self):
        with self.assertRaises(RuntimeError):
            save(self.db, self.body(), simulate_failure=True)
        self.assertEqual(state(self.db)["version"], 1)
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM request_cache"
            ).fetchone()[0], 0
        )

    def test_refusal_needs_reactivation(self):
        request = self.body()
        request["outcome"] = "refused"
        with self.assertRaises(WorkflowError):
            save(self.db, request)
        request["next_task"].update(
            action_type="reactivation", due_at=iso(months(SNAPSHOT))
        )
        self.assertEqual(
            save(self.db, request)["tasks"][0]["action_type"], "reactivation"
        )

    def test_contact_ban(self):
        result = save(self.db, {
            "request_id": "ban", "version": 1, "outcome": "do_not_contact",
        })
        self.assertEqual(result["tasks"], [])
        request = self.body()
        request.update(request_id="two", version=2)
        with self.assertRaises(WorkflowError):
            save(self.db, request)

    def test_unverified_payment_blocked(self):
        with self.assertRaises(WorkflowError):
            save(self.db, {
                "request_id": "pay", "version": 1, "outcome": "paid",
            })

    def test_wrong_trial_version(self):
        request = self.body()
        request.update(
            outcome="booked", trial_id="new",
            scheduled_at=iso(SNAPSHOT + timedelta(days=2)),
        )
        request["next_task"].update(action_type="confirm_day", trial_id="old")
        with self.assertRaises(WorkflowError):
            save(self.db, request)

    def test_sla_not_rewritten(self):
        request = self.body()
        request["next_task"]["due_at"] = iso(SNAPSHOT + timedelta(days=2))
        request["change_reason"] = "client request"
        result = save(self.db, request)
        self.assertEqual(
            result["tasks"][0]["due_at_original"],
            iso(SNAPSHOT + timedelta(days=1)),
        )

    def test_request_id_requires_same_body(self):
        request = self.body()
        first = save(self.db, request)
        reordered = dict(reversed(list(request.items())))
        reordered["next_task"] = dict(
            reversed(list(request["next_task"].items()))
        )
        self.assertEqual(save(self.db, reordered), first)
        changed = copy.deepcopy(request)
        changed["next_task"]["owner_id"] = "E02"
        with self.assertRaises(WorkflowError) as error:
            save(self.db, changed)
        self.assertEqual(error.exception.status, 409)
        self.assertEqual(state(self.db), first)

        # Старый кэш не позволяет сверить тело повторного запроса.
        with temporary_directory() as directory:
            path = Path(directory) / "legacy.sqlite"
            with sqlite3.connect(path) as legacy:
                legacy.execute(
                    "CREATE TABLE request_cache "
                    "(key TEXT PRIMARY KEY, response TEXT)"
                )
                legacy.execute(
                    "INSERT INTO request_cache VALUES (?, ?)",
                    (request["request_id"], json.dumps(first)),
                )
            legacy.close()
            migrated = connect(path)
            try:
                with self.assertRaises(WorkflowError) as error:
                    save(migrated, request)
                self.assertEqual(error.exception.status, 409)
            finally:
                migrated.close()

    def test_booking_date_validation(self):
        request = self.body()
        request.update(outcome="booked", trial_id="t")
        request["next_task"].update(action_type="confirm_day", trial_id="t")
        for invalid in ["missing", None, "", "bad-date", 42, {}, [],
                        "2026-11-28T17:00:00"]:
            with self.subTest(scheduled_at=invalid):
                body = copy.deepcopy(request)
                if invalid != "missing":
                    body["scheduled_at"] = invalid
                with self.assertRaises(WorkflowError) as error:
                    save(self.db, body)
                self.assertEqual(error.exception.status, 422)
                self.assertEqual(state(self.db)["version"], 1)
        request["scheduled_at"] = iso(SNAPSHOT + timedelta(days=2))
        self.assertEqual(save(self.db, request)["version"], 2)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(
        sys.modules[__name__]
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    summary = {
        "tests_run": result.testsRun,
        "tests_executed": result.testsRun - len(result.skipped),
        "skipped": len(result.skipped),
        "failures": len(result.failures),
        "errors": len(result.errors),
        "success": result.wasSuccessful(),
        "postgres_enabled": os.environ.get("RUN_SQL_TESTS") == "1",
        "scope": (
            "calendar, attribution, defects, family bans, visible evidence, "
            "request replay, date validation; "
            "optional SQL funnel/median parity "
            "and task matching against the shared Python obligation snapshot"
        ),
    }
    dump(ROOT / "reports/test_results.json", summary)
    mode = "postgres" if summary["postgres_enabled"] else "python"
    dump(ROOT / f"reports/test_results_{mode}.json", summary)
    sys.exit(0 if result.wasSuccessful() else 1)
