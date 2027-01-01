import boto3
import pytest
from conftest import DAY, fill
from moto import mock_aws

from busontime import bundle
from busontime.run import run_rollup
from busontime.storage import LocalStore, NotFound, S3Store, put_if_changed


@pytest.fixture
def s3(monkeypatch):
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "test")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-northeast-1")
    with mock_aws():
        client = boto3.client("s3")
        client.create_bucket(
            Bucket="test", CreateBucketConfiguration={"LocationConstraint": "ap-northeast-1"}
        )
        yield S3Store("test", client)


@pytest.fixture(params=["local", "s3"])
def store(request, tmp_path):
    return LocalStore(tmp_path) if request.param == "local" else request.getfixturevalue("s3")


def test_both_stores_behave_the_same(store):
    store.put("a/2.bin", b"two")
    store.put("a/1.bin", b"one")
    store.put("ab/3.bin", b"three")
    assert store.get("a/1.bin") == b"one"
    assert list(store.list("a/")) == ["a/1.bin", "a/2.bin"]
    assert list(store.list("a")) == ["a/1.bin", "a/2.bin", "ab/3.bin"]
    assert list(store.list("nothing/")) == []
    with pytest.raises(NotFound):
        store.get("a/4.bin")


def test_unchanged_content_is_not_written_again(store):
    assert put_if_changed(store, "x.json", b"1")
    assert not put_if_changed(store, "x.json", b"1")
    assert put_if_changed(store, "x.json", b"2")
    assert store.get("x.json") == b"2"


def test_a_local_key_cannot_leave_the_folder(tmp_path):
    (tmp_path / "secret").write_text("no")
    with pytest.raises(NotFound):
        LocalStore(tmp_path / "data").get("../secret")


def test_a_whole_rollup_gives_the_same_files_on_s3(s3, polls, now, tmp_path):
    local = LocalStore(tmp_path / "local")
    for store in (local, s3):
        fill(store, polls)
        run_rollup(store, now, tmp_path, day=DAY, include_partial=True, fetch_timetables=False)
    keys = list(local.list(""))
    assert list(s3.list("")) == keys
    assert any(k.startswith("site/data/line/") for k in keys)
    for key in keys:
        assert s3.get(key) == local.get(key), key
    head = s3.client.head_object(Bucket="test", Key="site/data/lines.json")
    assert head["ContentType"] == "application/json"
    assert head["CacheControl"] == "public, max-age=300"


def test_more_than_one_page_of_keys(s3):
    for i in range(1005):
        s3.put(f"raw/{i:04d}", b"")
    assert len(list(s3.list("raw/"))) == 1005


def test_the_lambdas_share_one_bucket(s3, polls, now, monkeypatch):
    """Collector and rollup entry points, one after the other, as the schedules run them."""
    from busontime import collect, handlers, run

    monkeypatch.setenv("DATA_BUCKET", "test")
    monkeypatch.setenv("PUBLISH_HOURS", "9,12")
    handlers._store.cache_clear()
    answers = iter(polls)

    def one_poll(get=None, now=None):
        return next(answers)

    monkeypatch.setattr(collect, "poll_feeds", one_poll)
    monkeypatch.setattr(run, "refresh_timetables", lambda store, at: {})
    fill(s3, [], at=polls[0].started)
    for _ in range(60):
        handlers.collector({}, None)
    assert len(list(s3.list(bundle.raw_prefix(DAY)))) == 60
    monkeypatch.setattr(handlers.time, "time", lambda: now + 3600)
    hourly = handlers.rollup({}, None)
    assert hourly["hours"] == [13, 14] and hourly["files"]["written"] > 0
    # 15:14 is not an hour for the site, and it has files by now.
    assert "files" not in handlers.rollup({}, None)
    monkeypatch.setattr(handlers.time, "time", lambda: now + 13 * 3600)
    final = handlers.rollup({"final": True}, None)
    assert final["day"] == "2027-01-01" and final["parsed_hours"] == []
    assert final["files"]["written"] > 0
    monkeypatch.setattr(handlers.time, "time", lambda: now + 20 * 3600)
    assert handlers.rollup({}, None)["skipped"]  # a new day without a single poll
    handlers._store.cache_clear()
