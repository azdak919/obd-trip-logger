#!/usr/bin/env python3
"""Read-only OBD-II logger for the FB20 (2014 Subaru Impreza).

Only mode 01 (current data), mode 03 (stored trouble codes) and mode 07
(pending trouble codes) requests are sent. The script never clears codes,
resets adaptations or writes to the ECU.

Next to each CSV it keeps a small JSON file with the logger's state, the
trouble codes and the PID list; the dashboard and the report read it.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import math
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import obd

from telemetry import CONFIG_PATH, LOG_DIR, load_config

DEFAULT_PORT = "/dev/rfcomm0"
READ_ONLY_MODES = {"01", "03", "07"}
STATUS_EVERY_S = 30.0
STATE_EVERY_S = 2.0
EMPTY_ROWS_BEFORE_RECONNECT = 6
RECONNECT_PAUSE_S = 5.0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Read-only OBD-II logger (FB20).")
    parser.add_argument("--port", default=None, help=f"serial port (default: config, then {DEFAULT_PORT})")
    parser.add_argument("--config", type=Path, default=CONFIG_PATH, help="PID list (JSON)")
    parser.add_argument("--hz", type=float, default=None, help="target sample rate (default: config, then 2)")
    parser.add_argument("--verbose", action="store_true", help="show python-obd warnings")
    return parser.parse_args()


def resolve_commands(names: list[str]) -> list[obd.OBDCommand]:
    """Map PID names to python-obd commands and refuse anything that is not read-only."""
    commands = []
    for name in names:
        if not obd.commands.has_name(name):
            sys.exit(f"error: unknown PID name in config: {name}")
        cmd = obd.commands[name]
        assert_read_only(cmd)
        commands.append(cmd)
    return commands


def assert_read_only(cmd: obd.OBDCommand) -> None:
    mode = cmd.command[:2].decode("ascii")
    if mode not in READ_ONLY_MODES:
        sys.exit(f"error: {cmd.name} uses mode {mode}; only modes {sorted(READ_ONLY_MODES)} are allowed")


def to_number(value):
    """Return a plain float from a python-obd value, or None if there is nothing usable."""
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return to_number(value[0]) if value else None
    magnitude = getattr(value, "magnitude", value)
    if isinstance(magnitude, bool):
        return float(magnitude)
    if isinstance(magnitude, (int, float)):
        number = float(magnitude)
        return None if math.isnan(number) or math.isinf(number) else round(number, 4)
    return None


def read_codes(conn: obd.OBD, cmd: obd.OBDCommand) -> list[list[str]] | None:
    """[[code, description], ...], or None when the ECU did not answer."""
    assert_read_only(cmd)
    response = conn.query(cmd)
    if response.is_null():
        return None
    return [[code, description or ""] for code, description in (response.value or [])]


def print_codes(title: str, codes: list[list[str]] | None) -> None:
    if codes is None:
        print(f"{title}: could not be read (no response from the ECU).")
    elif not codes:
        print(f"{title}: none.")
    else:
        print(f"{title}: {len(codes)}")
        for code, description in codes:
            print(f"  {code}  {description or '(no description)'}")


class TripState:
    """The JSON file beside the CSV. Written atomically so readers never see half a file."""

    def __init__(self, path: Path, port: str, hz: float):
        self.path = path
        self.data = {
            "state": "connecting",
            "csv": None,
            "port": port,
            "target_hz": hz,
            "started": datetime.now().astimezone().isoformat(timespec="seconds"),
            "updated": None,
            "protocol": None,
            "rows": 0,
            "rate_hz": 0.0,
            "reconnects": 0,
            "supported": [],
            "unsupported": [],
            "dtcs_start": None,
            "pending_start": None,
            "dtcs_end": None,
            "pending_end": None,
        }
        self._last_write = 0.0

    def update(self, force: bool = False, **fields) -> None:
        self.data.update(fields)
        now = time.monotonic()
        if not force and now - self._last_write < STATE_EVERY_S:
            return
        self._last_write = now
        self.data["updated"] = datetime.now().astimezone().isoformat(timespec="seconds")
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)


def connect(port: str) -> obd.OBD | None:
    conn = obd.OBD(portstr=port, fast=False)
    if conn.is_connected():
        return conn
    conn.close()
    return None


def reconnect(port: str, state: TripState) -> obd.OBD:
    """Retry until the car answers again. Ctrl+C still stops the logger."""
    state.update(force=True, state="reconnecting", reconnects=state.data["reconnects"] + 1)
    print(f"{datetime.now():%H:%M:%S} Lost the car; reconnecting every {RECONNECT_PAUSE_S:g} s...")
    while True:
        conn = connect(port)
        if conn is not None:
            print(f"{datetime.now():%H:%M:%S} Reconnected.")
            state.update(force=True, state="logging")
            return conn
        time.sleep(RECONNECT_PAUSE_S)


def main() -> int:
    args = parse_args()
    if not args.verbose:
        logging.getLogger("obd").setLevel(logging.ERROR)
    config = load_config(args.config)
    port = args.port or config.get("port", DEFAULT_PORT)
    hz = args.hz or float(config.get("sample_hz", 2))
    if hz <= 0:
        sys.exit("error: sample rate must be positive")
    period = 1.0 / hz

    commands = resolve_commands([pid["name"] for pid in config["pids"]])

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    stem = f"trip_{datetime.now():%Y%m%d_%H%M%S}"
    path = LOG_DIR / f"{stem}.csv"
    state = TripState(LOG_DIR / f"{stem}.json", port, hz)

    print(f"Connecting to {port} (fast=False)...")
    state.update(force=True)
    conn = connect(port)
    if conn is None:
        print("error: not connected to the car.", file=sys.stderr)
        print("Check the ignition, the adapter and src/connect_bt.sh.", file=sys.stderr)
        state.update(force=True, state="error")
        return 1
    print(f"Connected: {conn.protocol_name()}")

    rows = 0
    try:
        dtcs = read_codes(conn, obd.commands.GET_DTC)
        pending = read_codes(conn, obd.commands.GET_CURRENT_DTC)
        print_codes("Stored DTCs", dtcs)
        print_codes("Pending DTCs", pending)

        supported = [cmd for cmd in commands if conn.supports(cmd)]
        skipped = [cmd.name for cmd in commands if cmd not in supported]
        if skipped:
            print(f"Not supported by this ECU, skipped: {', '.join(skipped)}")
        state.update(force=True, protocol=conn.protocol_name(), dtcs_start=dtcs, pending_start=pending,
                     supported=[c.name for c in supported], unsupported=skipped)
        if not supported:
            print("error: none of the configured PIDs are supported.", file=sys.stderr)
            state.update(force=True, state="error")
            return 1

        print(f"Logging {len(supported)} PIDs at ~{hz:g} Hz to {path}")
        print("Press Ctrl+C to stop.")
        state.update(force=True, state="logging", csv=path.name)

        empty_streak = 0
        started = time.monotonic()
        last_status = started
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["timestamp"] + [cmd.name for cmd in supported])
            fh.flush()

            next_tick = time.monotonic()
            try:
                while True:
                    timestamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
                    values = []
                    for cmd in supported:
                        response = conn.query(cmd)
                        values.append(None if response.is_null() else to_number(response.value))

                    if all(v is None for v in values):
                        # Nothing came back: do not write the row, and reconnect if it lasts.
                        empty_streak += 1
                        if empty_streak >= EMPTY_ROWS_BEFORE_RECONNECT or not conn.is_connected():
                            conn.close()
                            conn = reconnect(port, state)
                            empty_streak = 0
                            next_tick = time.monotonic()
                            continue
                    else:
                        empty_streak = 0
                        writer.writerow([timestamp] + ["" if v is None else v for v in values])
                        fh.flush()
                        os.fsync(fh.fileno())
                        rows += 1

                    now = time.monotonic()
                    rate = rows / (now - started) if now > started else 0.0
                    state.update(rows=rows, rate_hz=round(rate, 2))
                    if now - last_status >= STATUS_EVERY_S:
                        print(f"  {datetime.now():%H:%M:%S}  {rows} rows, {rate:.2f} rows/s")
                        last_status = now

                    next_tick += period
                    delay = next_tick - time.monotonic()
                    if delay > 0:
                        time.sleep(delay)
                    else:
                        # The adapter is slower than the target rate: do not try to catch up.
                        next_tick = time.monotonic()
            except KeyboardInterrupt:
                pass

        elapsed = time.monotonic() - started
        print(f"\nStopped. {rows} rows in {elapsed:.0f} s written to {path}")
        state.update(force=True, state="stopping", rows=rows)

        if conn.is_connected():
            print("Reading trouble codes again (Ctrl+C to skip)...")
            try:
                dtcs_end = read_codes(conn, obd.commands.GET_DTC)
                pending_end = read_codes(conn, obd.commands.GET_CURRENT_DTC)
                print_codes("Stored DTCs", dtcs_end)
                print_codes("Pending DTCs", pending_end)
                state.update(force=True, dtcs_end=dtcs_end, pending_end=pending_end)
            except KeyboardInterrupt:
                print("Skipped.")
        return 0
    except KeyboardInterrupt:
        print("\nStopped before logging started.")
        return 0
    finally:
        state.update(force=True, state="stopped", rows=rows)
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
