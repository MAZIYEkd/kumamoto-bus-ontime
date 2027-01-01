-- One row per operator and day for the site's table of days.

CREATE OR REPLACE TABLE operator_days AS
WITH passings AS (
    SELECT
        service_date, op, count(*) AS n,
        quantile_cont(late_s, 0.5)::INTEGER AS median_s,
        quantile_cont(late_s, 0.9)::INTEGER AS p90_s,
        count(*) FILTER (WHERE late_s >= 300) AS n_late_5min,
        count(*) FILTER (WHERE late_s <= -60) AS n_early_1min
    FROM window_events
    WHERE source IN ('feed', 'vehicle', 'feed_0')
    GROUP BY service_date, op
)
SELECT c.*, p.* EXCLUDE (service_date, op)
FROM window_coverage c
LEFT JOIN passings p USING (service_date, op);

-- The arrival display: what it said N minutes ahead against what happened.
CREATE OR REPLACE TABLE display_errors AS
SELECT
    op, minutes_ahead, count(*) AS n, count(DISTINCT service_date) AS n_days,
    quantile_cont(error_s, 0.1)::INTEGER AS p10_s,
    quantile_cont(error_s, 0.5)::INTEGER AS median_s,
    quantile_cont(error_s, 0.9)::INTEGER AS p90_s,
    count(*) FILTER (WHERE error_s > 180) AS n_over_3min_later,
    count(*) FILTER (WHERE error_s < -60) AS n_over_1min_sooner
FROM window_predictions
GROUP BY op, minutes_ahead;
