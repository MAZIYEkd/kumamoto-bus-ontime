-- When must a bus have left a stop at the latest?
--
-- The feed shows early buses as exactly on time. Reaching a stop early proves nothing, as
-- some buses wait there until their time. But a message from further down the road does: the
-- bus had to drive from the stop to there. At 80 km/h in a straight line it can't have been
-- faster, so sent_at - distance / 80 km/h is a safe upper limit for its departure.
--
-- method_check.sql tests this every day at stops passed late, where the real time is known.
-- There the limit must never lie before it.

CREATE OR REPLACE TABLE left_by AS
WITH judged AS (
    SELECT
        e.op, e.trip_id, e.seq, e.due_at, r.passed_at, r.delay_s, a.sent_at AS reached_at,
        s.stop_lat::DOUBLE AS lat, s.stop_lon::DOUBLE AS lon
    FROM scheduled e
    JOIN recorded r USING (op, trip_id, seq)
    JOIN gtfs_stops s USING (op, stop_id)
    LEFT JOIN at_stop a USING (op, trip_id, seq)
    -- The recorded times of first stops are less reliable. Some lie after the second stop's.
    WHERE e.service_date = getvariable('day') AND NOT e.is_first AND NOT r.shared_time
),
later AS (
    SELECT j.*, m.sent_at, m.seq AS message_seq, metres(m.lat, m.lon, j.lat, j.lon) AS distance_m
    FROM judged j
    JOIN messages m USING (op, trip_id)
    -- Only messages that are new. An old one can carry a stop number from after its time.
    WHERE m.sent_at > m.previous_sent_at
      AND (m.seq > j.seq OR (m.seq = j.seq AND m.sent_at > j.reached_at))
)
SELECT
    op, trip_id, seq, any_value(due_at) AS due_at, any_value(passed_at) AS passed_at,
    any_value(delay_s) AS delay_s,
    -- 100 m off, because the stop's coordinates and the place where the bus counts as being
    -- there differ by up to that much. In whole seconds, rounded to the later side.
    ceil(min(sent_at - greatest(distance_m - 100, 0) / (80 / 3.6)))::BIGINT AS left_by
FROM later
WHERE (message_seq > seq OR distance_m > 100)
  AND distance_m < 3000 -- single positions jump by many kilometres
GROUP BY op, trip_id, seq;
