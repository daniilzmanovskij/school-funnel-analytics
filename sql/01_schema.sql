-- Код написан при помощи ИИ.
-- Five domain tables + one derived analytical snapshot. Only synthetic data.
CREATE TABLE IF NOT EXISTS applications (
 application_id uuid PRIMARY KEY, household_id uuid NOT NULL, child_id uuid NOT NULL,
 direction_code text NOT NULL, created_at timestamptz NOT NULL, source text NOT NULL,
 initial_owner_id text NOT NULL, duplicate_of_id uuid REFERENCES applications DEFERRABLE INITIALLY DEFERRED,
 status text CHECK(status IN ('open','won','closed')), close_reason_code text,
 contact_permission text CHECK(contact_permission IN ('allowed','wrong_number','do_not_contact')),
 is_synthetic boolean NOT NULL CHECK(is_synthetic), is_test boolean NOT NULL, row_version integer NOT NULL);
CREATE TABLE IF NOT EXISTS trial_lessons (
 trial_id uuid PRIMARY KEY, application_id uuid NOT NULL REFERENCES applications,
 created_at timestamptz NOT NULL, scheduled_at timestamptz NOT NULL, scheduled_end_at timestamptz NOT NULL,
 actual_at timestamptz, status text CHECK(status IN ('scheduled','attended','no_show','cancelled','rescheduled')),
 rescheduled_from_id uuid UNIQUE REFERENCES trial_lessons DEFERRABLE INITIALLY DEFERRED, admin_present boolean,
 CHECK(scheduled_end_at>scheduled_at),CHECK((status='attended')=(actual_at IS NOT NULL)));
CREATE TABLE IF NOT EXISTS payments (
 payment_id uuid PRIMARY KEY,application_id uuid NOT NULL REFERENCES applications,paid_at timestamptz NOT NULL,
 amount numeric(12,2) CHECK(amount>0),currency text NOT NULL,product_code text NOT NULL,
 status text CHECK(status IN ('confirmed','refunded','void')),reversed_at timestamptz,external_key text UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS tasks (
 task_id uuid PRIMARY KEY,application_id uuid NOT NULL REFERENCES applications,obligation_key text NOT NULL,
 trigger_event_id uuid NOT NULL,trial_id uuid REFERENCES trial_lessons,action_type text NOT NULL,owner_id text NOT NULL,
 created_at timestamptz NOT NULL,start_due_at_original timestamptz,due_at_original timestamptz NOT NULL,due_at_current timestamptz NOT NULL,
 status text CHECK(status IN ('open','completed','cancelled')),completed_at timestamptz,cancelled_at timestamptz,
 rule_version text NOT NULL,row_version integer NOT NULL);
CREATE TABLE IF NOT EXISTS events (
 event_id uuid PRIMARY KEY,application_id uuid NOT NULL REFERENCES applications,event_type text NOT NULL,
 occurred_at timestamptz NOT NULL,recorded_at timestamptz NOT NULL,event_seq bigint UNIQUE NOT NULL,actor_id text,
 trial_id uuid REFERENCES trial_lessons,payment_id uuid REFERENCES payments,task_id uuid REFERENCES tasks DEFERRABLE INITIALLY DEFERRED,
 payload jsonb NOT NULL,rule_version text NOT NULL,idempotency_key text UNIQUE NOT NULL,CHECK(recorded_at>=occurred_at));
DO $$ BEGIN
 IF NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conname='task_trigger_fk') THEN
 ALTER TABLE tasks ADD CONSTRAINT task_trigger_fk FOREIGN KEY(trigger_event_id) REFERENCES events DEFERRABLE INITIALLY DEFERRED;
 END IF;
END $$;
CREATE TABLE IF NOT EXISTS obligation_snapshot (
 obligation_key text PRIMARY KEY,application_id uuid NOT NULL REFERENCES applications,trigger_event_id uuid NOT NULL REFERENCES events,
 action_type text NOT NULL,context text,trial_id uuid,required_since timestamptz,start_due_at_original timestamptz,
 due_at_original timestamptz,due_at_current timestamptz,owner_id text,rule_version text,satisfied_at timestamptz,started_at timestamptz,
 cancelled_at timestamptz,cancel_reason text,evidence_event_ids jsonb,eligible_sla boolean,on_time boolean,active boolean,overdue boolean,
 missing boolean,false_completion boolean,wrong_task boolean,task_id uuid);
CREATE INDEX IF NOT EXISTS events_app_time ON events(application_id,occurred_at,event_seq);
CREATE INDEX IF NOT EXISTS tasks_obligation ON tasks(obligation_key);
CREATE INDEX IF NOT EXISTS applications_created ON applications(created_at);
