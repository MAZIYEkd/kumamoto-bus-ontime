-- When did the bus itself report having reached a stop?
--
-- A bus sends a position message when it reaches a stop, and `current_stop_sequence` then
-- steps to that stop. For late buses the time of this message is the same as the passing
-- time in the other feed, to the second, in over nine of ten cases (method_check.sql).
--
-- Not every message can be trusted for this:
-- - the stop number sometimes moves on while the message itself is still the previous one,
--   so the message has to be newer than the one before and fresh when first seen
-- - after a gap the first message with the new number comes from further down the road, so
--   it has to lie within 100 m of the stop
-- - at a trip's first stop the bus may have been waiting for minutes, so that one is left out

CREATE OR REPLACE MACRO metres(lat_a, lon_a, lat_b, lon_b) AS
    -- Flat-earth distance. Good to a few metres over 3 km.
    sqrt(
        pow((lat_a - lat_b) * 110900, 2)
        + pow((lon_a - lon_b) * 111320 * cos(radians(lat_a)), 2)
    );

CREATE OR REPLACE TABLE messages AS
WITH distinct_messages AS (
    SELECT op, trip_id, sent_at, seq, lat, lon, min(first_seen) AS first_seen
    FROM stage_vehicles
    WHERE service_date = getvariable('day')
    GROUP BY ALL
)
SELECT
    *,
    lag(seq) OVER w AS previous_seq,
    lag(sent_at) OVER w AS previous_sent_at
FROM distinct_messages
WINDOW w AS (PARTITION BY op, trip_id ORDER BY first_seen, sent_at, seq);

CREATE OR REPLACE TABLE at_stop AS
WITH located AS (
    SELECT
        m.*,
        metres(m.lat, m.lon, s.stop_lat::DOUBLE, s.stop_lon::DOUBLE) AS distance_m
    FROM messages m
    JOIN scheduled e
      ON e.service_date = getvariable('day')
     AND e.op = m.op AND e.trip_id = m.trip_id AND e.seq = m.seq
    JOIN gtfs_stops s ON s.op = e.op AND s.stop_id = e.stop_id
    WHERE NOT e.is_first
      AND m.seq > m.previous_seq
      AND m.sent_at > m.previous_sent_at
      AND m.first_seen - m.sent_at <= 75
)
SELECT op, trip_id, seq, sent_at, distance_m
FROM located
WHERE distance_m <= 100
QUALIFY row_number() OVER (PARTITION BY op, trip_id, seq ORDER BY first_seen, sent_at) = 1;
