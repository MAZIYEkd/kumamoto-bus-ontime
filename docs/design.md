# Design notes

What the code does is in the code. This page holds the reasons, and the measurements behind
the sizes in `infra/`.

## The path of a number

```
8 feeds ── collector, every minute ──> raw/date=D/{stamp}.tar.gz      the bytes as received
raw ────── rollup, every hour ───────> archive/date=D/hour=HH.tar.xz  the same bytes, 10x smaller
                                       stage/date=D/hour=HH/*.parquet what changed, parsed
stage + timetable ───────────────────> tables/*/date=D.parquet        one row per trip and stop
tables, last 56 days ────────────────> site/data/*.json               what the pages read
                                       serve/places/NN.json.gz        what the transfer API reads
```

The raw bytes are never thrown away: minute files expire after 14 days, the hourly archive
stays. If a rule turns out to be wrong, `busontime rollup --day D` computes the day again.
The same input gives the same bytes, and unchanged files are not written again.

A file's name is enough to find it, so there is no database and no catalogue.

## Times

A service day runs from 03:00 to 03:00. Hours are counted on from 24, as in the timetable:
a bus at 00:10 belongs to hour 24 of the day before. Everything is kept in epoch seconds.
Japan has no summer time, so the offset is the constant 9 hours.

## What counts as a passing time

Each message about a trip lists all its stops. `uncertainty` tells them apart. 0 is a passing
that has happened and no longer changes. 300 is a prediction. `time - delay` is always the
timetable. So the last message of a trip holds nearly all its passing times, and a missed
poll costs nothing unless it is the last one.

- The last stop never gets a time. The trip leaves the feed first. Lateness figures therefore
  end one stop earlier. For changes at a last stop the value from the stop before is used and
  counted separately (`carried`).
- Sometimes several stops in a row have the same time. The bus was noticed late and the stops
  were filled in together. Only the last of them is used, the others are `shared`.

## Early buses

The feed never reports one. In 187 polls there was no negative delay, but 359 of
10,886 passings are exactly 0 seconds late, while only 41 are 1 second late. An early bus is
written down as punctual.

The positions tell more. The first idea was to take the moment at which a bus reports reaching
the stop. For late buses it is the recorded passing time, to the second in 93% of cases.
But this is wrong for early ones: a bus of line H3-1 reached 長嶺団地 on 1 January more than five minutes
early (trip 9_913000938, stop 4) and was still standing there when its time had come. It
waited, as it should.

So a bus only counts as early if it was seen further down the road before its time:

> latest possible departure = time of the message - (distance from the stop - 100 m) / 80 km/h

The limit is taken from all later messages of the trip, and the lowest one wins. The distance
is a straight line and 80 km/h is faster than city buses drive, so the bus left then or
earlier.

Stops passed late have a known time, which gives a daily test on a much larger sample: the
limit must not lie before the recorded time. On 1 January it did in 8 of 7,967 cases. At the
median it lay 45 seconds after it. That is the price: a bus has to be about that early before
it can be proven.

Of the 359 passings at 0 seconds, 70 are proven early that way, 26 of them by a minute or more.
The other 289 are reported as "on time or early" and counted as 0. A trip's
first stop is not judged, because some recorded times there lie after those of the second stop.

Polling matters here, and only here. With every second poll removed the number of passings
stays the same within about 1%, but only about 50 early departures can be proven instead of 70.
`polls_per_run = 2` in Terraform gets them back.

## Trips that are missing

A trip is "not seen in the feed" if it is in the timetable, the feed answered in at least nine
of ten minutes of its scheduled run, and no message ever named it. The word "cancelled" is not
used anywhere, because a broken transmitter looks the same.

## Changing buses

Two medians can't answer "how often do I miss it", because both buses are late on the same bad
days. So every run of line A is paired with the run of line B of that day whose scheduled gap
is closest to the one asked for, up to 30 minutes away from it. Then both real delays are
applied to the gap asked for.

Runs of one day are not independent. The 95% interval resamples whole days, 2,000 times, and
is only given from 7 days on. Under 10 pairs there is no percentage. What had to be left out
is listed in the answer: no time for A, B not seen, no B close enough.

Where B is "on time or early" it counts as on time, and where it was proven early only the
proven part counts. Both make the share of missed changes a little too low.

## Files instead of a server

The project this one borrows from keeps its data in Postgres with dbt on a small server. Here
one day has about 150,000 rows, is written once and read by one query a night. DuckDB reads
that from Parquet inside a Lambda function within seconds, and nothing has to run in between.

The transfer API needs the single runs at one stop. They are in about 100 files by the last
two digits of the stop number, because 3,000 small files every night would cost more in S3
requests than everything else together.

## Measured

On 1 January 2027, with the files of this machine's collector (one poll every 30 s, from
13:32) and 4 x86 cores. That day ran 1,872 trips. A weekday has 4,316.

| | measured | weekday, extrapolated |
|---|---|---|
| raw bytes per poll, 8 feeds, gzip | 79 kB with about 143 buses on the road | up to 200 kB with 368 |
| raw bytes per day at one poll a minute | | 130 MB |
| hourly archive | 10 to 11 times smaller | 12 MB a day |
| rollup of the day so far, 187 polls | 5 s, peak 650 MB | |

The extrapolation is the number of bytes per running bus times the trip minutes in the
timetable. It has not been checked against a real weekday.

The heaviest step is writing the site's files from 56 days. A capacity test with made-up rows
in the size of 56 real days (6.8 million passings) took 31 s and 1,580 MB. On a single core it took 55 s.
The `rollup` function has 2,560 MB, which also gives it about one and a half cores, and ten
minutes. Ordinary hourly runs need far less.

`api` read the largest of these test files (3 MB of JSON) and answered in 0.05 s with 67 MB.
It has 512 MB for the sake of the processor share that comes with it. `collector` mostly waits
for the network.

None of this has been measured on Lambda yet.
