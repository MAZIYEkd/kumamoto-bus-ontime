"""Command line: everything the cloud side does, against a local folder."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

from . import bundle, rollup
from .importer import import_folder, import_timetables
from .run import run_rollup
from .server import serve
from .storage import LocalStore

ROOT = Path(__file__).resolve().parent.parent


def _last_poll(store: LocalStore) -> int:
    """Local runs take the newest poll as "now", so a copied folder gives the same result on
    any day."""
    newest = 0
    for day in rollup.days_with_raw(store)[-1:]:
        keys = [k for keys in bundle.raw_keys_by_hour(store, day).values() for k in keys]
        stamps = [k.rpartition("/")[2].removesuffix(".tar.gz") for k in keys]
        newest = max(map(bundle.parse_stamp, stamps), default=0)
    return newest


def _rollup(store: LocalStore, days: list[date], fetch_timetables: bool) -> None:
    now = _last_poll(store) or time.time()
    with tempfile.TemporaryDirectory(prefix="busontime-") as tmp:
        for i, day in enumerate(days):
            summary = run_rollup(
                store,
                now,
                tmp=Path(tmp),
                day=day,
                include_partial=True,
                # Only the last day's run writes the site's files.
                publish_hours=None if i == len(days) - 1 else set(),
                fetch_timetables=fetch_timetables,
            )
            print(json.dumps(summary, ensure_ascii=False))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="busontime", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def command(name: str, text: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=text, description=text)
        p.add_argument("--store", type=Path, default=Path("data"), help="local data folder")
        return p

    def serving(p: argparse.ArgumentParser) -> None:
        p.add_argument("--port", type=int, default=8000)
        p.add_argument("--web", type=Path, default=ROOT / "web" / "dist")

    p = command("local", "import a folder of snapshots, compute every day, serve the site")
    p.add_argument("snapshots", type=Path)
    p.add_argument("--timetables", type=Path, help="folder with {operator}.zip (else downloaded)")
    p.add_argument("--no-serve", action="store_true", help="stop after computing")
    serving(p)
    p = command("import", "import a folder of snapshots")
    p.add_argument("snapshots", type=Path)
    p.add_argument("--timetables", type=Path)
    p = command("rollup", "compute the tables and the site's files")
    p.add_argument("--day", type=date.fromisoformat, action="append", help="default: every day")
    p = command("collect", "poll the feeds as the Lambda does, once a minute")
    p.add_argument("--minutes", type=int, default=1, help="stop after this many polls")
    p = command("serve", "serve the site and the API")
    serving(p)
    args = parser.parse_args(argv)
    store = LocalStore(args.store)

    if args.command in ("local", "import"):
        if not (args.snapshots / "polls.csv").is_file():
            print(f"{args.snapshots} has no polls.csv", file=sys.stderr)
            return 2
        seen, new = import_folder(store, args.snapshots)
        print(f"{seen} polls in {args.snapshots}, {new} new")
        if args.timetables:
            import_timetables(store, args.timetables)
    if args.command == "collect":
        from .collect import collect, metrics_line

        for i in range(args.minutes):
            started = time.monotonic()
            print(metrics_line(collect(store)), flush=True)
            if i < args.minutes - 1:
                time.sleep(max(0, 60 - (time.monotonic() - started)))
    if args.command in ("local", "rollup"):
        days = getattr(args, "day", None) or rollup.days_with_raw(store)
        if not days:
            print(f"no polls in {args.store}", file=sys.stderr)
            return 2
        _rollup(store, days, fetch_timetables=True)
    if args.command == "serve" or (args.command == "local" and not args.no_serve):
        serve(store, args.web, args.port)
    return 0
