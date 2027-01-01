"""From the days' tables to the small JSON files the site and the API read.

    site/data/lines.json        every line with its destinations
    site/data/stops.json        every stop with the lines that call there
    site/data/line/{id}.json    one line: usual lateness by stop and hour, and its timetable
    site/data/days.json         per day and operator: coverage, totals, checks of the method
    serve/places/{nn}.json.gz   single passings by stop, for the API's transfer question

Only files whose content changed are written.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import tempfile
from collections import Counter, defaultdict
from collections.abc import Iterator
from datetime import date, timedelta
from importlib import resources
from pathlib import Path

import duckdb

from .config import OPERATORS
from .rollup import day_table_key, sql
from .storage import NotFound, Store, put_if_changed
from .transfer import bucket_key

WINDOW_DAYS = 56
# How far ahead to look for a day of each timetable kind.
LOOKAHEAD_DAYS = 14

SOURCES = {"feed": 1, "vehicle": 2, "feed_0": 3, "carried": 4}


def line_id(line: str) -> str:
    """URL-safe id of a line: "sankobus/L6-3/T2-1" -> "sankobus.L6-3.T2-1"."""
    op, _, rest = line.partition("/")
    if re.fullmatch(r"[A-Za-z0-9/~-]+", rest):
        return f"{op}.{rest.replace('/', '.').replace('~', '_')}"
    return f"{op}.x{hashlib.sha1(rest.encode(), usedforsecurity=False).hexdigest()[:8]}"


def dest_id(dest: str) -> str:
    return hashlib.sha1(dest.encode(), usedforsecurity=False).hexdigest()[:6]


def _dump(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def _natural(text: str) -> list:
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", text) if p]


def merge_orders(patterns: list[tuple[list, int]]) -> list:
    """One stop order for a direction whose trips do not all call at the same stops.

    Starts from the most common pattern and slots the other patterns' extra stops in after
    the stop they follow.
    """
    merged: list = []
    for stops, _ in sorted(patterns, key=lambda p: (-p[1], -len(p[0]), p[0])):
        at = 0
        known = {s: i for i, s in enumerate(merged)}
        for stop in stops:
            if stop in known:
                at = max(at, merged.index(stop) + 1)
            else:
                merged.insert(at, stop)
                known[stop] = at
                at += 1
    return merged


def _load_window(con, store: Store, day: date, window_days: int, tmp: Path) -> list[str]:
    """window_events, window_coverage, ... over the last days that have tables."""
    first = day - timedelta(days=window_days - 1)
    found = []
    for table in ("stop_events", "predictions", "coverage", "method_check"):
        folder = tmp / table
        folder.mkdir()
        for key in store.list(f"tables/{table}/date="):
            name = key.rpartition("date=")[2]
            if first <= date.fromisoformat(name.removesuffix(".parquet")) <= day:
                (folder / name).write_bytes(store.get(key))
                if table == "coverage":
                    found.append(name.removesuffix(".parquet"))
    if not found:
        raise NotFound(day_table_key("coverage", day))
    for view, table in (
        ("window_events", "stop_events"),
        ("window_predictions", "predictions"),
        ("window_coverage", "coverage"),
        ("window_checks", "method_check"),
    ):
        con.execute(
            f"CREATE OR REPLACE VIEW {view} AS "
            f"SELECT * FROM read_parquet('{tmp}/{table}/*.parquet')"
        )
    return found


def _load_typical_days(con, found: list[str], today: date) -> None:
    """Fill `scheduled` with one day per operator and timetable kind: the next one to come,
    or if there is none (New Year's timetable in February) the last one measured."""
    ahead = {today + timedelta(days=i) for i in range(LOOKAHEAD_DAYS + 1)}
    con.execute("CREATE OR REPLACE TABLE days (service_date DATE)")
    con.executemany(
        "INSERT INTO days VALUES (?)",
        [[d] for d in sorted(ahead | {date.fromisoformat(d) for d in found})],
    )
    sql(con, "active_services")
    con.execute(
        f"""
        DELETE FROM active_services a WHERE NOT EXISTS (
            SELECT 1 FROM (
                SELECT op, day_type,
                       coalesce(min(service_date) FILTER (WHERE service_date >= DATE '{today}'),
                                max(service_date)) AS service_date
                FROM day_types GROUP BY ALL
            ) f WHERE f.op = a.op AND f.service_date = a.service_date
        )
        """
    )
    sql(con, "scheduled")


def _rows(con, query: str) -> list[dict]:
    cur = con.execute(query)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, row, strict=True)) for row in cur.fetchall()]


