"""The printed timetable (GTFS-JP), every version kept.

The operators republish it several times a year, and the trip ids in the real-time feed
carry the version's date. A day is always measured against the version that was current on
that day, also when it is recomputed months later.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from datetime import date
from pathlib import Path

import duckdb

from .config import OPERATORS, day_start
from .storage import NotFound, Store

INDEX = "timetable/index.json"
# fare_*.txt is most of the archive and not needed here.
FILES = (
    "routes",
    "trips",
    "stop_times",
    "stops",
    "calendar",
    "calendar_dates",
    "translations",
)


def _fingerprint(body: bytes) -> str:
    """Hash of the contents. The zip is packed anew for each download, so its own bytes
    can differ while the timetable is the same."""
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        listing = sorted((i.filename, i.CRC, i.file_size) for i in z.infolist())
    return hashlib.sha256(repr(listing).encode()).hexdigest()[:12]


def read_index(store: Store) -> list[dict]:
    try:
        return json.loads(store.get(INDEX))
    except NotFound:
        return []


def version_key(entry: dict) -> str:
    return f"timetable/{entry['op']}/{entry['version']}.zip"


def add_version(store: Store, op: str, body: bytes, fetched_at: int) -> bool:
    """Keep this download if its contents are new. Returns whether they were."""
    index = read_index(store)
    version = _fingerprint(body)
    mine = [e for e in index if e["op"] == op]
    if mine and mine[-1]["version"] == version:
        return False
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        missing = {f"{name}.txt" for name in FILES} - set(z.namelist())
    if missing:
        raise ValueError(f"{op}: timetable without {', '.join(sorted(missing))}")
    entry = {"op": op, "version": version, "fetched_at": fetched_at}
    store.put(version_key(entry), body, content_type="application/zip")
    index.append(entry)
    store.put(INDEX, json.dumps(index, indent=1).encode(), content_type="application/json")
    return True


def version_for(index: list[dict], op: str, day: date) -> dict | None:
    """The last version fetched before the service day was over. For days before the first
    download the first one has to do."""
    mine = sorted((e for e in index if e["op"] == op), key=lambda e: e["fetched_at"])
    current = [e for e in mine if e["fetched_at"] < day_start(day) + 27 * 3600]
    return current[-1] if current else (mine[0] if mine else None)


def load(con: duckdb.DuckDBPyConnection, store: Store, day: date, tmp: Path) -> dict[str, str]:
    """Create the gtfs_* tables (all operators together) for one day.

    Returns operator -> version used.
    """
    index = read_index(store)
    used = {}
    for op in OPERATORS:
        entry = version_for(index, op, day)
        if entry is None:
            continue
        used[op] = entry["version"]
        folder = tmp / "gtfs" / op
        folder.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(store.get(version_key(entry)))) as z:
            for name in FILES:
                # Written under our own names: entry names in a download are not trusted.
                (folder / f"{name}.txt").write_bytes(z.read(f"{name}.txt"))
    if not used:
        raise NotFound(INDEX)
    for name in FILES:
        parts = " UNION ALL BY NAME ".join(
            f"SELECT '{op}' AS op, * FROM read_csv('{tmp}/gtfs/{op}/{name}.txt',"
            " header=true, all_varchar=true, delim=',', quote='\"', escape='\"', nullstr='')"
            for op in used
        )
        con.execute(f"CREATE OR REPLACE TABLE gtfs_{name} AS {parts}")
    return used
