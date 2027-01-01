"""The transfer question on small hand-made runs, where the right answer can be counted."""

from busontime.transfer import missed_transfer

BOTH = 3
SEEN, VEHICLE, ZERO, CARRIED, NO_TIME, NOT_WATCHED, NOT_SEEN = 1, 2, 3, 4, 5, 6, 0


def runs(*rows, use=BOTH):
    """rows: (day, due minute, late seconds, source)"""
    day, due, late, source = zip(*rows, strict=True) if rows else ((), (), (), ())
    return {
        "day": list(day),
        "due": list(due),
        "late": list(late),
        "source": list(source),
        "use": [use] * len(rows),
    }


def ask(a, b, minutes=5, walk_s=0, days=None):
    days = days if days is not None else set(a["day"]) | set(b["day"])
    return missed_transfer(a, b, days, minutes, walk_s)


def test_a_late_bus_misses_a_punctual_one():
    a = runs((0, 600, 360, SEEN), (0, 660, 240, SEEN))
    b = runs((0, 605, 0, SEEN), (0, 665, 0, SEEN))
    r = ask(a, b)
    assert (r["n"], r["missed"], r["share"], r["days"]) == (2, 1, 0.5, 1)


def test_the_next_bus_being_late_too_saves_the_connection():
    a = runs((0, 600, 360, SEEN))
    assert ask(a, runs((0, 605, 120, SEEN)))["missed"] == 0
    # The same lateness on another day is no help.
    assert ask(a, runs((0, 605, 0, SEEN), (1, 605, 120, SEEN)))["missed"] == 1


def test_an_early_next_bus_is_missed_by_a_punctual_rider():
    assert ask(runs((0, 600, 0, ZERO)), runs((0, 602, -180, VEHICLE)), minutes=2)["missed"] == 1


def test_walking_takes_time():
    a, b = runs((0, 600, 240, SEEN)), runs((0, 605, 0, SEEN))
    assert ask(a, b, walk_s=60)["missed"] == 0  # there on the second it leaves
    assert ask(a, b, walk_s=61)["missed"] == 1


def test_the_gap_asked_for_counts_not_the_one_in_the_timetable():
    """B leaves 20 minutes after A by the timetable. Its lateness is applied to 5 minutes."""
    a, b = runs((0, 600, 360, SEEN)), runs((0, 620, 0, SEEN))
    assert ask(a, b, minutes=5)["missed"] == 1
    far = ask(a, runs((0, 700, 0, SEEN)), minutes=5)
    assert far["n"] == 0 and far["left_out"]["no_b_within_30min"] == 1
    assert far["share"] is None


def test_what_is_not_known_is_left_out_and_counted():
    a = runs((0, 600, None, NO_TIME), (0, 660, 0, SEEN), (0, 720, 0, SEEN), (0, 780, 60, CARRIED))
    b = runs((0, 665, None, NOT_SEEN), (0, 725, None, NO_TIME), (0, 785, 0, ZERO))
    r = ask(a, b)
    assert r["n"] == 1
    assert r["left_out"] == {
        "a_no_time": 1,
        "b_not_seen": 1,
        "b_no_time": 1,
        "no_b_within_30min": 0,
    }
    assert r["a_last_stop"] == 1 and r["b_on_time_or_early"] == 1


def test_a_connection_nobody_watched_is_not_replaced_by_another():
    """The bus at 10:05 is unknown. The one at 9:50 must not stand in for it."""
    a = runs((0, 600, 0, SEEN), (0, 660, None, NOT_WATCHED))
    r = ask(a, runs((0, 590, 0, SEEN), (0, 605, None, NOT_WATCHED)))
    assert r["n"] == 0
    assert r["left_out"]["b_no_time"] == 1 and r["left_out"]["a_no_time"] == 0


def test_nobody_gets_off_at_a_first_stop_or_on_at_a_last_one():
    here = (0, 600, 0, SEEN)
    assert ask(runs(here, use=2), runs((0, 605, 0, SEEN)))["n"] == 0
    assert ask(runs(here), runs((0, 605, 0, SEEN), use=1))["n"] == 0


def test_an_interval_needs_seven_days_and_moves_with_the_days():
    def days(n):
        # On every third day all connections fail.
        a = [(d, 600 + 60 * i, 600 if d % 3 == 0 else 0, SEEN) for d in range(n) for i in range(5)]
        b = [(d, 605 + 60 * i, 0, SEEN) for d in range(n) for i in range(5)]
        return ask(runs(*a), runs(*b))

    assert days(6)["interval95"] is None
    r = days(12)
    low, high = r["interval95"]
    assert low < r["share"] < high
    # Sixty single pairs would suggest +-0.12. Twelve days allow much less certainty.
    assert high - low > 0.35
    assert days(12) == r


def test_only_the_chosen_days_count():
    a = runs((0, 600, 360, SEEN), (1, 600, 0, SEEN))
    b = runs((0, 605, 0, SEEN), (1, 605, 0, SEEN))
    assert ask(a, b, days={1})["missed"] == 0
    assert ask(a, b, days={0})["missed"] == 1


def test_few_pairs_are_flagged_and_other_gaps_are_given():
    r = ask(runs((0, 600, 360, SEEN)), runs((0, 605, 0, SEEN)))
    assert r["enough"] is False
    assert [m for m, _, missed in r["by_minutes"] if missed] == [1, 2, 3, 5]