class _Names:
    """Official names: Japanese from stops.txt, English and kana from translations.txt."""

    def __init__(self, con):
        self.other = {
            (text, lang): other
            for text, lang, other in con.execute(
                "SELECT trans_id, lang, min(translation) FROM gtfs_translations GROUP BY ALL"
            ).fetchall()
        }
        self.stop = dict(
            con.execute(
                "SELECT split_part(stop_id, '_', 1), min(stop_name) FROM gtfs_stops GROUP BY 1"
            ).fetchall()
        )

    def en(self, text: str) -> str:
        return self.other.get((text, "en"), text)

    def kana(self, text: str) -> str:
        return self.other.get((text, "ja-Hrkt"), "")


CELL = "n, median_s, p90_s, n_late_5min, n_early_1min, n_zero, n_trips, n_days"


def _lines(con, names: _Names) -> tuple[list[dict], dict[str, dict]]:
    """(index entries, line id -> line file) for everything in the current timetables."""
    patterns = _rows(
        con,
        """
        WITH trips AS (
            SELECT op, line, dest, service_date, trip_id,
                   list((stop_id, visit) ORDER BY seq) AS stops
            FROM scheduled GROUP BY ALL
        )
        SELECT op, line, dest, stops, count(*) AS n FROM trips GROUP BY ALL
        ORDER BY op, line, dest, n DESC, stops
        """,
    )
    times = defaultdict(list)
    for *key, minutes in con.execute(
        """
        SELECT s.op, s.line, s.dest, d.day_type, s.service_date, s.stop_id, s.visit,
               list(DISTINCT ((s.due_at + 9 * 3600 - epoch(s.service_date)::BIGINT) // 60)::INTEGER)
        FROM scheduled s JOIN day_types d USING (op, service_date)
        GROUP BY ALL
        """
    ).fetchall():
        op, line, dest, day_type, when, stop_id, visit = key
        times[op, line, dest, day_type, when].append(((stop_id, visit), sorted(minutes)))
    kinds = defaultdict(list)
    for op, line, dest, day_type, when in sorted(times):
        kinds[op, line, dest].append((day_type, when))
    cells = defaultdict(dict)
    for op, line, dest, day_type, stop_id, visit, hour, *cell in con.execute(
        f"SELECT op, line, dest, day_type, stop_id, visit, hour, {CELL} FROM lateness"
    ).fetchall():
        stop = (stop_id, visit) if stop_id else None
        cells[op, line, dest][day_type, stop, hour] = cell
    meta = {
        (op, line): (code, parent)
        for op, line, code, parent in con.execute(
            "SELECT op, line, max(code), min(parent) FROM routes GROUP BY ALL"
        ).fetchall()
    }

    by_line = defaultdict(lambda: defaultdict(list))
    for p in patterns:
        by_line[p["op"], p["line"]][p["dest"]].append((p["stops"], p["n"]))

    index, files = [], {}
    for (op, line), dests in by_line.items():
        code, parent = meta[op, line]
        ident = line_id(line)
        # The line's ends, as a name for lines without a number.
        most_common = max(
            (p for ps in dests.values() for p in ps), key=lambda p: (p[1], len(p[0]), p[0])
        )[0]
        ends = [names.stop[s[0].split("_")[0]] for s in (most_common[0], most_common[-1])]
        dirs = []
        for dest, pats in sorted(dests.items(), key=lambda d: (-sum(n for _, n in d[1]), d[0])):
            order = merge_orders(pats)
            stops = []
            for stop_id, visit in order:
                ja = names.stop[stop_id.split("_")[0]]
                stops.append([stop_id, visit, ja, names.en(ja)])
            mine = cells.get((op, line, dest), {})
            types = {}
            for day_type, when in kinds[op, line, dest]:
                at = dict(times[op, line, dest, day_type, when])
                grid = []
                for stop in order:
                    row = {h: c for (t, s, h), c in mine.items() if t == day_type and s == stop}
                    whole = row.pop(None, None)
                    grid.append({"all": whole, "hours": dict(sorted(row.items()))})
                line_row = {h: c for (t, s, h), c in mine.items() if t == day_type and s is None}
                types[day_type] = {
                    "timetable_of": when.isoformat(),
                    "all": line_row.pop(None, None),
                    "hours": dict(sorted(line_row.items())),
                    "grid": grid,
                    "times": [at.get(stop, []) for stop in order],
                }
            dirs.append(
                {
                    "id": dest_id(dest),
                    "ja": dest,
                    "en": names.en(dest),
                    "stops": stops,
                    "types": types,
                }
            )
        entry = {
            "id": ident,
            "op": op,
            "code": code,
            # Sanko's parent routes are bare numbers, which mean nothing to a rider.
            "name": "" if re.fullmatch(r"\d+", parent) else parent,
            "ends": ends,
            "ends_en": [names.en(e) for e in ends],
        }
        files[ident] = {**entry, "dirs": dirs}
        index.append(
            {
                **entry,
                "n": sum(c["all"][0] for d in dirs for c in d["types"].values() if c["all"]),
                "dirs": [[d["id"], d["ja"], d["en"]] for d in dirs],
            }
        )
    order = list(OPERATORS)
    index.sort(key=lambda e: (not e["code"], _natural(e["code"]), order.index(e["op"]), e["id"]))
    return index, files


