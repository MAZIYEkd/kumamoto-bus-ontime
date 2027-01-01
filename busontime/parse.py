# Adapted from blemberger/eugene-bus-reliability: rt_parse.py (MIT, see NOTICE).
"""Pure functions: GTFS-Realtime messages to plain row tuples, keeping changes only.

Kumamoto's feed differs from the one the original was written for:

- Every TripUpdate lists all stops of the running trip. `uncertainty` tells the two kinds
  apart: 0 is a recorded passing time that no longer changes, 300 is a prediction.
- A vehicle carries the trip and `current_stop_sequence`, and sends a message when it
  reaches a stop. That field counts the stop just reached, not the next one.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from google.transit import gtfs_realtime_pb2 as gtfs_rt

from .bundle import Poll

# How far ahead predictions are sampled, in minutes.
HORIZONS = (5, 10, 15, 20, 30)
# A prediction counts as "N minutes ahead" in the first poll after it drops to N minutes. A
# gap in the polls would make that first poll much later, so it has to come within this time.
HORIZON_TOLERANCE_S = 90


def parse_feed(data: bytes) -> gtfs_rt.FeedMessage:
    msg = gtfs_rt.FeedMessage()
    msg.ParseFromString(data)
    return msg


@dataclass
class HourRows:
    """What one hour of polls said. Lists of tuples, in the column order of stage.TABLES."""

    polls: list[tuple] = field(default_factory=list)
    trips: list[tuple] = field(default_factory=list)
    passed: list[tuple] = field(default_factory=list)
    predicted: list[tuple] = field(default_factory=list)
    vehicles: list[tuple] = field(default_factory=list)


def _ymd(value: str) -> str | None:
    return f"{value[:4]}-{value[4:6]}-{value[6:]}" if len(value) == 8 else None


def parse_polls(polls: Iterable[Poll]) -> HourRows:
    out = HourRows()
    trips: dict[tuple, list] = {}
    passed: dict[tuple, list] = {}
    predicted: dict[tuple, tuple] = {}
    vehicles: dict[tuple, int] = {}
    for poll in polls:
        for f in poll.feeds:
            out.polls.append((poll.started, f["op"], f["kind"], f["ok"], f.get("header")))
        for name, body in poll.data.items():
            op, _, kind = name.partition("_")
            msg = parse_feed(body)
            # The feed's own clock says when its content was current.
            at = msg.header.timestamp or poll.started
            if kind == "trip_update":
                _trip_updates(op, at, msg, trips, passed, predicted)
            elif kind == "vpos_update":
                _vehicles(op, at, msg, vehicles)
    out.trips = [(*k, *v) for k, v in sorted(trips.items())]
    out.passed = [(*k, *v) for k, v in sorted(passed.items())]
    out.predicted = [(*k, *v) for k, v in sorted(predicted.items())]
    out.vehicles = [(*k, at) for k, at in sorted(vehicles.items())]
    return out


def _trip_updates(op, at, msg, trips, passed, predicted) -> None:
    for ent in msg.entity:
        if not ent.HasField("trip_update"):
            continue
        tu = ent.trip_update
        day = _ymd(tu.trip.start_date)
        if not tu.trip.trip_id or day is None:
            continue
        key = (day, op, tu.trip.trip_id)
        bus = tu.vehicle.label or tu.vehicle.id or ""
        seen = trips.setdefault(key, [bus, at, at])
        seen[0] = bus or seen[0]
        seen[2] = at
        for stu in tu.stop_time_update:
            event = stu.departure if stu.HasField("departure") else stu.arrival
            if not event.time:
                continue
            if event.uncertainty == 0:
                # Change-only: one row per value, with the first and last time it was claimed.
                row = passed.setdefault(
                    (*key, stu.stop_sequence, event.time), [stu.stop_id, event.delay, at, at]
                )
                row[3] = at
                continue
            ahead = event.time - at
            for minutes in HORIZONS:
                if minutes * 60 - HORIZON_TOLERANCE_S < ahead <= minutes * 60:
                    predicted.setdefault((*key, stu.stop_sequence, minutes), (at, event.time))


def _vehicles(op, at, msg, vehicles) -> None:
    for ent in msg.entity:
        if not ent.HasField("vehicle"):
            continue
        v = ent.vehicle
        day = _ymd(v.trip.start_date)
        if not v.trip.trip_id or day is None or not v.HasField("position") or not v.timestamp:
            continue
        row = (
            day,
            op,
            v.trip.trip_id,
            v.timestamp,
            v.current_stop_sequence,
            round(v.position.latitude, 6),
            round(v.position.longitude, 6),
            round(v.position.speed, 1),
        )
        vehicles.setdefault(row, at)
