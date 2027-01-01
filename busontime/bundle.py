"""The raw layer: what the feeds sent, byte for byte.

One poll is a `poll.json` (when, which feeds answered, how long it took) plus the bytes of
every feed that answered. The collector writes one .tar.gz per minute under raw/. Once an
hour is over the rollup packs its polls into one .tar.xz under archive/. Consecutive polls
are nearly identical, so the xz file is about a tenth of the size, and the minute files can
expire. Both hold the same members, so one reader does for both, and plain `tar` can open
them.
"""

from __future__ import annotations

import gzip
import io
import json
import lzma
import tarfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from .config import service_date, service_hour
from .storage import Store

STAMP = "%Y%m%dT%H%M%SZ"


@dataclass
class Poll:
    """One round over the feeds."""

    started: int
    feeds: list[dict]  # op, kind, ok, bytes, seconds and, on failure, error
    data: dict[str, bytes] = field(default_factory=dict)  # "sankobus_trip_update" -> protobuf

    @property
    def stamp(self) -> str:
        return datetime.fromtimestamp(self.started, UTC).strftime(STAMP)


def parse_stamp(stamp: str) -> int:
    return int(datetime.strptime(stamp, STAMP).replace(tzinfo=UTC).timestamp())


def raw_prefix(day: date) -> str:
    return f"raw/date={day.isoformat()}/"


def raw_key(started: int) -> str:
    stamp = datetime.fromtimestamp(started, UTC).strftime(STAMP)
    return f"{raw_prefix(service_date(started))}{stamp}.tar.gz"


def archive_key(day: date, hour: int) -> str:
    return f"archive/date={day.isoformat()}/hour={hour:02d}.tar.xz"


def _tar(polls: Iterable[Poll]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for poll in polls:
            index = {"started": poll.started, "feeds": poll.feeds}
            members = {"poll.json": json.dumps(index, sort_keys=True).encode()}
            members |= {f"{name}.bin": body for name, body in sorted(poll.data.items())}
            for name, body in members.items():
                info = tarfile.TarInfo(f"{poll.stamp}/{name}")
                info.size = len(body)
                info.mtime = poll.started
                tar.addfile(info, io.BytesIO(body))
    return buf.getvalue()


def _untar(data: bytes) -> Iterator[Poll]:
    found: dict[str, dict[str, bytes]] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar:
        for info in tar:
            stamp, _, name = info.name.partition("/")
            found.setdefault(stamp, {})[name] = tar.extractfile(info).read()
    for members in found.values():
        index = json.loads(members.pop("poll.json"))
        yield Poll(
            index["started"],
            index["feeds"],
            {name.removesuffix(".bin"): body for name, body in members.items()},
        )


def write_raw(store: Store, polls: list[Poll]) -> tuple[str, int]:
    key = raw_key(polls[0].started)
    body = gzip.compress(_tar(polls), compresslevel=6, mtime=0)
    store.put(key, body, content_type="application/gzip")
    return key, len(body)


def read_raw(store: Store, keys: Iterable[str]) -> Iterator[Poll]:
    for key in keys:
        yield from _untar(gzip.decompress(store.get(key)))


def raw_keys_by_hour(store: Store, day: date) -> dict[int, list[str]]:
    hours: dict[int, list[str]] = {}
    for key in store.list(raw_prefix(day)):
        stamp = key.rpartition("/")[2].removesuffix(".tar.gz")
        hours.setdefault(service_hour(parse_stamp(stamp)), []).append(key)
    return hours


# The dictionary has to span several polls for the repetition between them to count. One
# poll is 0.3 MB on a holiday and under 1 MB on a weekday.
_XZ = [{"id": lzma.FILTER_LZMA2, "preset": 1, "dict_size": 32 << 20}]


def write_archive(store: Store, day: date, hour: int, polls: list[Poll]) -> int:
    body = lzma.compress(_tar(polls), format=lzma.FORMAT_XZ, filters=_XZ)
    store.put(archive_key(day, hour), body, content_type="application/x-xz")
    return len(body)


def read_archive(store: Store, day: date, hour: int) -> list[Poll]:
    return list(_untar(lzma.decompress(store.get(archive_key(day, hour)))))


def archived_hours(store: Store, day: date) -> set[int]:
    prefix = f"archive/date={day.isoformat()}/hour="
    return {int(k.removeprefix(prefix).removesuffix(".tar.xz")) for k in store.list(prefix)}
