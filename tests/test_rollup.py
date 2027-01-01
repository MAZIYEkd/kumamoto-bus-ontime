import hashlib
import math
from dataclasses import replace

import pytest
from conftest import build, csv_rows, fill, table
from google.transit import gtfs_realtime_pb2

from busontime import bundle
from busontime.storage import LocalStore

MIDNIGHT = 1798729200
EARLY_TRIP = "9_913000921_20261231"  # H3-1 to 小峯営業所
WAITING_TRIP = "9_913000938_20261231"  # H3-1, left 小峯営業所 at 14:06
SHUTTLE = "727020_6932_20261231"  # Aso crater shuttle, due 14:00, did not appear


def messages(polls, op, kind):
    for poll in polls:
        msg = gtfs_realtime_pb2.FeedMessage()
        msg.ParseFromString(poll.data[f"{op}_{kind}"])
        yield msg


def test_lateness_matches_a_calculation_by_hand(built, polls, scheduled):
    """Second route to the same numbers: last message of each trip and the csv timetable."""
    by_hand = {}
    for op in ("toshibus", "sankobus", "dentetsu", "kumabus"):
        for msg in messages(polls, op, "trip_update"):
            for ent in msg.entity:
                tu = ent.trip_update
                for s in tu.stop_time_update:
                    if s.departure.uncertainty == 0:
                        key = (op, tu.trip.trip_id, s.stop_sequence)
                        by_hand[key] = s.departure.time - MIDNIGHT - scheduled[key]
    rows = {(r["op"], r["trip_id"], r["seq"]): r for r in table(built, "stop_events")}
    recorded = {k for k, r in rows.items() if r["source"] not in (None, "carried")}
    assert recorded == by_hand.keys()
    for key, late in by_hand.items():
        row = rows[key]
        if row["source"] == "feed":
            assert row["late_s"] == late > 0
        elif row["source"] in ("vehicle", "feed_0"):
            assert late == 0 and row["late_s"] <= 0
        else:
            assert row["source"] == "shared" and row["late_s"] is None


def metres(a, b):
    (lat1, lon1), (lat2, lon2) = [[math.radians(x) for x in p] for p in (a, b)]
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371000 * math.asin(math.sqrt(h))


def test_early_buses_are_proven_by_their_positions(built, polls, scheduled):
    """The feed calls this bus on time at stops it left at least two minutes early. Here the
    same is worked out from the raw messages."""
    stops = {r["stop_id"]: r for r in csv_rows("toshibus", "stops")}
    rows = [r for r in table(built, "stop_events") if r["trip_id"] == EARLY_TRIP]
    early = [r for r in rows if r["source"] == "vehicle"]
    assert len(early) >= 8 and min(r["late_s"] for r in early) <= -120
    sent = {}
    for msg in messages(polls, "toshibus", "vpos_update"):
        for v in (ent.vehicle for ent in msg.entity):
            if v.trip.trip_id == EARLY_TRIP:
                here = (v.position.latitude, v.position.longitude)
                sent.setdefault(v.timestamp, (v.current_stop_sequence, here))
    for row in early:
        due = MIDNIGHT + scheduled["toshibus", EARLY_TRIP, row["seq"]]
        stop = stops[row["stop_id"]]
        at = (float(stop["stop_lat"]), float(stop["stop_lon"]))
        reached = min(t for t, (seq, _) in sent.items() if seq >= row["seq"])
        limits = [
            t - max(0, metres(at, here) - 100) / (80 / 3.6)
            for t, (seq, here) in sent.items()
            if seq > row["seq"] or (seq == row["seq"] and t > reached and metres(at, here) > 100)
        ]
        assert row["late_s"] - (min(limits) - due) == pytest.approx(0, abs=2)


def test_waiting_at_a_stop_is_not_leaving_early(built, polls, scheduled):
    """This bus reached stop 4 five minutes early and was still there six minutes later."""
    row = next(
        r for r in table(built, "stop_events") if r["trip_id"] == WAITING_TRIP and r["seq"] == 4
    )
    assert row["source"] == "feed_0" and row["late_s"] == 0


def test_early_is_never_claimed_at_the_first_stop(built):
    rows = table(built, "stop_events")
    assert not [r for r in rows if r["is_first"] and r["source"] == "vehicle"]


def test_known_times_never_contradict_the_left_by_limit(built):
    """Where the real time is known, the limit has to lie after it."""
    checks = [r for r in table(built, "method_check") if r["name"] == "left_by"]
    n = sum(r["n"] for r in checks)
    assert n > 100
    assert sum(r["n_within_5s"] for r in checks) / n > 0.99


