"""Bring a folder of single-feed snapshots into the raw layer.

The first days were collected by a small script, before there was a cloud side. It wrote
`{op}_{kind}_{UTC stamp}.bin.gz` whenever a feed's bytes had changed, and one line per
request to polls.csv (epoch,op,kind,status,bytes,is_new,seconds).
"""

from __future__ import annotations

import csv
import gzip
from pathlib import Path

from google.transit import gtfs_realtime_pb2

from . import timetable
from .bundle import Poll, parse_stamp, raw_key, write_raw
from .config import KINDS, OPERATORS
from .storage import NotFound, Store


def _snapshots(folder: Path) -> dict[tuple[str, str], list[tuple[int, Path]]]:
    found: dict[tuple[str, str], list[tuple[int, Path]]] = {}
    for path in sorted(folder.glob("*.bin.gz")):
        name, _, stamp = path.name.removesuffix(".bin.gz").rpartition("_")
        op, _, kind = name.partition("_")
        if op in OPERATORS and kind in KINDS:
            found.setdefault((op, kind), []).append((parse_stamp(f"{stamp}Z"), path))
    return found


def import_folder(store: Store, folder: Path) -> tuple[int, int]:
    """Returns (polls in the folder, polls that were new to the store)."""
    snapshots = _snapshots(folder)
    rounds: list[list[dict]] = []
    with (folder / "polls.csv").open(newline="") as f:
        for row in csv.DictReader(f, ("epoch", "op", "kind", "status", "bytes", "new", "seconds")):
            # A line may be half written while the script is running.
            if row["op"] not in OPERATORS or row["kind"] not in KINDS or not row["seconds"]:
                continue
            row["epoch"] = float(row["epoch"])
            if not rounds or row["epoch"] - rounds[-1][0]["epoch"] > 15:
                rounds.append([])
            rounds[-1].append(row)
    added = 0
    for rows in rounds:
        started = int(rows[0]["epoch"])
        try:
            store.get(raw_key(started))
            continue
        except NotFound:
            pass
        feeds, data = [], {}
        for row in rows:
            op, kind = row["op"], row["kind"]
            feed = {"op": op, "kind": kind, "ok": False, "seconds": float(row["seconds"])}
            # Unchanged bytes were not stored again, so take the newest file up to this poll.
            files = [p for at, p in snapshots.get((op, kind), []) if at <= row["epoch"] + 1]
            if row["status"] == "ok" and files:
                body = gzip.decompress(files[-1].read_bytes())
                msg = gtfs_realtime_pb2.FeedMessage()
                msg.ParseFromString(body)
                feed |= {"ok": True, "bytes": len(body), "header": msg.header.timestamp}
                data[f"{op}_{kind}"] = body
            else:
                feed["error"] = row["status"]
            feeds.append(feed)
        write_raw(store, [Poll(started, feeds, data)])
        added += 1
    return len(rounds), added


def import_timetables(store: Store, folder: Path) -> list[str]:
    """Take {op}.zip files. Their modification time stands for the time of download."""
    new = []
    for op in OPERATORS:
        path = folder / f"{op}.zip"
        if path.is_file() and timetable.add_version(
            store, op, path.read_bytes(), int(path.stat().st_mtime)
        ):
            new.append(op)
    return new
