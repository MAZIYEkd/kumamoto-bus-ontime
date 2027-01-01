import csv
import io
import zipfile
from datetime import date

import duckdb
import pytest
from conftest import FIXTURES, OPS, build, fill

from busontime import bundle, timetable
from busontime.config import day_start, hour_end, service_date, service_hour
from busontime.rollup import sql
from busontime.storage import LocalStore

MIDNIGHT = 1798729200


def test_the_service_day_ends_at_three_in_the_morning():
    half_past_midnight = MIDNIGHT + 86400 + 1800
    assert service_date(half_past_midnight) == date(2027, 1, 1)
    assert service_hour(half_past_midnight) == 24
    assert service_date(MIDNIGHT + 86400 + 3 * 3600) == date(2027, 1, 2)
    assert day_start(date(2027, 1, 1)) == MIDNIGHT
    assert hour_end(date(2027, 1, 1), 26) == MIDNIGHT + 27 * 3600
    assert bundle.raw_key(half_past_midnight).startswith("raw/date=2027-01-01/20270101T153000Z")


def shifted(op: str, trip: str, seconds: int) -> bytes:
    """The fixture's timetable with one trip moved."""
    out = io.BytesIO()
    with zipfile.ZipFile(FIXTURES / f"{op}.zip") as z, zipfile.ZipFile(out, "w") as new:
        for name in z.namelist():
            body = z.read(name)
            if name == "stop_times.txt":
                rows = list(csv.DictReader(io.StringIO(body.decode())))
                for r in rows:
                    if r["trip_id"] == trip:
                        h, m, s = map(int, r["departure_time"].split(":"))
                        t = h * 3600 + m * 60 + s + seconds
                        r["departure_time"] = f"{t // 3600:02d}:{t // 60 % 60:02d}:{t % 60:02d}"
                text = io.StringIO()
                w = csv.DictWriter(text, list(rows[0]))
                w.writeheader()
                w.writerows(rows)
                body = text.getvalue().encode()
            new.writestr(name, body)
    return out.getvalue()


def test_a_trip_after_midnight_stays_on_its_service_date(polls, now, tmp_path):
    trip = "9_913000921_20261231"
    store = LocalStore(tmp_path / "s")
    fill(store, polls)
    timetable.add_version(store, "toshibus", shifted("toshibus", trip, 11 * 3600), now)
    con, _ = build(store, tmp_path, now)
    rows = con.execute(
        "SELECT hour, due_at, service_date FROM scheduled WHERE trip_id = ? ORDER BY seq", [trip]
    ).fetchall()
    assert rows[-1][0] >= 24
    for hour, due_at, day in rows:
        assert day == date(2027, 1, 1)
        assert service_date(due_at) == day and service_hour(due_at) == hour


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        # A Friday, but New Year: two operators run special services, one its Sunday timetable.
        ("2027-01-01", {"toshibus": "holiday", "dentetsu": "special", "kumabus": "special"}),
        ("2027-01-04", {op: "weekday" for op in OPS}),
        ("2027-01-09", {op: "saturday" for op in OPS}),
        ("2027-01-10", {op: "holiday" for op in OPS}),
    ],
)
def test_the_kind_of_day_is_read_from_the_services(day, expected, polls, tmp_path):
    store = LocalStore(tmp_path / "s")
    fill(store, polls[:1])
    con = duckdb.connect()
    timetable.load(con, store, date.fromisoformat(day), tmp_path)
    con.execute(f"CREATE TABLE days AS SELECT DATE '{day}' AS service_date")
    sql(con, "active_services")
    found = dict(con.execute("SELECT op, day_type FROM day_types").fetchall())
    assert {op: found[op] for op in expected} == expected


def test_a_timetable_version_is_kept_once_and_used_for_its_days(tmp_path):
    store = LocalStore(tmp_path)
    old = (FIXTURES / "toshibus.zip").read_bytes()
    repacked = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(old)) as z, zipfile.ZipFile(repacked, "w") as new:
        for name in z.namelist():
            new.writestr(name, z.read(name))
    assert timetable.add_version(store, "toshibus", old, MIDNIGHT + 3 * 3600)
    assert not timetable.add_version(store, "toshibus", repacked.getvalue(), MIDNIGHT + 86400)
    changed = shifted("toshibus", "9_913000921_20261231", 60)
    assert timetable.add_version(store, "toshibus", changed, MIDNIGHT + 86400 + 4 * 3600)
    index = timetable.read_index(store)
    first, second = (e["version"] for e in index)
    pick = lambda d: timetable.version_for(index, "toshibus", date.fromisoformat(d))  # noqa: E731
    assert pick("2026-12-31")["version"] == first  # nothing older to use
    assert pick("2027-01-01")["version"] == first  # the new one came after this day was over
    assert pick("2027-01-02")["version"] == second


def test_a_broken_download_is_not_kept(tmp_path):
    store = LocalStore(tmp_path)
    with pytest.raises(zipfile.BadZipFile):
        timetable.add_version(store, "toshibus", b"<html>maintenance</html>", 1)
    assert timetable.read_index(store) == []