def test_position_messages_agree_with_known_times(built):
    checks = [r for r in table(built, "method_check") if r["name"] == "at_stop"]
    n = sum(r["n"] for r in checks)
    assert n > 100
    assert sum(r["n_equal"] for r in checks) / n > 0.85
    assert sum(r["n_within_5s"] for r in checks) / n > 0.98


def test_the_last_stop_has_no_record_but_a_carried_value(built):
    rows = table(built, "stop_events")
    assert {r["source"] for r in rows if r["is_last"]} <= {None, "carried"}
    carried = [r for r in rows if r["source"] == "carried"]
    assert carried
    for r in carried:
        before = [
            x["late_s"]
            for x in rows
            if x["trip_id"] == r["trip_id"] and x["seq"] < r["seq"] and x["late_s"] is not None
        ]
        assert r["late_s"] == max(0, before[-1])


def test_a_trip_counts_as_not_seen_only_if_somebody_watched(built, now):
    trips = {r["trip_id"]: r for r in table(built, "trips")}
    assert trips[SHUTTLE]["watched"] and not trips[SHUTTLE]["seen"]
    # Trips before the first poll or after the last were not seen either, but nobody knows.
    for t in trips.values():
        if t["ends_at"] < MIDNIGHT + 13 * 3600 or t["starts_at"] > now:
            assert not t["watched"]
    coverage = {r["op"]: r for r in table(built, "coverage")}
    assert coverage["sankobus"]["trips_not_seen"] >= 1
    assert all(r["trips_not_in_timetable"] == 0 for r in coverage.values())


def digest(store: LocalStore, prefix: str) -> dict[str, str]:
    return {k: hashlib.sha256(store.get(k)).hexdigest() for k in store.list(prefix)}


def test_running_again_changes_nothing(polls, now, tmp_path):
    store = LocalStore(tmp_path / "store")
    fill(store, polls)
    build(store, tmp_path, now)
    first = digest(store, "")
    _, again = build(store, tmp_path, now)
    assert digest(store, "") == first
    # 13:00 to 14:00 was over, so its polls were not parsed a second time.
    assert again.hours == [13, 14] and again.parsed_hours == [14]


def test_hour_by_hour_gives_the_same_as_all_at_once(polls, now, tmp_path):
    at_once, hourly = LocalStore(tmp_path / "a"), LocalStore(tmp_path / "b")
    fill(at_once, polls)
    late = now + 3600
    build(at_once, tmp_path, late)
    fill(hourly, [p for p in polls if p.started < MIDNIGHT + 14 * 3600])
    build(hourly, tmp_path, MIDNIGHT + 14 * 3600 + 300, partial=False)
    fill(hourly, polls)
    build(hourly, tmp_path, late, partial=False)
    assert digest(hourly, "tables/") == digest(at_once, "tables/")


def test_a_day_can_be_rebuilt_from_the_archive_alone(polls, now, tmp_path):
    full, archive_only = LocalStore(tmp_path / "a"), LocalStore(tmp_path / "b")
    fill(full, polls)
    build(full, tmp_path, now + 3600)
    for key in full.list(""):
        if key.startswith(("archive/", "timetable/")):
            archive_only.put(key, full.get(key))
    build(archive_only, tmp_path, now + 3600)
    assert digest(archive_only, "tables/") == digest(full, "tables/")
    kept = [p for hour in (13, 14) for p in bundle.read_archive(full, polls_day(polls), hour)]
    assert [(p.started, p.data) for p in kept] == [(p.started, p.data) for p in polls]


def polls_day(polls):
    from busontime.config import service_date

    return service_date(polls[0].started)


def test_one_failing_operator_leaves_the_others_alone(polls, now, tmp_path, built):
    broken = []
    for p in polls:
        feeds = [f | {"ok": False, "error": "x"} if f["op"] == "toshibus" else f for f in p.feeds]
        data = {k: v for k, v in p.data.items() if not k.startswith("toshibus")}
        broken.append(replace(p, feeds=feeds, data=data))
    store = LocalStore(tmp_path / "store")
    fill(store, broken)
    build(store, tmp_path, now)
    coverage = {r["op"]: r for r in table(store, "coverage")}
    assert (
        coverage["toshibus"]["minutes_without_poll"] == coverage["toshibus"]["minutes_of_service"]
    )
    assert coverage["toshibus"]["trips_not_seen"] == 0  # nobody was watching
    others = [r for r in table(store, "stop_events") if r["op"] != "toshibus"]
    assert others == [r for r in table(built, "stop_events") if r["op"] != "toshibus"]
