import gzip
import json
import urllib.error

import pytest

from busontime import bundle, importer
from busontime.collect import collect, metrics_line, poll_feeds
from busontime.config import realtime_url
from busontime.storage import LocalStore

NOW = 1798780000


@pytest.fixture
def feed(polls):
    """Stands in for the network: answers with the fixture's first poll."""
    answers = {realtime_url(*name.split("_", 1)): body for name, body in polls[0].data.items()}

    def get(url):
        body = answers[url]
        if isinstance(body, Exception):
            raise body
        return body

    get.answers = answers
    return get


def test_all_eight_feeds_end_up_in_one_object(feed, polls, tmp_path):
    store = LocalStore(tmp_path)
    result = collect(store, get=feed, now=lambda: NOW)
    assert (
        list(store.list("")) == [result["key"]] == ["raw/date=2027-01-01/20270101T050640Z.tar.gz"]
    )
    (poll,) = bundle.read_raw(store, [result["key"]])
    assert poll.data == polls[0].data and len(poll.data) == 8
    assert result["failed"] == []


@pytest.mark.parametrize(
    "failure",
    [
        urllib.error.HTTPError("u", 503, "busy", {}, None),
        TimeoutError("timed out"),
        b"<html><body>maintenance</body></html>",
    ],
)
def test_a_failing_operator_does_not_lose_the_others(feed, tmp_path, failure):
    feed.answers[realtime_url("kumabus", "trip_update")] = failure
    store = LocalStore(tmp_path)
    result = collect(store, get=feed, now=lambda: NOW)
    (poll,) = bundle.read_raw(store, [result["key"]])
    assert result["failed"] == ["kumabus_trip_update"]
    assert len(poll.data) == 7
    bad = [f for f in poll.feeds if not f["ok"]]
    assert len(bad) == 1 and bad[0]["error"]
    line = json.loads(metrics_line(result))
    assert line["FailedFeeds"] == 1
    # No age for the failing feed: the alarm treats missing data as a breach.
    assert "FeedAge_kumabus" not in line and line["FeedAge_toshibus"] >= 0
    names = {m["Name"] for m in line["_aws"]["CloudWatchMetrics"][0]["Metrics"]}
    assert names == {k for k in line if k.startswith("F")}


def test_everything_failing_still_leaves_a_trace(tmp_path):
    def down(url):
        raise OSError("no route")

    store = LocalStore(tmp_path)
    result = collect(store, get=down, now=lambda: NOW)
    (poll,) = bundle.read_raw(store, [result["key"]])
    assert poll.data == {} and len(result["failed"]) == 8


def test_two_polls_a_minute_are_never_closer_than_thirty_seconds(feed, tmp_path):
    clock = [NOW]
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        clock[0] += seconds

    store = LocalStore(tmp_path)
    result = collect(store, 2, spacing_s=5, get=feed, now=lambda: clock[0], sleep=sleep)
    assert waits == [30]
    polls = list(bundle.read_raw(store, [result["key"]]))
    assert [p.started for p in polls] == [NOW, NOW + 30]


def test_the_importer_rebuilds_polls_from_single_files(polls, tmp_path):
    """The layout of the laptop collector: files only for changed bytes, a log line per
    request."""
    folder = tmp_path / "snapshots"
    folder.mkdir()
    some = polls[:4]
    last, lines = {}, []
    for p in some:
        for name, body in p.data.items():
            new = last.get(name) != body
            if new:
                stamp = p.stamp.removesuffix("Z")
                (folder / f"{name}_{stamp}.bin.gz").write_bytes(gzip.compress(body))
            last[name] = body
            op, kind = name.split("_", 1)
            lines.append(f"{p.started}.4,{op},{kind},ok,{len(body)},{int(new)},0.5")
    lines.append(f"{some[-1].started + 30}.2,toshibus,trip_update,TimeoutError,0,0,8.0")
    (folder / "polls.csv").write_text("\n".join(lines) + "\n179")  # a line being written
    store = LocalStore(tmp_path / "store")
    assert importer.import_folder(store, folder) == (5, 5)
    assert importer.import_folder(store, folder) == (5, 0)
    got = list(bundle.read_raw(store, store.list("raw/")))
    assert [p.data for p in got[:4]] == [p.data for p in some]
    assert got[4].feeds[0]["ok"] is False and got[4].data == {}


def test_poll_order_is_fixed(feed):
    first = poll_feeds(feed, lambda: NOW)
    assert [f["op"] for f in first.feeds][:2] == ["sankobus", "sankobus"]
