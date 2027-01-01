import base64
import json
import threading
import urllib.error
import urllib.request

import pytest

from busontime.api import Api
from busontime.server import make_server
from busontime.storage import LocalStore


@pytest.fixture(scope="module")
def api(built):
    return Api(built)


def get(api, path, **query):
    status, body = api.respond("GET", path, query)
    return status, json.loads(body)


STOP = "100001"  # 市役所前


@pytest.fixture(scope="module")
def pair(api):
    """From a city bus to a Dentetsu bus, by the ids that /api/lines gives."""
    lines = {x["code"]: x for x in get(api, "/api/lines")[1]["lines"]}

    def direction(code, dest):
        line = lines[code]
        return f"{line['id']}:{next(d[0] for d in line['dirs'] if d[1].startswith(dest))}"

    return {"from": direction("B1-1", "桜町"), "to": direction("C3-3", "菊池温泉")}


def test_lines_and_one_line(api):
    status, body = get(api, "/api/lines")
    assert status == 200 and {x["code"] for x in body["lines"]} >= {"B1-1", "H3-1", "C3-3"}
    status, line = get(api, "/api/lines/toshibus.H3-1")
    assert status == 200 and line["code"] == "H3-1"
    assert get(api, "/api/status")[1]["from"] == "2027-01-01"


def test_transfer(api, pair):
    status, r = get(api, "/api/transfer", stop=STOP, minutes="5", **pair)
    assert status == 200
    assert (r["n"], r["missed"]) == (2, 0)
    assert r["interval95"] is None and r["days"] == 1
    assert r["period"] == {"from": "2027-01-01", "to": "2027-01-01"}
    # The line ran its holiday timetable, so there is nothing for weekdays.
    assert get(api, "/api/transfer", stop=STOP, minutes="5", day="weekday", **pair)[1]["n"] == 0


@pytest.mark.parametrize(
    ("change", "status", "code"),
    [
        ({"minutes": None}, 400, "bad_parameter"),
        ({"minutes": "-1"}, 400, "bad_parameter"),
        ({"minutes": "5.5"}, 400, "bad_parameter"),
        ({"minutes": "61"}, 400, "bad_parameter"),
        ({"walk": "x"}, 400, "bad_parameter"),
        ({"day": "friday"}, 400, "bad_parameter"),
        ({"from": None}, 400, "bad_parameter"),
        ({"stop": None}, 400, "bad_parameter"),
        ({"stop": "../../raw"}, 400, "bad_parameter"),
        ({"stop": "999999"}, 404, "unknown_stop"),
        ({"to": "toshibus.B1-1:000000"}, 404, "unknown_line"),
    ],
)
def test_bad_questions_get_a_clear_answer(api, pair, change, status, code):
    query = {"stop": STOP, "minutes": "5", **pair, **change}
    got, body = get(api, "/api/transfer", **{k: v for k, v in query.items() if v is not None})
    assert (got, body["error"]["code"]) == (status, code)
    assert body["error"]["message"]


def test_same_line_twice_unknown_addresses_and_other_methods(api, pair):
    same = {"stop": STOP, "minutes": "5", "from": pair["from"], "to": pair["from"]}
    assert get(api, "/api/transfer", **same)[0] == 400
    assert get(api, "/api/lines/nowhere.X1")[0] == 404
    assert get(api, "/api/lines/..%2F..%2Fdays")[0] == 404
    assert get(api, "/api/lines/../days")[0] == 404
    assert get(api, "/api/other")[0] == 404
    assert api.respond("POST", "/api/lines", {})[0] == 405


def test_before_the_first_rollup_the_api_says_so(tmp_path):
    status, body = get(Api(LocalStore(tmp_path)), "/api/lines")
    assert (status, body["error"]["code"]) == (404, "no_data")


def test_the_local_server_joins_site_data_and_api(built, tmp_path):
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "index.html").write_text("<h1>site</h1>")
    (tmp_path / "secret.txt").write_text("no")
    httpd = make_server(built, tmp_path / "web", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def status(path):
        try:
            return opener.open(base + path).status
        except urllib.error.HTTPError as e:
            return e.code

    try:
        assert opener.open(f"{base}/").read() == b"<h1>site</h1>"
        assert json.load(opener.open(f"{base}/data/lines.json"))["lines"]
        assert json.load(opener.open(f"{base}/api/lines"))["lines"]
        assert status("/api/transfer") == 400
        assert status("/%2e%2e/secret.txt") == 404
        assert status("/data/../../tables/coverage/date=2027-01-01.parquet") == 404
    finally:
        httpd.shutdown()


def test_the_lambda_wrapper(built, monkeypatch):
    from busontime import handlers

    monkeypatch.setattr(handlers, "_store", lambda: built)
    handlers._api.cache_clear()
    event = {
        "rawPath": "/api/transfer",
        "requestContext": {"http": {"method": "GET"}},
        "queryStringParameters": {"stop": STOP},
    }
    answer = handlers.api(event, None)
    handlers._api.cache_clear()
    assert answer["statusCode"] == 400
    assert answer["headers"]["cache-control"] == "no-store"
    assert "minutes" in json.loads(base64.b64decode(answer["body"]))["error"]["message"]