def _stops(con, names: _Names, index: list[dict]) -> list[list]:
    """[[place, ja, en, kana, [[line, direction], ...]], ...] with positions in lines.json."""
    where = {
        (e["op"], e["id"], d[0]): (i, j)
        for i, e in enumerate(index)
        for j, d in enumerate(e["dirs"])
    }
    calls = defaultdict(set)
    for place, op, line, dest in con.execute(
        "SELECT DISTINCT place, op, line, dest FROM scheduled"
    ).fetchall():
        calls[place].add(where[op, line_id(line), dest_id(dest)])
    out = []
    for place, lines in sorted(calls.items()):
        ja = names.stop[place]
        out.append([place, ja, names.en(ja), names.kana(ja), [list(x) for x in sorted(lines)]])
    return out


def _days(con, found: list[str]) -> dict:
    days: dict[str, dict] = {}
    notes = json.loads(resources.files("busontime").joinpath("day_notes.json").read_text("utf-8"))
    for row in _rows(con, "SELECT * FROM operator_days ORDER BY service_date, op"):
        when = row.pop("service_date").isoformat()
        day = days.setdefault(when, {"date": when, "note": notes.get(when), "operators": {}})
        day["operators"][row.pop("op")] = row
    checks = _rows(
        con,
        """
        SELECT name, sum(n)::BIGINT AS n, sum(n_equal)::BIGINT AS n_equal,
               sum(n_within_5s)::BIGINT AS n_within_5s, sum(n_within_60s)::BIGINT AS n_within_60s
        FROM window_checks GROUP BY name ORDER BY name
        """,
    )
    totals = _rows(
        con,
        """
        SELECT op, count(*) AS n, count(DISTINCT (service_date, trip_id)) AS n_trips,
               quantile_cont(late_s, 0.5)::INTEGER AS median_s,
               quantile_cont(late_s, 0.9)::INTEGER AS p90_s,
               count(*) FILTER (WHERE late_s >= 300) AS n_late_5min,
               count(*) FILTER (WHERE late_s <= -60) AS n_early_1min,
               count(*) FILTER (WHERE source = 'vehicle') AS n_vehicle,
               count(*) FILTER (WHERE source = 'feed_0') AS n_zero
        FROM window_events WHERE source IN ('feed', 'vehicle', 'feed_0')
        GROUP BY ROLLUP (op) ORDER BY op NULLS FIRST
        """,
    )
    return {
        "from": found[0],
        "to": found[-1],
        "days": list(days.values()),
        "totals": {t.pop("op") or "all": t for t in totals},
        "checks": {c.pop("name"): c for c in checks},
        "display": _rows(con, "SELECT * FROM display_errors ORDER BY op, minutes_ahead"),
    }


