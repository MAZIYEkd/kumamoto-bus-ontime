-- Adapted from blemberger/eugene-bus-reliability, dbt/models/marts/mart_daily_coverage.sql (MIT, see NOTICE).
-- How complete the day is, per operator. Published next to the results.

CREATE OR REPLACE TABLE coverage AS
WITH trip_counts AS (
    SELECT
        op, min(starts_at) AS first_trip_at, max(ends_at) AS last_trip_at,
        count(*) AS trips_scheduled,
        count(*) FILTER (WHERE seen) AS trips_seen,
        count(*) FILTER (WHERE watched) AS trips_watched,
        count(*) FILTER (WHERE watched AND NOT seen) AS trips_not_seen
    FROM trips
    GROUP BY op
),
minutes AS (
    SELECT op, unnest(range(first_trip_at // 60, least(last_trip_at, getvariable('as_of')) // 60))
        AS minute
    FROM trip_counts
),
gaps AS (
    SELECT m.op, count(*) AS minutes_of_service, count(*) - count(p.minute) AS minutes_without_poll
    FROM minutes m LEFT JOIN polled_minutes p USING (op, minute)
    GROUP BY m.op
),
polls AS (
    SELECT op, count(*) AS polls, count(*) FILTER (WHERE NOT ok) AS polls_failed,
           min(polled_at) FILTER (WHERE ok) AS first_poll_at,
           max(polled_at) FILTER (WHERE ok) AS last_poll_at
    FROM stage_polls WHERE kind = 'trip_update' GROUP BY op
),
passings AS (
    SELECT
        op,
        -- Stops of watched trips that ran and are over. The last stop is never recorded.
        count(*) FILTER (WHERE watched AND over AND NOT is_last) AS stops_expected,
        count(*) FILTER (WHERE watched AND over AND NOT is_last AND source IS NOT NULL)
            AS stops_recorded,
        count(*) FILTER (WHERE source = 'feed') AS n_feed,
        count(*) FILTER (WHERE source = 'vehicle') AS n_vehicle,
        count(*) FILTER (WHERE source = 'feed_0') AS n_feed_0,
        count(*) FILTER (WHERE source = 'shared') AS n_shared
    FROM (
        SELECT e.*, t.last_seen < getvariable('as_of') - 180 AS over
        FROM stop_events e JOIN trips t USING (op, trip_id)
    )
    GROUP BY op
),
strangers AS (
    SELECT s.op, count(DISTINCT s.trip_id) AS trips_not_in_timetable
    FROM stage_trips s ANTI JOIN trips t ON t.op = s.op AND t.trip_id = s.trip_id
    WHERE s.service_date = getvariable('day')
    GROUP BY s.op
)
SELECT
    getvariable('day') AS service_date, c.op, d.day_type,
    c.* EXCLUDE (op), g.minutes_of_service, g.minutes_without_poll, p.* EXCLUDE (op),
    e.* EXCLUDE (op), coalesce(x.trips_not_in_timetable, 0) AS trips_not_in_timetable
FROM trip_counts c
JOIN day_types d ON d.op = c.op AND d.service_date = getvariable('day')
LEFT JOIN gaps g ON g.op = c.op
LEFT JOIN polls p ON p.op = c.op
LEFT JOIN passings e ON e.op = c.op
LEFT JOIN strangers x ON x.op = c.op;
