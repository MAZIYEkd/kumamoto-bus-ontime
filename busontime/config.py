"""Operators, feed addresses and the service-day clock."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

# Japan has no daylight saving, so a fixed offset is enough. It also keeps the Lambdas
# independent of a tz database, which the slim runtime image may not have.
JST = timezone(timedelta(hours=9), "JST")

# No trip in the four timetables starts before 04:00 or ends after 27:00, so a service
# day runs from 03:00 to 03:00 and its hours are numbered 3 to 26.
ROLLOVER_HOUR = 3

BASE_URL = "https://km.bus-vision.jp"
KINDS = ("trip_update", "vpos_update")


@dataclass(frozen=True)
class Operator:
    id: str
    ja: str
    en: str
    url: str


# Names and links as the open-data page asks for them.
OPERATORS = {
    op.id: op
    for op in (
        Operator(
            "sankobus", "九州産交バス", "Kyushu Sanko Bus", "https://www.kyusanko.co.jp/sankobus"
        ),
        Operator(
            "toshibus", "熊本都市バス", "Kumamoto Toshi Bus", "https://www.kumamoto-toshibus.co.jp"
        ),
        Operator(
            "dentetsu",
            "熊本電鉄バス",
            "Kumamoto Dentetsu Bus",
            "https://www.kumamotodentetsu.co.jp/bus",
        ),
        Operator("kumabus", "熊本バス", "Kumamoto Bus", "https://www.kuma-bus.co.jp"),
    )
}


def realtime_url(op: str, kind: str) -> str:
    return f"{BASE_URL}/realtime/{op}_{kind}.bin"


def timetable_url(op: str) -> str:
    return f"{BASE_URL}/gtfs/{op}/gtfsFeed"


def service_date(ts: float) -> date:
    """The service day an instant belongs to (00:30 still belongs to the day before)."""
    return (datetime.fromtimestamp(ts, JST) - timedelta(hours=ROLLOVER_HOUR)).date()


def service_hour(ts: float) -> int:
    """Hour on the service-day clock: 3 to 26, so 01:15 at night is hour 25."""
    local = datetime.fromtimestamp(ts, JST)
    return local.hour if local.hour >= ROLLOVER_HOUR else local.hour + 24


def day_start(day: date) -> int:
    """Epoch second that GTFS times of this service date count from.

    GTFS says "noon minus 12 hours". Without daylight saving that is midnight.
    """
    return int(datetime(day.year, day.month, day.day, tzinfo=JST).timestamp())


def hour_end(day: date, hour: int) -> int:
    return day_start(day) + (hour + 1) * 3600