def _places(con, found: list[str]) -> Iterator[tuple[str, dict]]:
    """Single passings by stop, a hundredth of the stops at a time to keep memory flat.

    Columns instead of rows, which halves the size.
    """
    con.execute("CREATE OR REPLACE TABLE window_days (service_date DATE, i INTEGER)")
    con.executemany("INSERT INTO window_days VALUES (?, ?)", [[d, i] for i, d in enumerate(found)])
    codes = " ".join(f"WHEN '{name}' THEN {code}" for name, code in SOURCES.items())
    con.execute(
        f"""
        CREATE OR REPLACE TABLE passings AS
        SELECT right(e.place, 2) AS bucket, e.place, e.op, e.line, e.dest, w.i AS day,
               ((e.due_at + 9 * 3600 - epoch(e.service_date)::BIGINT) // 60)::INTEGER AS due,
               e.late_s AS late,
               CASE e.source {codes} ELSE
                   -- 0: the trip was not seen in the feed. 5: it ran, but no time for this stop.
                   -- 6: nobody was watching, or it is still to come. Kept, so that the bus
                   --    before it is not taken for a connection that it was not.
                   CASE WHEN e.seen THEN 5 WHEN e.watched THEN 0 ELSE 6 END
               END AS source,
               e.can_alight::INTEGER + 2 * e.can_board::INTEGER AS use,
               row_number() OVER (ORDER BY w.i, e.due_at, e.op, e.trip_id, e.seq) AS position
        FROM window_events e JOIN window_days w USING (service_date)
        WHERE (e.op, e.line, e.dest, e.place) IN (
            SELECT (op, line, dest, place) FROM window_events WHERE seen OR watched
        )
        ORDER BY bucket
        """
    )
    types: dict[str, dict] = defaultdict(dict)
    for when, op, day_type in con.execute(
        "SELECT service_date, op, day_type FROM window_coverage"
    ).fetchall():
        types[when.isoformat()][op] = day_type
    days = [{"date": d, "types": dict(sorted(types[d].items()))} for d in found]
    fields = ("day", "due", "late", "source", "use")
    lists = ", ".join(f"list({f} ORDER BY position)" for f in fields)
    buckets = con.execute("SELECT DISTINCT bucket FROM passings ORDER BY bucket").fetchall()
    for (bucket,) in buckets:
        places: dict[str, dict] = {}
        for place, op, line, dest, *columns in con.execute(
            f"SELECT place, op, line, dest, {lists} FROM passings WHERE bucket = ?"
            " GROUP BY place, op, line, dest ORDER BY place, op, line, dest",
            [bucket],
        ).fetchall():
            group = {"op": op, **dict(zip(fields, columns, strict=True))}
            places.setdefault(place, {})[f"{line_id(line)}:{dest_id(dest)}"] = group
        yield bucket_key(bucket), {"days": days, "places": places}


def publish(
    con: duckdb.DuckDBPyConnection,
    store: Store,
    day: date,
    today: date,
    window_days: int = WINDOW_DAYS,
) -> Counter:
    """Files for the days up to `day`. Needs its gtfs_* tables, which build_day leaves behind."""
    done = Counter()

    def put(key: str, body: bytes, content_type: str = "application/json") -> None:
        headers = {"content_type": content_type}
        if key.startswith("site/"):
            headers["cache_control"] = "public, max-age=300"
        done["written" if put_if_changed(store, key, body, **headers) else "unchanged"] += 1

    with tempfile.TemporaryDirectory(prefix="publish-") as folder:
        found = _load_window(con, store, day, window_days, Path(folder))
        _load_typical_days(con, found, today)
        sql(con, "lateness")
        sql(con, "operator_days")
        names = _Names(con)
        index, files = _lines(con, names)
        period = {"from": found[0], "to": found[-1], "days": len(found)}
        put("site/data/lines.json", _dump({"period": period, "lines": index}))
        put("site/data/stops.json", _dump(_stops(con, names, index)))
        put("site/data/days.json", _dump(_days(con, found)))
        for ident, body in files.items():
            put(f"site/data/line/{ident}.json", _dump({**body, "period": period}))
        for key, bucket in _places(con, found):
            put(key, gzip.compress(_dump(bucket), 6, mtime=0), "application/gzip")
    return done
