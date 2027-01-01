-- Adapted from blemberger/eugene-bus-reliability, dbt/models/intermediate/int_feed_settled_times.sql (MIT, see NOTICE).
-- The feed's own record of when a bus passed each stop: the last value it claimed.
--
-- Two things the feed does not say openly:
-- 1. It never reports a bus as early. An early passing is shown as exactly on time.
-- 2. If the bus skipped the signal at some stops, they all get the time of the next stop
--    where it was noticed. Those are marked `shared_time` and not used: the bus passed them
--    some unknown time before.

CREATE OR REPLACE TABLE recorded AS
WITH latest AS (
    SELECT op, trip_id, seq, passed_at, delay_s
    FROM stage_passed
    WHERE service_date = getvariable('day')
    QUALIFY row_number() OVER (
        PARTITION BY op, trip_id, seq ORDER BY last_seen DESC, first_seen DESC, passed_at DESC
    ) = 1
)
SELECT
    *,
    coalesce(
        delay_s > 0 AND passed_at = lead(passed_at) OVER (PARTITION BY op, trip_id ORDER BY seq),
        false
    ) AS shared_time
FROM latest;
