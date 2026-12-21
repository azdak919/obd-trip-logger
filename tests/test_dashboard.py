import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

import dashboard
from conftest import bad_trip_rows, write_trip


def test_reader_follows_appends_and_waits_for_whole_lines(tmp_path, config):
    path = write_trip(tmp_path / "trip_20261220_080000.csv", bad_trip_rows()[:10])
    reader = dashboard.TripReader(tmp_path)
    reader.refresh()
    assert len(reader.times) == 10

    with path.open("a", encoding="utf-8") as fh:
        fh.write("2026-12-20T08:00:05.000-05:00,2000.0,100.0,10.0,61.0,14.1,59.9\n")
        fh.write("2026-12-20T08:00:05.500-05:00,2000.0,10")  # the logger is mid-write
    reader.refresh()
    assert len(reader.times) == 11

    with path.open("a", encoding="utf-8") as fh:
        fh.write("0.0,10.0,61.0,14.1,59.9\n")
    reader.refresh()
    assert len(reader.times) == 12
    assert reader.columns["SPEED"][-1] == 100.0


def test_reader_switches_to_a_newer_trip(tmp_path):
    write_trip(tmp_path / "trip_20261220_080000.csv", bad_trip_rows()[:10])
    reader = dashboard.TripReader(tmp_path)
    reader.refresh()
    write_trip(tmp_path / "trip_20261220_090000.csv", bad_trip_rows()[:3])
    reader.refresh()
    assert reader.path.name == "trip_20261220_090000.csv"
    assert len(reader.times) == 3


@pytest.fixture
def server(bad_trip, config):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), dashboard.make_handler(dashboard.TripReader(bad_trip.parent), config))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def get(url):
    with urllib.request.urlopen(url, timeout=5) as response:
        return response.status, response.headers["Content-Type"], response.read()


def test_api_live(server):
    status, content_type, body = get(server + "/api/live?window=60")
    assert status == 200 and content_type.startswith("application/json")
    data = json.loads(body)
    assert data["trip"]["rows"] == 400
    assert data["status"]["reconnects"] == 1
    assert {c["key"]: c["status"] for c in data["checks"]} == {"ltft": "flag", "coolant": "flag", "voltage": "ok"}
    # The 60 s window of a 0.5 s trip holds about 121 samples.
    assert 115 <= len(data["chart"]["times"]) <= 125


def test_whole_trip_window(server):
    data = json.loads(get(server + "/api/live?window=0")[2])
    assert len(data["chart"]["times"]) == 400


@pytest.mark.parametrize("path, kind", [("/", "text/html"), ("/charts.js", "text/javascript"), ("/style.css", "text/css"),
                                        ("/uplot.js", "text/javascript"), ("/uplot.css", "text/css")])
def test_static_files(server, path, kind):
    status, content_type, _ = get(server + path)
    assert status == 200 and content_type.startswith(kind)


def test_no_other_files_are_served(server):
    with pytest.raises(urllib.error.HTTPError) as error:
        get(server + "/../config/profiles/generic.json")
    assert error.value.code == 404


def test_empty_log_folder(tmp_path, config):
    data = dashboard.TripReader(tmp_path).snapshot(config, 600)
    assert data["trip"] is None and data["chart"] is None
