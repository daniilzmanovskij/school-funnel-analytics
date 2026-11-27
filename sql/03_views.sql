-- Код написан при помощи ИИ.
-- Change snapshot in the pipeline and rebuild the obligation snapshot together.

CREATE OR REPLACE VIEW v_parameters AS
SELECT
    timestamptz '2026-11-26 09:00:00+03' AS as_of;

CREATE OR REPLACE VIEW v_visible_events AS
SELECT
    e.*
FROM events e
CROSS JOIN v_parameters p
WHERE e.occurred_at <= p.as_of
    AND e.recorded_at <= p.as_of
    AND NOT EXISTS (
        SELECT 1
        FROM events r
        WHERE r.payload ->> 'replaces_event_id' = e.event_id::text
            AND r.occurred_at <= p.as_of
            AND r.recorded_at <= p.as_of
    );

CREATE OR REPLACE VIEW v_funnel AS
WITH cohort AS (
    SELECT
        a.*,
        a.created_at + interval '30 days' AS horizon
    FROM applications a
    CROSS JOIN v_parameters p
    WHERE duplicate_of_id IS NULL
        AND NOT is_test
        AND a.created_at + interval '30 days' <= p.as_of
),
contacts AS (
    SELECT
        c.application_id,
        min(e.occurred_at) AS contacted_at
    FROM cohort c
    LEFT JOIN v_visible_events e
        ON e.application_id = c.application_id
        AND e.event_type = 'contact_succeeded'
        AND e.occurred_at BETWEEN c.created_at AND c.horizon
    GROUP BY c.application_id
),
bookings AS (
    SELECT
        c.application_id,
        min(e.occurred_at) AS booked_at
    FROM cohort c
    JOIN contacts x USING (application_id)
    LEFT JOIN v_visible_events e
        ON e.application_id = c.application_id
        AND e.event_type = 'trial_booked'
        AND e.occurred_at BETWEEN x.contacted_at AND c.horizon
    GROUP BY c.application_id
),
visits AS (
    SELECT
        c.application_id,
        min(e.occurred_at) AS attended_at
    FROM cohort c
    JOIN bookings b USING (application_id)
    LEFT JOIN v_visible_events e
        ON e.application_id = c.application_id
        AND e.event_type = 'trial_attended'
        AND e.occurred_at BETWEEN b.booked_at AND c.horizon
    GROUP BY c.application_id
),
purchases AS (
    SELECT
        c.application_id,
        min(e.occurred_at) AS paid_at
    FROM cohort c
    JOIN visits v USING (application_id)
    LEFT JOIN v_visible_events e
        ON e.application_id = c.application_id
        AND e.event_type = 'subscription_paid'
        AND e.occurred_at BETWEEN v.attended_at
            AND least(v.attended_at + interval '14 days', c.horizon)
    LEFT JOIN payments pay
        ON pay.payment_id = e.payment_id
    CROSS JOIN v_parameters par
    WHERE e.event_id IS NULL
        OR (
            pay.amount > 0
            AND pay.product_code = 'subscription'
            AND (
                pay.reversed_at IS NULL
                OR pay.reversed_at > par.as_of
            )
        )
    GROUP BY c.application_id
),
attempts AS (
    SELECT
        c.application_id,
        min(e.occurred_at) AS attempt_at
    FROM cohort c
    LEFT JOIN v_visible_events e
        ON e.application_id = c.application_id
        AND e.event_type = 'contact_attempted'
        AND e.payload ->> 'context' = 'initial'
        AND e.occurred_at BETWEEN c.created_at AND c.horizon
    GROUP BY c.application_id
)
SELECT
    c.application_id,
    c.source,
    c.initial_owner_id AS employee,
    to_char(
        c.created_at AT TIME ZONE 'Europe/Moscow',
        'IYYY-"W"IW'
    ) AS week,
    1 AS n0,
    (x.contacted_at IS NOT NULL)::int AS n1,
    (b.booked_at IS NOT NULL)::int AS n2,
    (v.attended_at IS NOT NULL)::int AS n3,
    (p.paid_at IS NOT NULL)::int AS n4,
    extract(epoch FROM (at.attempt_at - c.created_at)) / 60
        AS first_attempt_minutes,
    extract(epoch FROM (x.contacted_at - c.created_at)) / 60
        AS first_contact_minutes
FROM cohort c
JOIN contacts x USING (application_id)
JOIN bookings b USING (application_id)
JOIN visits v USING (application_id)
LEFT JOIN purchases p USING (application_id)
JOIN attempts at USING (application_id);

