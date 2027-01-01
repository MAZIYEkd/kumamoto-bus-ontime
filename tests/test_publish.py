import json

from conftest import table

from busontime.publish import dest_id, line_id, merge_orders


def test_ids_are_safe_in_addresses_and_distinct():
    assert line_id("sankobus/L6-3/T2-1") == "sankobus.L6-3.T2-1"
    assert line_id("sankobus/1~68") != line_id("sankobus/1~69")
    assert line_id("dentetsu/~菊池線").isascii()
    assert line_id("dentetsu/~菊池線") != line_id("dentetsu/~七城線")
    assert len(dest_id("桜町バスターミナル")) == 6


def test_stop_orders_of_variants_are_merged():
    main = (["a", "b", "c", "d"], 10)
    assert merge_orders([main, (["a", "x", "c", "d"], 2)]) == ["a", "x", "b", "c", "d"]
    assert merge_orders([main, (["c", "d", "e"], 2)]) == ["a", "b", "c", "d", "e"]
    assert merge_orders([main, (["z", "a", "b"], 1)]) == ["z", "a", "b", "c", "d"]


def load(built, key):
    return json.loads(built.get(f"site/data/{key}.json"))


def test_grid_cells_are_the_passings_of_that_stop_and_hour(built):
    line = load(built, "line/toshibus.H3-1")
    rows = [
        r
        for r in table(built, "stop_events")
        if r["line"] == "toshibus/H3-1" and r["source"] in ("feed", "vehicle", "feed_0")
    ]
    checked = 0
    for d in line["dirs"]:
        for (stop_id, visit, *_), cells in zip(
            d["stops"], d["types"]["holiday"]["grid"], strict=True
        ):
            for hour, (n, median, *_) in cells["hours"].items():
                mine = sorted(
                    r["late_s"]
                    for r in rows
                    if (r["dest"], r["stop_id"], r["visit"], r["hour"])
                    == (d["ja"], stop_id, visit, int(hour))
                )
                assert n == len(mine) > 0
                assert mine[0] <= median <= mine[-1]
                checked += n
    assert checked == len(rows)


def test_timetables_cover_every_kind_of_day(built):
    line = load(built, "line/toshibus.B1-1")
    for d in line["dirs"]:
        assert set(d["types"]) == {"weekday", "saturday", "holiday"}
        weekday = d["types"]["weekday"]
        assert weekday["all"] is None  # nothing measured yet, and the file says so
        assert weekday["timetable_of"] == "2027-01-04"
        assert all(times == sorted(times) for times in weekday["times"])
        assert len(weekday["times"][0]) > len(d["types"]["holiday"]["times"][0])


def test_names_come_from_the_feed_in_both_languages(built):
    stops = {s[0]: s for s in load(built, "stops")}
    assert stops["100002"][1:4] == [
        "桜町バスターミナル",
        "Sakuramachi Bus Terminal",
        "サクラマチバスターミナル",
    ]
    lines = load(built, "lines")["lines"]
    for place in stops.values():
        for i, j in place[4]:
            assert lines[i]["dirs"][j]


def test_the_days_file_carries_the_warning_about_new_year(built):
    days = load(built, "days")
    assert days["days"][0]["note"]["ja"].startswith("元日")
    assert days["totals"]["all"]["n"] == sum(
        t["n"] for op, t in days["totals"].items() if op != "all"
    )
    assert days["checks"]["at_stop"]["n"] > 100
