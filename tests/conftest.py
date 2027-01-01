import csv
import io
import lzma
import zipfile
from datetime import date
from pathlib import Path

import pytest

from busontime import bundle, stage, timetable
from busontime.bundle import Poll
from busontime.rollup import build_day, day_table_key
from busontime.storage import LocalStore

FIXTURES = Path(__file__).parent / "fixtures"
DAY = date(2027, 1, 1)
OPS = ("sankobus", "toshibus", "dentetsu", "kumabus")


@pytest.fixture(scope="session")
def polls() -> list[Poll]:
    return list(bundle._untar(lzma.decompress((FIXTURES / "polls.tar.xz").read_bytes())))


def fill(store, polls: list[Poll], at: int | None = None) -> None:
    """A store as the collector and the timetable download leave it."""
    for op in OPS:
        body = (FIXTURES / f"{op}.zip").read_bytes()
        timetable.add_version(store, op, body, at or polls[0].started)
    for poll in polls:
        bundle.write_raw(store, [poll])


def build(store, tmp_path, now: float, day: date = DAY, partial: bool = True):
    con = stage.connect(tmp_path)
    result = build_day(con, store, day, now, include_partial=partial)
    return con, result


def table(store, name: str, day: date = DAY) -> list[dict]:
    import duckdb

    con = duckdb.connect()
    path = store.root / day_table_key(name, day)
    cur = con.execute(f"SELECT * FROM read_parquet('{path}')")
    names = [d[0] for d in cur.description]
    return [dict(zip(names, row, strict=True)) for row in cur.fetchall()]


@pytest.fixture(scope="session")
def now(polls) -> int:
    return polls[-1].started


@pytest.fixture(scope="session")
def built(polls, now, tmp_path_factory) -> LocalStore:
    """The fixture's polls rolled up once, with the site's files. Read only."""
    from busontime.publish import publish

    store = LocalStore(tmp_path_factory.mktemp("store"))
    fill(store, polls)
    con, _ = build(store, tmp_path_factory.mktemp("tmp"), now)
    publish(con, store, DAY, DAY)
    return store


def csv_rows(op: str, name: str) -> list[dict]:
    """Timetable rows read without any of the project's code."""
    with zipfile.ZipFile(FIXTURES / f"{op}.zip") as z:
        return list(csv.DictReader(io.StringIO(z.read(f"{name}.txt").decode("utf-8-sig"))))


@pytest.fixture(scope="session")
def scheduled() -> dict[tuple[str, str, int], int]:
    """(op, trip, stop number) -> seconds after midnight."""
    out = {}
    for op in OPS:
        for r in csv_rows(op, "stop_times"):
            h, m, s = map(int, r["departure_time"].split(":"))
            out[op, r["trip_id"], int(r["stop_sequence"])] = h * 3600 + m * 60 + s
    return out
