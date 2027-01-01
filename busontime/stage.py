"""One hour of polls as four small Parquet files, holding changes only.

An hour that is over never changes, so it is parsed once. The hourly run then reads these
files instead of the day's 1,440 raw objects.
"""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

import duckdb

from .parse import HourRows
from .storage import Store

TABLES = {
    "polls": "polled_at BIGINT, op VARCHAR, kind VARCHAR, ok BOOLEAN, header_at BIGINT",
    "trips": "service_date DATE, op VARCHAR, trip_id VARCHAR, bus VARCHAR, first_seen BIGINT,"
    " last_seen BIGINT",
    "passed": "service_date DATE, op VARCHAR, trip_id VARCHAR, seq SMALLINT, passed_at BIGINT,"
    " stop_id VARCHAR, delay_s INTEGER, first_seen BIGINT, last_seen BIGINT",
    "predicted": "service_date DATE, op VARCHAR, trip_id VARCHAR, seq SMALLINT,"
    " minutes_ahead SMALLINT, said_at BIGINT, predicted_at BIGINT",
    "vehicles": "service_date DATE, op VARCHAR, trip_id VARCHAR, sent_at BIGINT, seq SMALLINT,"
    " lat DOUBLE, lon DOUBLE, speed_mps DOUBLE, first_seen BIGINT",
}


def connect(tmp: Path, memory_mb: int = 700, threads: int = 2) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(
        config={
            "memory_limit": f"{memory_mb}MB",
            "threads": threads,
            "temp_directory": str(tmp / "spill"),
            # Nothing may be downloaded at run time.
            "autoinstall_known_extensions": False,
        }
    )
    return con


def write_parquet(con: duckdb.DuckDBPyConnection, query: str, path: Path) -> bytes:
    """Run the query into a Parquet file. The query must end in a complete ORDER BY: the
    same rows then always give the same bytes."""
    con.execute(f"COPY ({query}) TO '{path}' (FORMAT parquet, COMPRESSION zstd)")
    return path.read_bytes()


def stage_key(day: date, hour: int, table: str) -> str:
    return f"stage/date={day.isoformat()}/hour={hour:02d}/{table}.parquet"


def rows_to_parquet(
    con: duckdb.DuckDBPyConnection, rows: HourRows, folder: Path
) -> dict[str, bytes]:
    """The rows travel through a CSV file, which DuckDB reads natively. That spares the
    Lambda package pandas and pyarrow (150 MB)."""
    folder.mkdir(parents=True, exist_ok=True)
    files = {}
    for table, schema in TABLES.items():
        raw = folder / f"{table}.csv"
        with raw.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(getattr(rows, table))
        columns = ", ".join(
            f"'{name}': '{kind}'" for name, kind in (c.split() for c in schema.split(","))
        )
        query = f"SELECT * FROM read_csv('{raw}', header=false, columns={{{columns}}}) ORDER BY ALL"
        files[table] = write_parquet(con, query, folder / f"{table}.parquet")
        raw.unlink()
    return files


def save(store: Store, day: date, hour: int, files: dict[str, bytes]) -> None:
    for table, body in files.items():
        store.put(stage_key(day, hour, table), body)


def staged_hours(store: Store, day: date) -> set[int]:
    """Hours with all their files (a run may have been cut off half-way)."""
    found: dict[int, int] = {}
    for key in store.list(f"stage/date={day.isoformat()}/"):
        hour = int(key.split("/hour=")[1][:2])
        found[hour] = found.get(hour, 0) + 1
    return {hour for hour, n in found.items() if n == len(TABLES)}
