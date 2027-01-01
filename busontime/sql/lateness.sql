-- Adapted from blemberger/eugene-bus-reliability, dbt/models/marts/mart_lateness.sql (MIT, see NOTICE).
-- How late the buses usually are. Medians can't be added up from smaller pieces, so every
-- level the site shows is computed here from single passings:
--   per stop and hour, per stop over the whole day, per hour over the whole line, and the line.
-- A NULL stop_id or hour means "all of them".
--
-- Passings with source feed_0 count as 0 s: on time or early, the time is not known. This
-- can only make an early line look less early, it does not move a median that is above 0.

CREATE OR REPLACE TABLE lateness AS
SELECT
    op, line, dest, day_type,
    CASE WHEN grouping(stop_id) = 0 THEN stop_id END AS stop_id,
    CASE WHEN grouping(visit) = 0 THEN visit END AS visit,
    CASE WHEN grouping(hour) = 0 THEN hour END AS hour,
    count(*) AS n,
    count(DISTINCT (service_date, trip_id)) AS n_trips,
    count(DISTINCT service_date) AS n_days,
    quantile_cont(late_s, 0.5)::INTEGER AS median_s,
    quantile_cont(late_s, 0.9)::INTEGER AS p90_s,
    count(*) FILTER (WHERE late_s >= 300) AS n_late_5min,
    count(*) FILTER (WHERE late_s <= -60) AS n_early_1min,
    count(*) FILTER (WHERE source = 'feed_0') AS n_zero
FROM window_events
WHERE source IN ('feed', 'vehicle', 'feed_0')
GROUP BY op, line, dest, day_type,
    GROUPING SETS ((stop_id, visit, hour), (stop_id, visit), (hour), ());
