"""Cuts the test fixture from collected snapshots. Kept so that it can be checked and redone.

    uv run python tests/cut_fixture.py SNAPSHOT_FOLDER TIMETABLE_FOLDER

It keeps the messages of a few lines only, byte for byte as the feed sent them except for the
removed entities, and the same lines from the timetables.
"""

import csv
import io
import json
import lzma
import sys
import tempfile
import zipfile
from datetime import date
from pathlib import Path

from google.transit import gtfs_realtime_pb2

from busontime import bundle, importer
from busontime.storage import LocalStore

OUT = Path(__file__).parent / "fixtures"
UNTIL = 1798780800  # 14:20 on 1 January 2027
# Route ids without their version suffix start with these.
ROUTES = {
    "toshibus": ("B1-1：", "H3-1："),
    "kumabus": ("M1-1：", "甲佐→砥用"),
    "dentetsu": ("C3-3：",),
    # The shuttle to the Aso crater, which was not seen on this snowy day.
    "sankobus": ("AP-3：", "阿蘇山上ターミナル→→火口", "火口→→阿蘇山上ターミナル"),
}


def read(z: zipfile.ZipFile, name: str) -> list[dict]:
    return list(csv.DictReader(io.TextIOWrapper(z.open(f"{name}.txt"), "utf-8-sig", newline="")))


def write(z: zipfile.ZipFile, name: str, rows: list[dict], columns: list[str]) -> None:
    text = io.StringIO()
    out = csv.DictWriter(text, columns, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    out.writeheader()
    out.writerows(rows)
    info = zipfile.ZipInfo(f"{name}.txt", (2027, 1, 1, 0, 0, 0))
    z.writestr(info, text.getvalue(), zipfile.ZIP_DEFLATED, 9)


def cut_timetable(op: str, source: Path) -> set[str]:
    with zipfile.ZipFile(source) as z:
        t = {
            n: read(z, n)
            for n in (
                "routes", "trips", "stop_times", "stops", "calendar", "calendar_dates",
                "translations", "agency", "feed_info",
            )
        }  # fmt: skip
    columns = {n: list(rows[0]) for n, rows in t.items()}
    t["routes"] = [r for r in t["routes"] if r["route_long_name"].startswith(ROUTES[op])]
    routes = {r["route_id"] for r in t["routes"]}
    t["trips"] = [r for r in t["trips"] if r["route_id"] in routes]
    trips = {r["trip_id"] for r in t["trips"]}
    services = {r["service_id"] for r in t["trips"]}
    t["stop_times"] = [r for r in t["stop_times"] if r["trip_id"] in trips]
    stops = {r["stop_id"] for r in t["stop_times"]}
    t["stops"] = [r for r in t["stops"] if r["stop_id"] in stops]
    names = {r["stop_name"] for r in t["stops"]} | {r["trip_headsign"] for r in t["trips"]}
    t["translations"] = [r for r in t["translations"] if r["trans_id"] in names]
    for name in ("calendar", "calendar_dates"):
        t[name] = [r for r in t[name] if r["service_id"] in services]
    with zipfile.ZipFile(OUT / f"{op}.zip", "w") as z:
        for name, rows in t.items():
            write(z, name, rows, columns[name])
    return trips


def main(snapshots: Path, timetables: Path) -> None:
    OUT.mkdir(exist_ok=True)
    keep = {op: cut_timetable(op, timetables / f"{op}.zip") for op in ROUTES}
    with tempfile.TemporaryDirectory() as tmp:
        store = LocalStore(tmp)
        importer.import_folder(store, snapshots)
        polls = [
            p
            for p in bundle.read_raw(store, store.list(bundle.raw_prefix(date(2027, 1, 1))))
            if p.started < UNTIL
        ]
    for poll in polls:
        for name, body in poll.data.items():
            op = name.partition("_")[0]
            msg = gtfs_realtime_pb2.FeedMessage()
            msg.ParseFromString(body)
            for i in reversed(range(len(msg.entity))):
                ent = msg.entity[i]
                trip = ent.trip_update.trip if ent.HasField("trip_update") else ent.vehicle.trip
                if trip.trip_id not in keep[op]:
                    del msg.entity[i]
            poll.data[name] = msg.SerializeToString()
    body = lzma.compress(bundle._tar(polls), preset=9 | lzma.PRESET_EXTREME)
    (OUT / "polls.tar.xz").write_bytes(body)
    print(json.dumps({"polls": len(polls), "bytes": len(body)}))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
