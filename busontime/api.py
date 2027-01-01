"""The read-only JSON API. `respond` is plain Python, `handler` in handlers.py wraps it.

    GET /api/lines                     every line with its destinations
    GET /api/lines/{id}                one line by stop and hour
    GET /api/transfer?stop=&from=&to=&minutes=[&walk=][&day=]
    GET /api/status                    what has been collected so far

`from` and `to` are "{line id}:{direction id}", both as given by /api/lines.
"""

from __future__ import annotations

import gzip
import json
import re
from functools import lru_cache

from .storage import NotFound, Store
from .transfer import bucket_key, missed_transfer

DAY_TYPES = ("weekday", "saturday", "holiday", "special")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code = status, code


def _int(query: dict, name: str, default: int | None, low: int, high: int) -> int:
    raw = query.get(name)
    if raw is None and default is not None:
        return default
    if raw is None or not re.fullmatch(r"\d{1,4}", raw) or not low <= int(raw) <= high:
        raise ApiError(400, "bad_parameter", f"{name} must be a whole number, {low} to {high}")
    return int(raw)


def _bucket(store: Store, key: str) -> dict:
    return json.loads(gzip.decompress(store.get(key)))


class Api:
    def __init__(self, store: Store):
        self.store = store
        # A warm Lambda answers follow-up questions about the same stop from memory. The
        # CloudFront cache in front hides changes for five minutes anyway.
        self._cached_bucket = lru_cache(maxsize=4)(lambda key, _slot: _bucket(store, key))

    def respond(self, method: str, path: str, query: dict, slot: int = 0) -> tuple[int, bytes]:
        """`slot` changes over time and thereby ends the life of cached files."""
        try:
            if method not in ("GET", "HEAD"):
                raise ApiError(405, "method_not_allowed", "this API only answers GET")
            return 200, self._route(path.rstrip("/"), query, slot)
        except ApiError as e:
            body = {"error": {"code": e.code, "message": str(e)}}
            return e.status, json.dumps(body, ensure_ascii=False).encode()

    def _route(self, path: str, query: dict, slot: int) -> bytes:
        if path == "/api/lines":
            return self._file("site/data/lines.json")
        if path.startswith("/api/lines/"):
            ident = path.removeprefix("/api/lines/")
            if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", ident):
                raise ApiError(404, "unknown_line", "no such line")
            return self._file(f"site/data/line/{ident}.json", "unknown_line", "no such line")
        if path == "/api/transfer":
            return json.dumps(self._transfer(query, slot), ensure_ascii=False).encode()
        if path == "/api/status":
            return self._file("site/data/days.json")
        raise ApiError(404, "not_found", "no such address")

    def _file(self, key: str, code="no_data", message="nothing has been collected yet") -> bytes:
        try:
            return self.store.get(key)
        except NotFound:
            raise ApiError(404, code, message) from None

    def _transfer(self, query: dict, slot: int) -> dict:
        place = query.get("stop", "")
        if not re.fullmatch(r"\d{1,8}", place):
            raise ApiError(400, "bad_parameter", "stop must be a stop number, such as 100002")
        minutes = _int(query, "minutes", None, 0, 60)
        walk = _int(query, "walk", 1, 0, 30)
        day_type = query.get("day")
        if day_type is not None and day_type not in DAY_TYPES:
            raise ApiError(400, "bad_parameter", f"day must be one of {', '.join(DAY_TYPES)}")
        for name in ("from", "to"):
            if not query.get(name):
                raise ApiError(400, "bad_parameter", f"{name} is missing (line id:direction id)")
        if query["from"] == query["to"]:
            raise ApiError(400, "bad_parameter", "from and to are the same line and direction")
        try:
            bucket = self._cached_bucket(bucket_key(place), slot)
        except NotFound:
            raise ApiError(404, "unknown_stop", "no observations at this stop") from None
        groups = bucket["places"].get(place)
        if groups is None:
            raise ApiError(404, "unknown_stop", "no observations at this stop")
        for name in ("from", "to"):
            if query[name] not in groups:
                raise ApiError(404, "unknown_line", f"{name}: this line was not observed here")
        a, b = groups[query["from"]], groups[query["to"]]
        days = {
            i
            for i, d in enumerate(bucket["days"])
            if day_type is None or d["types"].get(a["op"]) == day_type
        }
        dates = [d["date"] for d in bucket["days"]]
        return {
            "stop": place,
            "from": query["from"],
            "to": query["to"],
            "minutes": minutes,
            "walk": walk,
            "day": day_type,
            "period": {"from": dates[0], "to": dates[-1]},
            **missed_transfer(a, b, days, minutes, walk * 60),
        }
