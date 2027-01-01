"""From raw polls to one day's tables.

    raw polls --(once per finished hour)--> archive + stage --> the day's tables

Running it again for the same day gives byte-identical files. Nothing in them depends on
when the run happened.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from datetime import date, timedelta
from importlib import resources
from pathlib import Path

import duckdb

from . import bundle, stage, timetable
from .config import hour_end, service_date
from .parse import parse_polls
from .storage import NotFound, Store, put_if_changed

# The collector's last object of an hour has arrived by then.
GRACE_S = 120

DAY_TABLES = {
    "stop_events": "op, trip_id, seq",
    "trips": "op, trip_id",
    "predictions": "op, trip_id, seq, minutes_ahead",
    "coverage": "op",
    "method_check": "op, name",
}


@dataclass
class DayResult:
    day: date
    hours: list[int]
    parsed_hours: list[int]
    versions: dict[str, str]


def sql(con: duckdb.DuckDBPyConnection, name: str) -> None:
    con.execute(resources.files("busontime.sql").joinpath(f"{name}.sql").read_text("utf-8"))


def day_table_key(table: str, day: date) -> str:
    return f"tables/{table}/date={day.isoformat()}.parquet"


def stage_day(
    con: duckdb.DuckDBPyConnection,
    store: Store,
    day: date,
    now: float,
    include_partial: bool,
    tmp: Path,
) -> tuple[list[int], list[int]]:
    """Load the day's changes into the stage_* tables. Returns (hours used, hours parsed)."""
    raw = bundle.raw_keys_by_hour(store, day)
    archived = bundle.archived_hours(store, day)
    staged = stage.staged_hours(store, day)
    used, parsed = [], []
    for hour in sorted(set(raw) | archived):
        folder = tmp / "stage" / f"{hour:02d}"
        complete = now >= hour_end(day, hour) + GRACE_S
        if hour in archived and hour in staged:
            folder.mkdir(parents=True)
            for table in stage.TABLES:
                body = store.get(stage.stage_key(day, hour, table))
                (folder / f"{table}.parquet").write_bytes(body)
        elif hour in archived:
            polls = bundle.read_archive(store, day, hour)
            stage.save(store, day, hour, stage.rows_to_parquet(con, parse_polls(polls), folder))
            parsed.append(hour)
        elif complete or include_partial:
            polls = list(bundle.read_raw(store, raw[hour]))
            files = stage.rows_to_parquet(con, parse_polls(polls), folder)
            if complete:
                stage.save(store, day, hour, files)
                # Last, so that an interrupted run starts this hour again.
                bundle.write_archive(store, day, hour, polls)
            parsed.append(hour)
        else:
            continue
        used.append(hour)
    if not used:
        raise NotFound(f"no polls for {day}")
    for table in stage.TABLES:
        con.execute(
            f"CREATE OR REPLACE TABLE stage_{table} AS "
            f"SELECT * FROM read_parquet('{tmp}/stage/*/{table}.parquet')"
        )
    return used, parsed


def build_day(
    con: duckdb.DuckDBPyConnection,
    store: Store,
    day: date,
    now: float,
    include_partial: bool = False,
) -> DayResult:
    with tempfile.TemporaryDirectory(prefix="rollup-") as folder:
        tmp = Path(folder)
        hours, parsed = stage_day(con, store, day, now, include_partial, tmp)
        versions = timetable.load(con, store, day, tmp)
        con.execute(f"SET VARIABLE day = DATE '{day}'")
        # A finished day is judged as a whole. Today only up to what has been read.
        end = hour_end(day, 26)
        if now < end + GRACE_S:
            (last_poll,) = con.execute("SELECT max(polled_at) FROM stage_polls").fetchone()
            end = min(end, last_poll)
        con.execute(f"SET VARIABLE as_of = {end}::BIGINT")
        con.execute("CREATE OR REPLACE TABLE days AS SELECT getvariable('day') AS service_date")
        for step in (
            "active_services",
            "scheduled",
            "recorded",
            "at_stop",
            "left_by",
            "stop_events",
            "predictions",
            "coverage",
            "method_check",
        ):
            sql(con, step)
        for table, order in DAY_TABLES.items():
            body = stage.write_parquet(
                con, f"SELECT * FROM {table} ORDER BY {order}", tmp / f"{table}.parquet"
            )
            put_if_changed(store, day_table_key(table, day), body)
    return DayResult(day, hours, parsed, versions)


def days_with_raw(store: Store) -> list[date]:
    """Every day with raw polls or an archive."""
    days = set()
    for prefix in ("raw/date=", "archive/date="):
        days |= {k.removeprefix(prefix)[:10] for k in store.list(prefix)}
    return sorted(date.fromisoformat(d) for d in days)


def yesterday(now: float) -> date:
    return service_date(now) - timedelta(days=1)
