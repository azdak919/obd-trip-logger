#!/usr/bin/env python3
"""Live dashboard for the current trip: http://127.0.0.1:8327

Reads the newest logs/trip_*.csv as the logger appends to it, plus the
logger's state file beside it. It never talks to the car, so it cannot slow
down or disturb logging; start and stop it independently.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import json
import logging
import os
import socket
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import diagnostics
from road_test import RoadTest
from telemetry import (ROOT, LOG_DIR, chart_payload, downsample, evaluate_checks, load_config,
                       newest_log, parse_time, to_float, trip_facts)

WEB_DIR = ROOT / "web"
STATIC = {
    "/": ("dashboard.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/charts.js": ("charts.js", "text/javascript; charset=utf-8"),
    "/live.js": ("live.js", "text/javascript; charset=utf-8"),
    "/uplot.js": ("vendor/uplot/uPlot.iife.min.js", "text/javascript; charset=utf-8"),
    "/uplot.css": ("vendor/uplot/uPlot.min.css", "text/css; charset=utf-8"),
}
MAX_POINTS = 6000

log = logging.getLogger("dashboard")
DEFAULT_PORT = 8327


class TripReader:
    """Follows the newest trip CSV, reading only what was appended since the last call."""

    def __init__(self, log_dir: Path):
        self.log_dir = log_dir
        stem = os.environ.get("OBD_TRIP_STEM")
        self.session = log_dir / f"{stem}.csv" if stem else None
        self.lock = threading.Lock()
        self._reset(None)

    def _reset(self, path: Path | None) -> None:
        self.path = path
        self.offset = 0
        self.partial = b""
        self.names: list[str] | None = None
        self.times: list[float] = []
        self.columns: dict[str, list[float | None]] = {}

    def refresh(self) -> None:
        path = self.session or newest_log(self.log_dir)
        if path != self.path:
            self._reset(path)
        if path is None:
            return
        try:
            with path.open("rb") as fh:
                fh.seek(self.offset)
                chunk = fh.read()
        except FileNotFoundError:
            self._reset(self.session)
            return
        self.offset += len(chunk)
        data = self.partial + chunk
        lines = data.split(b"\n")
        self.partial = lines.pop()  # an unfinished last line waits for the next call
        for row in csv.reader(line.decode("utf-8", "replace") for line in lines if line.strip()):
            if self.names is None:
                if row and row[0] == "timestamp":
                    self.names = row[1:]
                    self.columns = {name: [] for name in self.names}
                continue
            t = parse_time(row[0])
            if t is None:
                continue
            self.times.append(t)
            for i, name in enumerate(self.names, start=1):
                self.columns[name].append(to_float(row[i]) if i < len(row) else None)

    def state_file(self) -> dict | None:
        if self.path is None:
            return None
        try:
            return json.loads(self.path.with_suffix(".json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def snapshot(self, config: dict, window_s: float) -> dict:
        with self.lock:
            self.refresh()
            times = list(self.times)
            columns = {name: list(values) for name, values in self.columns.items()}
            path = self.path
        status = self.state_file()
        if path is None:
            return {"trip": None, "status": None, "age_s": None, "checks": [], "chart": None}

        facts = trip_facts(times, columns)
        facts["csv"] = path.name
        start = 0
        if window_s > 0 and times:
            start = bisect.bisect_left(times, times[-1] - window_s)
        w_times, w_columns, _ = downsample(times[start:], {k: v[start:] for k, v in columns.items()}, MAX_POINTS)
        return {
            "vehicle": config.get("vehicle"),
            "trip": facts,
            "status": status,
            "age_s": round(time.time() - times[-1], 1) if times else None,
            "checks": evaluate_checks(config, columns),
            "chart": chart_payload(config, w_times, w_columns),
        }


def make_handler(reader: TripReader, config: dict):
    road = RoadTest(reader, config)

    class Handler(BaseHTTPRequestHandler):
        def local(self):
            port = self.server.server_port
            return (self.client_address[0] == "127.0.0.1"
                    and self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"})

        def do_POST(self):
            if (not self.local() or self.headers.get("Origin") != "http://" + self.headers["Host"]
                    or self.headers.get("X-OBD-Action") != "road-test"):
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            action = {"/api/test/start": road.begin, "/api/test/stop": road.finish}.get(self.path)
            if not action:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            try:
                action()
            except ValueError as error:
                self.send(HTTPStatus.CONFLICT, "text/plain; charset=utf-8", str(error).encode())
                return
            except Exception:
                log.exception("road test failed")
                self.send(500, "text/plain", b"Road test failed. Check the diagnostic log.")
                return
            self.send(200, "application/json", json.dumps(road.status()).encode())

        def do_GET(self) -> None:  # noqa: N802 (http.server naming)
            try:
                self.route()
            except (BrokenPipeError, ConnectionResetError):
                pass  # the browser went away mid-answer
            except Exception:
                log.exception("error answering %s", self.path)
                self.send(HTTPStatus.INTERNAL_SERVER_ERROR, "text/plain; charset=utf-8", b"error, see the diagnostic log\n")

        def route(self) -> None:
            url = urlparse(self.path)
            if url.path == "/api/live":
                try:
                    window_s = float(parse_qs(url.query).get("window", ["600"])[0])
                except ValueError:
                    window_s = 600.0
                data = reader.snapshot(config, window_s)
                if self.local():
                    data["roadTest"] = road.status()
                body = json.dumps(data, ensure_ascii=False).encode("utf-8")
                self.send(HTTPStatus.OK, "application/json; charset=utf-8", body)
            elif url.path.startswith("/test/") and self.local():
                path = road.download(url.path.removeprefix("/test/"))
                if path is None:
                    self.send_error(404)
                    return
                mime = {".csv": "text/csv", ".html": "text/html", ".md": "text/markdown"}[path.suffix]
                self.send(200, mime + "; charset=utf-8", path.read_bytes(), path.name if path.suffix != ".html" else None)
            elif url.path in STATIC:
                name, content_type = STATIC[url.path]
                self.send(HTTPStatus.OK, content_type, (WEB_DIR / name).read_bytes())
            else:
                self.send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"not found\n")

        def send(self, status: int, content_type: str, body: bytes, filename: str | None = None) -> None:
            self.send_response(status)
            if filename:
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args) -> None:
            # The terminal belongs to the logger; only problems go to the diagnostic log.
            if len(args) > 1 and str(args[1])[:1] in "45":
                log.warning("%s - %s", self.address_string(), format % args)

    return Handler


def lan_address() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # no packet is sent; this only picks the outgoing interface
            return s.getsockname()[0]
    except OSError:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Live dashboard for the current trip.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--lan", action="store_true", help="also listen on the local network (to watch from a phone)")
    parser.add_argument("--logs", type=Path, default=LOG_DIR, help="folder with the trip CSVs")
    args = parser.parse_args()
    diagnostics.setup("dashboard")

    host = "0.0.0.0" if args.lan else "127.0.0.1"
    server = ThreadingHTTPServer((host, args.port), make_handler(TripReader(args.logs), load_config()))
    log.info("listening on %s:%d, logs %s", host, args.port, args.logs)
    print(f"Dashboard: http://127.0.0.1:{args.port}")
    if args.lan:
        address = lan_address()
        if address:
            print(f"From a phone on the same network: http://{address}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
