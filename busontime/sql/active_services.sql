-- Adapted from blemberger/eugene-bus-reliability, dbt/models/intermediate/int_active_services.sql (MIT, see NOTICE).
-- Which services run on each day of the table `days`, and which kind of timetable that makes
-- the day for each operator.

CREATE OR REPLACE TABLE active_services AS
WITH regular AS (
    SELECT d.service_date, c.op, c.service_id
    FROM days d
    JOIN gtfs_calendar c
      ON strftime(d.service_date, '%Y%m%d') BETWEEN c.start_date AND c.end_date
    WHERE CASE isodow(d.service_date)
              WHEN 1 THEN c.monday
              WHEN 2 THEN c.tuesday
              WHEN 3 THEN c.wednesday
              WHEN 4 THEN c.thursday
              WHEN 5 THEN c.friday
              WHEN 6 THEN c.saturday
              WHEN 7 THEN c.sunday
          END = '1'
),
exceptions AS (
    SELECT d.service_date, cd.op, cd.service_id, cd.exception_type
    FROM days d
    JOIN gtfs_calendar_dates cd ON cd.date = strftime(d.service_date, '%Y%m%d')
)
(
    SELECT * FROM regular
    UNION
    SELECT service_date, op, service_id FROM exceptions WHERE exception_type = '1'
)
EXCEPT
SELECT service_date, op, service_id FROM exceptions WHERE exception_type = '2';

-- Stop signs in Japan have separate timetables for weekdays, Saturdays and Sundays with
-- holidays. Which one ran is read from the services themselves, so a public holiday on a
-- Friday counts as a holiday without a holiday calendar. Services without any weekday in
-- calendar.txt exist only for single dates (New Year, Obon). A day that mostly runs on
-- those is 'special' and is kept out of the ordinary timetables' figures.
CREATE OR REPLACE TABLE day_types AS
WITH kinds AS (
    SELECT
        a.service_date, a.op,
        CASE
            WHEN c.service_id IS NULL THEN 'special'
            WHEN '1' IN (c.monday, c.tuesday, c.wednesday, c.thursday, c.friday)
                THEN CASE WHEN '1' IN (c.saturday, c.sunday) THEN 'any' ELSE 'weekday' END
            WHEN c.saturday = '1' AND c.sunday = '1' THEN 'any'
            WHEN c.saturday = '1' THEN 'saturday'
            WHEN c.sunday = '1' THEN 'holiday'
            ELSE 'special'
        END AS kind,
        count(*) AS trips
    FROM active_services a
    JOIN gtfs_trips t ON t.op = a.op AND t.service_id = a.service_id
    LEFT JOIN gtfs_calendar c ON c.op = a.op AND c.service_id = a.service_id
    GROUP BY ALL
)
SELECT
    service_date, op,
    coalesce(
        max_by(kind, (trips, kind)) FILTER (WHERE kind <> 'any'),
        CASE isodow(service_date) WHEN 6 THEN 'saturday' WHEN 7 THEN 'holiday' ELSE 'weekday' END
    ) AS day_type
FROM kinds
GROUP BY service_date, op;
