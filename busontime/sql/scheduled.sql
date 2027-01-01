-- Adapted from blemberger/eugene-bus-reliability, dbt/models/intermediate/int_scheduled_stop_events.sql (MIT, see NOTICE).
-- The spine: one row per trip and stop for every day in `days`, with the time it is due.
-- Everything observed is joined to it by (trip_id, stop_sequence), which the feed also uses.

-- A rider's "line" is the number on the front of the bus. It is the part of route_long_name
-- before the full-width colon: "C3-2：熊本駅前→…→菊池プラザ". Numbers of the city scheme
-- (a letter and a digit) are unique within an operator. Others ("1", "特急") are reused in
-- different towns, so the operator's parent route is part of their identity.
CREATE OR REPLACE TABLE routes AS
WITH split AS (
    SELECT
        op, route_id,
        CASE WHEN contains(route_long_name, '：')
             THEN trim(split_part(route_long_name, '：', 1)) ELSE '' END AS code,
        coalesce(jp_parent_route_id, route_id) AS parent
    FROM gtfs_routes
    WHERE route_long_name <> '試験用'
)
SELECT
    op, route_id, CASE WHEN code = '-' THEN '' ELSE code END AS code, parent,
    op || '/' || CASE WHEN regexp_matches(code, '^[A-Z][0-9]') THEN code
                      ELSE code || '~' || parent END AS line
FROM split;

CREATE OR REPLACE TABLE scheduled AS
WITH times AS (
    SELECT
        op, trip_id, stop_id, stop_sequence::SMALLINT AS seq,
        coalesce(pickup_type, '0') <> '1' AS can_board,
        coalesce(drop_off_type, '0') <> '1' AS can_alight,
        split_part(departure_time, ':', 1)::INTEGER * 3600
            + split_part(departure_time, ':', 2)::INTEGER * 60
            + split_part(departure_time, ':', 3)::INTEGER AS secs
    FROM gtfs_stop_times
)
SELECT
    a.service_date, t.op, r.line, t.trip_headsign AS dest, t.trip_id,
    st.seq, st.stop_id,
    -- "100002_7" is pole 7 of the stop 100002. All four operators share these numbers, and
    -- that is what makes changing between them answerable.
    split_part(st.stop_id, '_', 1) AS place,
    -- A circular line calls twice at the same pole.
    row_number() OVER (
        PARTITION BY a.service_date, t.op, t.trip_id, st.stop_id ORDER BY st.seq
    )::SMALLINT AS visit,
    epoch(a.service_date)::BIGINT - 9 * 3600 + st.secs AS due_at,
    (st.secs // 3600)::SMALLINT AS hour,
    st.can_board, st.can_alight,
    st.seq = min(st.seq) OVER trip AS is_first,
    st.seq = max(st.seq) OVER trip AS is_last
FROM active_services a
JOIN gtfs_trips t ON t.op = a.op AND t.service_id = a.service_id
JOIN routes r ON r.op = t.op AND r.route_id = t.route_id
JOIN times st ON st.op = t.op AND st.trip_id = t.trip_id
WINDOW trip AS (PARTITION BY a.service_date, t.op, t.trip_id);
