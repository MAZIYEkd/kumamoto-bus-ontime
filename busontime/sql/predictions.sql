-- Adapted from blemberger/eugene-bus-reliability, dbt/models/marts/fct_prediction_errors.sql (MIT, see NOTICE).
-- What the arrival display said N minutes ahead, against what happened.
-- error_s > 0: the bus came later than the display said. Passings with an unknown time
-- (sources feed_0, shared, carried) are left out. For early buses late_s is the least it can
-- have been, so they came at least this much sooner.

CREATE OR REPLACE TABLE predictions AS
WITH said AS (
    -- An hour boundary can split one sample over two stage files. The first one counts.
    SELECT op, trip_id, seq, minutes_ahead, min(said_at) AS said_at,
           arg_min(predicted_at, said_at) AS predicted_at
    FROM stage_predicted
    WHERE service_date = getvariable('day')
    GROUP BY op, trip_id, seq, minutes_ahead
)
SELECT
    e.service_date, e.day_type, e.op, e.line, e.dest, e.trip_id, e.seq, e.stop_id, e.hour,
    p.minutes_ahead, p.said_at, p.predicted_at,
    (e.due_at + e.late_s - p.predicted_at)::INTEGER AS error_s
FROM said p
JOIN stop_events e USING (op, trip_id, seq)
WHERE e.source IN ('feed', 'vehicle');
