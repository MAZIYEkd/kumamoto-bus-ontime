-- When did the bus itself report being at a stop?
--
-- A bus sends a position message when it reaches a stop, and `current_stop_sequence` then
-- steps to that stop. For late buses the time of this message is the same as the passing
-- time in the other feed, to the second, in over nine of ten cases (rollup.py checks this
-- every day). For early buses it is the only place where the real time can be found.
--
-- Not every message can be trusted for this:
-- - the stop number sometimes moves on while the message itself is still the previous one,
--   so the message has to be newer than the one before and fresh when first seen
-- - after a gap the first message with the new number comes from further down the road, so
--   it has to lie within 100 m of the stop
-- - at a trip's first stop the bus may have been waiting for minutes, so that one is left out

CREATE OR REPLACE TABLE at_stop AS
WITH messages AS (
    SELECT op, trip_id, sent_at, seq, lat, lon, min(first_seen) AS first_seen
    FROM stage_vehicles
    WHERE service_date = getvariable('day')
    GROUP BY ALL
),
steps AS (
    SELECT
        *,
        lag(seq) OVER w AS previous_seq,
        lag(sent_at) OVER w AS previous_sent_at
    FROM messages
    WINDOW w AS (PARTITION BY op, trip_id ORDER BY first_seen, sent_at, seq)
),
located AS (
    SELECT
        m.*,
        -- Flat-earth distance. Good to a few centimetres over 100 m.
        sqrt(
            pow((m.lat - s.stop_lat::DOUBLE) * 110900, 2)
            + pow((m.lon - s.stop_lon::DOUBLE) * 111320 * cos(radians(m.lat)), 2)
        ) AS distance_m
    FROM steps m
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
