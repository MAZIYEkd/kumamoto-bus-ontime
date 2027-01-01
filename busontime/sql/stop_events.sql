-- Adapted from blemberger/eugene-bus-reliability, dbt/models/marts/fct_stop_events.sql (MIT, see NOTICE).
-- One row per trip and stop of the day, with what was observed. Every number on the site
-- comes from this table.
--
-- source says where late_s comes from:
--   feed     the recorded passing time (the bus was late)
--   vehicle  the feed said "on time", but the bus's own messages prove that it left early.
--            late_s is the least it can have been, see left_by.sql
--   feed_0   the feed said "on time" and nothing proves more: on time or early. late_s is 0
--   carried  a trip's last stop, which the feed never records: the lateness of the stop
--            before. Only used for changing buses, never in the lateness figures
--   shared   see recorded.sql. No late_s
--   NULL     nothing recorded

CREATE OR REPLACE TABLE polled_minutes AS
SELECT DISTINCT op, polled_at // 60 AS minute
FROM stage_polls
WHERE ok AND kind = 'trip_update';

CREATE OR REPLACE TABLE trips AS
WITH planned AS (
    SELECT op, line, dest, trip_id, min(due_at) AS starts_at, max(due_at) AS ends_at
    FROM scheduled
    WHERE service_date = getvariable('day')
    GROUP BY ALL
),
seen AS (
    SELECT op, trip_id, max(bus) AS bus, min(first_seen) AS first_seen, max(last_seen) AS last_seen
    FROM stage_trips
    WHERE service_date = getvariable('day')
    GROUP BY op, trip_id
),
watched AS (
    SELECT p.op, p.trip_id, count(*) AS minutes
    FROM planned p
    JOIN polled_minutes m
      ON m.op = p.op AND m.minute BETWEEN p.starts_at // 60 AND p.ends_at // 60
    GROUP BY p.op, p.trip_id
)
SELECT
    p.*, s.bus, s.first_seen, s.last_seen,
    s.trip_id IS NOT NULL AS seen,
    -- A trip can only be called "not seen" if somebody was looking: the feed has to have
    -- answered in at least 9 of 10 minutes of its scheduled run.
    coalesce(w.minutes, 0) >= 0.9 * (p.ends_at // 60 - p.starts_at // 60 + 1)
        AND p.ends_at <= getvariable('as_of') AS watched
FROM planned p
LEFT JOIN seen s USING (op, trip_id)
LEFT JOIN watched w USING (op, trip_id);

CREATE OR REPLACE TABLE stop_events AS
WITH joined AS (
    SELECT
        e.*, t.seen, t.watched, t.last_seen, r.passed_at, r.delay_s, r.shared_time, b.left_by, v.sent_at,
        CASE
            WHEN r.passed_at IS NULL THEN NULL
            WHEN r.shared_time THEN 'shared'
            WHEN r.delay_s > 0 THEN 'feed'
            WHEN b.left_by < e.due_at THEN 'vehicle'
            ELSE 'feed_0'
        END AS src
    FROM scheduled e
    JOIN trips t USING (op, trip_id)
    LEFT JOIN recorded r USING (op, trip_id, seq)
    LEFT JOIN at_stop v USING (op, trip_id, seq)
    LEFT JOIN left_by b USING (op, trip_id, seq)
    WHERE e.service_date = getvariable('day')
),
measured AS (
    SELECT
        *,
        CASE src
            WHEN 'feed' THEN delay_s
            WHEN 'vehicle' THEN left_by - due_at
            WHEN 'feed_0' THEN 0
        END::INTEGER AS late
    FROM joined
),
carried AS (
    SELECT
        *,
        last_value(late IGNORE NULLS) OVER before AS late_before,
        last_value(CASE WHEN late IS NOT NULL THEN seq END IGNORE NULLS) OVER before AS seq_before,
        -- The trip has left the feed, so nothing better will come.
        last_seen < getvariable('as_of') - 180 AS ended
    FROM measured
    WINDOW before AS (
        PARTITION BY op, trip_id ORDER BY seq ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
    )
)
SELECT
    e.service_date, d.day_type, e.op, e.line, e.dest, e.trip_id, e.seq, e.stop_id, e.place,
    e.visit, e.due_at, e.hour, e.can_board, e.can_alight, e.is_first, e.is_last, e.seen, e.watched,
    CASE WHEN c.fits THEN 'carried' ELSE e.src END AS source,
    -- A bus that is early rarely leaves its last timed stop ahead of time, so not below 0.
    CASE WHEN c.fits THEN greatest(e.late_before, 0) ELSE e.late END AS late_s,
    e.sent_at - e.passed_at AS vehicle_minus_feed_s
FROM carried e
JOIN day_types d USING (op, service_date),
LATERAL (
    SELECT coalesce(
        e.src IS NULL AND e.is_last AND e.ended AND e.seq - e.seq_before <= 2, false
    ) AS fits
) c;
