from google.transit import gtfs_realtime_pb2

from busontime.parse import parse_polls

MIDNIGHT = 1798729200  # 2027-01-01 00:00 in Japan


def test_recorded_times_are_kept_once_per_value(polls):
    rows = parse_polls(polls)
    keys = [(op, trip, seq) for _, op, trip, seq, *_ in rows.passed]
    # A recorded time never changed in this feed, so there is one row per stop although
    # every poll repeats it.
    assert len(keys) == len(set(keys)) > 300
    first_seen, last_seen = zip(*[(r[7], r[8]) for r in rows.passed], strict=True)
    assert all(a <= b for a, b in zip(first_seen, last_seen, strict=True))
    assert any(b - a > 600 for a, b in zip(first_seen, last_seen, strict=True))


def test_predictions_are_not_taken_for_records(polls):
    rows = parse_polls(polls[:1])
    recorded = {(op, trip, seq) for _, op, trip, seq, *_ in rows.passed}
    for name, body in polls[0].data.items():
        if not name.endswith("trip_update"):
            continue
        msg = gtfs_realtime_pb2.FeedMessage()
        msg.ParseFromString(body)
        op = name.partition("_")[0]
        for ent in msg.entity:
            for stu in ent.trip_update.stop_time_update:
                key = (op, ent.trip_update.trip.trip_id, stu.stop_sequence)
                assert (key in recorded) == (stu.departure.uncertainty == 0)


def test_delay_is_always_counted_from_the_timetable(polls, scheduled):
    rows = parse_polls(polls)
    for _, op, trip, seq, passed_at, _, delay, *_ in rows.passed:
        assert passed_at - delay == MIDNIGHT + scheduled[op, trip, seq]


def test_the_feed_never_admits_an_early_bus(polls):
    """The reason for at_stop.sql. If this ever fails, the feed has got better."""
    assert min(r[6] for r in parse_polls(polls).passed) == 0


def test_a_prediction_is_sampled_when_it_drops_to_n_minutes(polls):
    rows = parse_polls(polls)
    assert rows.predicted
    for *_, minutes, said_at, predicted_at in rows.predicted:
        assert minutes * 60 - 90 < predicted_at - said_at <= minutes * 60
