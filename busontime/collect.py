"""The collector: fetch every feed once, keep the bytes, report the feeds' health."""

from __future__ import annotations

import http.client
import json
import time
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2

from .bundle import Poll, write_raw
from .config import KINDS, OPERATORS, realtime_url
from .storage import Store

USER_AGENT = "kumamoto-bus-ontime (open-data history of the Kumamoto bus feeds)"
TIMEOUT_S = 8


def http_get(url: str, timeout: float = TIMEOUT_S) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _fetch_one(op: str, kind: str, get: Callable[[str], bytes]) -> tuple[dict, bytes | None]:
    """One feed. Any failure is recorded and returned, never raised: the other operators'
    data must still be stored."""
    t0 = time.monotonic()
    row = {"op": op, "kind": kind, "ok": False}
    body = None
    try:
        body = get(realtime_url(op, kind))
        # An error page with status 200 would otherwise pass for data.
        msg = gtfs_realtime_pb2.FeedMessage()
        msg.ParseFromString(body)
        row |= {"ok": True, "bytes": len(body), "header": msg.header.timestamp}
    except DecodeError:
        row |= {"error": "not a GTFS-Realtime message", "bytes": len(body or b"")}
        body = None
    except (OSError, http.client.HTTPException) as e:
        row["error"] = f"{type(e).__name__}: {e}"[:200]
    row["seconds"] = round(time.monotonic() - t0, 2)
    return row, body


def poll_feeds(
    get: Callable[[str], bytes] = http_get, now: Callable[[], float] = time.time
) -> Poll:
    started = int(now())
    feeds = [(op, kind) for op in OPERATORS for kind in KINDS]
    with ThreadPoolExecutor(len(feeds)) as pool:
        results = list(pool.map(lambda f: _fetch_one(*f, get), feeds))
    data = {f"{row['op']}_{row['kind']}": body for row, body in results if body is not None}
    return Poll(started, [row for row, _ in results], data)


def collect(
    store: Store,
    polls_per_run: int = 1,
    spacing_s: int = 30,
    get: Callable[[str], bytes] = http_get,
    now: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Poll once (or a few times, spaced out) and store the result as one object.

    The terms of use ask for no excessive polling, so the spacing never goes under 30 s.
    """
    polls = []
    for i in range(polls_per_run):
        if i:
            sleep(max(0.0, polls[0].started + i * max(30, spacing_s) - now()))
        polls.append(poll_feeds(get, now))
    key, size = write_raw(store, polls)
    last = polls[-1]
    failed = [f"{f['op']}_{f['kind']}" for p in polls for f in p.feeds if not f["ok"]]
    return {"key": key, "bytes": size, "failed": failed, "feeds": last.feeds, "at": last.started}


def metrics_line(result: dict, namespace: str = "KumaBus") -> str:
    """The run's log line, which is also its CloudWatch metrics (embedded metric format).

    FeedAge is how old the newest data of an operator's feed is. A feed that did not answer
    has no age, so the alarm treats missing data as a breach.
    """
    ages: dict[str, int] = {}
    for f in result["feeds"]:
        if f["ok"] and f["kind"] == "trip_update":
            ages[f["op"]] = max(0, result["at"] - f["header"])
    metrics = [{"Name": "FailedFeeds", "Unit": "Count"}]
    metrics += [{"Name": f"FeedAge_{op}", "Unit": "Seconds"} for op in sorted(ages)]
    line = {
        "_aws": {
            "Timestamp": result["at"] * 1000,
            "CloudWatchMetrics": [{"Namespace": namespace, "Dimensions": [[]], "Metrics": metrics}],
        },
        "event": "collected",
        "key": result["key"],
        "bytes": result["bytes"],
        "failed": result["failed"],
        "FailedFeeds": len(result["failed"]),
        **{f"FeedAge_{op}": age for op, age in ages.items()},
    }
    return json.dumps(line, ensure_ascii=False)