CREATE OR REPLACE VIEW v_funnel_totals AS
SELECT
    s.stage,
    s.count,
    round(
        s.count * 100.0 / nullif(
            lag(s.count) OVER (ORDER BY s.step),
            0
        ),
        2
    ) AS conversion_from_previous
FROM (
    SELECT
        0 step,
        'Заявки' stage,
        sum(n0) count
    FROM v_funnel

    UNION ALL

    SELECT
        1,
        'Контакт',
        sum(n1)
    FROM v_funnel

    UNION ALL

    SELECT
        2,
        'Запись',
        sum(n2)
    FROM v_funnel

    UNION ALL

    SELECT
        3,
        'Посещение',
        sum(n3)
    FROM v_funnel

    UNION ALL

    SELECT
        4,
        'Покупка',
        sum(n4)
    FROM v_funnel
) s;

CREATE OR REPLACE VIEW v_control AS
SELECT
    o.obligation_key,
    o.application_id,
    o.action_type,
    o.owner_id,
    o.due_at_original,
    o.due_at_current,
    o.active,
    o.overdue,
    o.eligible_sla,
    o.on_time,
    o.active AND NOT EXISTS (
        SELECT 1
        FROM tasks t
        CROSS JOIN v_parameters p
        WHERE t.obligation_key = o.obligation_key
            AND t.application_id = o.application_id
            AND t.action_type = o.action_type
            AND t.trial_id IS NOT DISTINCT FROM o.trial_id
            AND t.rule_version = o.rule_version
            AND t.owner_id <> ''
            AND t.created_at <= p.as_of
            AND t.due_at_original = o.due_at_original
            AND (
                t.due_at_current = o.due_at_current
                OR EXISTS (
                    SELECT 1
                    FROM v_visible_events ch
                    WHERE ch.event_type = 'task_rescheduled'
                        AND ch.task_id = t.task_id
                        AND (ch.payload ->> 'new_due_at')::timestamptz
                            = t.due_at_current
                        AND coalesce(ch.payload ->> 'reason', '') <> ''
                )
            )
            AND (
                t.completed_at IS NULL
                OR t.completed_at > p.as_of
            )
            AND (
                t.cancelled_at IS NULL
                OR t.cancelled_at > p.as_of
            )
    ) AS missing
FROM obligation_snapshot o;

CREATE OR REPLACE VIEW v_exceptions AS
SELECT
    c.*,
    a.source
FROM v_control c
JOIN applications a USING (application_id)
WHERE c.missing OR c.overdue;

CREATE OR REPLACE VIEW v_sources AS
SELECT
    source,
    count(*) applications,
    sum(n4) purchases,
    round(100.0 * sum(n4) / nullif(count(*), 0), 2) conversion_pct,
    percentile_cont(0.5) WITHIN GROUP (
        ORDER BY first_attempt_minutes
    ) AS median_first_attempt
FROM v_funnel
GROUP BY source;

CREATE OR REPLACE VIEW v_weeks AS
SELECT
    week,
    sum(n0) applications,
    sum(n4) purchases
FROM v_funnel
GROUP BY week;

CREATE OR REPLACE VIEW v_employees AS
SELECT
    employee,
    sum(n0) applications,
    sum(n4) purchases,
    percentile_cont(0.5) WITHIN GROUP (
        ORDER BY first_attempt_minutes
    ) AS median_first_attempt
FROM v_funnel
GROUP BY employee;

CREATE OR REPLACE VIEW v_sla AS
SELECT
    action_type,
    count(*) FILTER (
        WHERE eligible_sla
    ) AS eligible,
    count(*) FILTER (
        WHERE eligible_sla AND on_time
    ) AS on_time,
    round(
        100.0 * count(*) FILTER (
            WHERE eligible_sla AND on_time
        ) / nullif(
            count(*) FILTER (
                WHERE eligible_sla
            ),
            0
        ),
        2
    ) AS on_time_pct
FROM v_control
GROUP BY action_type;

CREATE OR REPLACE VIEW v_attempt_intervals AS
SELECT
    application_id,
    occurred_at,
    payload ->> 'context' AS context,
    row_number() OVER (
        PARTITION BY application_id, payload ->> 'context'
        ORDER BY occurred_at, event_seq
    ) AS actual_attempt_number,
    occurred_at - lag(occurred_at) OVER (
        PARTITION BY application_id, payload ->> 'context'
        ORDER BY occurred_at, event_seq
    ) AS gap
FROM v_visible_events
WHERE event_type = 'contact_attempted';
