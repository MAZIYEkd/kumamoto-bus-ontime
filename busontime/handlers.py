"""Lambda entry points. Each one reads its settings from the environment."""

from __future__ import annotations

import base64
import json
import os
import time
from datetime import date
from functools import cache
from pathlib import Path

from .storage import S3Store


@cache
def _store() -> S3Store:
    return S3Store(os.environ["DATA_BUCKET"])


def collector(event, context):
    from .collect import collect, metrics_line

    result = collect(_store(), polls_per_run=int(os.environ.get("POLLS_PER_RUN", "1")))
    print(metrics_line(result))
    return {"key": result["key"], "failed": result["failed"]}


def rollup(event, context):
    """Every hour for today. At night {"final": true} closes the day before."""
    from .run import run_rollup

    now = time.time()
    summary = run_rollup(
        _store(),
        now,
        tmp=Path("/tmp"),
        final=bool(event.get("final")),
        day=date.fromisoformat(event["day"]) if event.get("day") else None,
        publish_hours={int(h) for h in os.environ.get("PUBLISH_HOURS", "").split(",") if h},
        window_days=int(os.environ.get("WINDOW_DAYS", "56")),
        memory_mb=int(os.environ.get("DUCKDB_MEMORY_MB", "700")),
    )
    print(json.dumps({"event": "rollup", **summary}, ensure_ascii=False))
    return summary


@cache
def _api():
    from .api import Api

    return Api(_store())


def api(event, context):
    """Function URL, payload format 2.0."""
    request = event["requestContext"]["http"]
    query = event.get("queryStringParameters") or {}
    # One slot is five minutes.
    status, body = _api().respond(
        request["method"], event["rawPath"], query, int(time.time() // 300)
    )
    return {
        "statusCode": status,
        "headers": {
            "content-type": "application/json; charset=utf-8",
            "cache-control": "public, max-age=300" if status == 200 else "no-store",
        },
        "body": base64.b64encode(body).decode(),
        "isBase64Encoded": True,
    }
