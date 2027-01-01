"""One rollup run, shared by the Lambda and the command line."""

from __future__ import annotations

import resource
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

from . import publish, rollup, stage, timetable
from .collect import http_get
from .config import OPERATORS, service_date, service_hour, timetable_url
from .storage import NotFound, Store


def refresh_timetables(store: Store, now: float, get=http_get) -> dict[str, str]:
    """Fetch the four timetables. One that fails keeps its last version."""
    out = {}
    for op in OPERATORS:
        try:
            new = timetable.add_version(store, op, get(timetable_url(op), timeout=60), int(now))
            out[op] = "new" if new else "same"
        except Exception as e:  # a broken zip or a server error must not stop the rollup
            out[op] = f"{type(e).__name__}: {e}"[:200]
    return out


def _has_site_data(store: Store) -> bool:
    try:
        return bool(store.get("site/data/lines.json"))
    except NotFound:
        return False


def run_rollup(
    store: Store,
    now: float,
    tmp: Path,
    final: bool = False,
    day: date | None = None,
    include_partial: bool = False,
    publish_hours: set[int] | None = None,
    window_days: int = publish.WINDOW_DAYS,
    memory_mb: int = 700,
    fetch_timetables: bool = True,
) -> dict:
    """`publish_hours=None` always writes the site's files. Otherwise an hourly run does so
    only in these hours and when there are none yet, because several hundred PUTs an hour
    would cost more than all the rest. An empty set means never."""
    t0 = time.monotonic()
    day = day or (rollup.yesterday(now) if final else service_date(now))
    summary: dict = {"day": day.isoformat(), "final": final}
    known = {e["op"] for e in timetable.read_index(store)}
    if fetch_timetables and (final or known != set(OPERATORS)):
        summary["timetables"] = refresh_timetables(store, now)
    with tempfile.TemporaryDirectory(dir=tmp, prefix="duckdb-") as spill:
        con = stage.connect(Path(spill), memory_mb)
        try:
            try:
                result = rollup.build_day(con, store, day, now, include_partial)
            except NotFound as e:
                # Normal in the first hour after deployment. If the collector has stopped,
                # the stale-feed alarm says so.
                return {**summary, "skipped": e.args[0]}
            summary |= {"hours": result.hours, "parsed_hours": result.parsed_hours}
            summary["day_seconds"] = round(time.monotonic() - t0, 1)
            due = publish_hours is None or service_hour(now) in publish_hours
            if final or due or (publish_hours and not _has_site_data(store)):
                summary["files"] = dict(
                    publish.publish(con, store, day, service_date(now), window_days)
                )
        finally:
            con.close()
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    summary["seconds"] = round(time.monotonic() - t0, 1)
    summary["peak_mb"] = round(peak / (1 << 20 if sys.platform == "darwin" else 1024))
    return summary
