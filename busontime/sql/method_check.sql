-- Three checks of the method on the day's own data. diff is how wrong it would have been.
--
-- at_stop:  at stops passed late the real time is known, so the time of the bus's own message
--           can be compared with it.
-- left_by:  the bus can't have left before it came. Where the real time is known, how far
--           before it does the "left by" limit lie? It should never (diff 0).
-- carried:  if a trip's last recorded stop had not been recorded, how wrong would the
--           lateness of the stop before have been?

CREATE OR REPLACE TABLE method_check AS
WITH at_stop_diff AS (
    SELECT op, 'at_stop' AS name, abs(vehicle_minus_feed_s) AS diff
    FROM stop_events
    WHERE source = 'feed' AND vehicle_minus_feed_s IS NOT NULL
),
last_two AS (
    SELECT op, late_s - lag(late_s) OVER w AS diff, seq = max(seq) OVER w_all AS is_final
    FROM stop_events
    WHERE source IN ('feed', 'vehicle', 'feed_0')
      AND trip_id IN (SELECT trip_id FROM trips WHERE watched)
    WINDOW w AS (PARTITION BY op, trip_id ORDER BY seq), w_all AS (PARTITION BY op, trip_id)
),
diffs AS (
    SELECT * FROM at_stop_diff
    UNION ALL
    SELECT op, 'left_by', greatest(passed_at - left_by, 0) FROM left_by WHERE delay_s > 0
    UNION ALL
    SELECT op, 'carried', abs(diff) FROM last_two WHERE is_final AND diff IS NOT NULL
)
SELECT
    getvariable('day') AS service_date, op, name, count(*) AS n,
    count(*) FILTER (WHERE diff = 0) AS n_equal,
    count(*) FILTER (WHERE diff <= 5) AS n_within_5s,
    count(*) FILTER (WHERE diff <= 60) AS n_within_60s,
    quantile_disc(diff, 0.5) AS median_s, quantile_disc(diff, 0.95) AS p95_s
FROM diffs
GROUP BY op, name;
