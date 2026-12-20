#!/usr/bin/env python3
"""Read-only OBD-II logger for the FB20 (2014 Subaru Impreza).

Only mode 01 (current data) and mode 03 (stored trouble codes) requests are
sent. The script never clears codes, resets adaptations or writes to the ECU.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import obd

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config" / "pids_fb20.json"
LOG_DIR = ROOT / "logs"
DEFAULT_PORT = "/dev/rfcomm0"
READ_ONLY_MODES = {"01", "03"}
STATUS_EVERY_S = 30.0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Read-only OBD-II logger (FB20).")
    parser.add_argument("--port", default=None, help=f"serial port (default: config, then {DEFAULT_PORT})")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="PID list (JSON)")
    parser.add_argument("--hz", type=float, default=None, help="target sample rate (default: config, then 2)")
    return parser.parse_args()


def load_config(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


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


def report_dtcs(conn: obd.OBD) -> None:
    assert_read_only(obd.commands.GET_DTC)
    response = conn.query(obd.commands.GET_DTC)
    if response.is_null():
        print("DTCs: could not be read (no response from the ECU).")
    elif not response.value:
        print("DTCs: none stored.")
    else:
        print(f"DTCs: {len(response.value)} stored:")
        for code, description in response.value:
            print(f"  {code}  {description or '(no description)'}")


def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    port = args.port or config.get("port", DEFAULT_PORT)
    hz = args.hz or float(config.get("sample_hz", 2))
    if hz <= 0:
        sys.exit("error: sample rate must be positive")
    period = 1.0 / hz

    commands = resolve_commands([pid["name"] for pid in config["pids"]])

    print(f"Connecting to {port} (fast=False)...")
    conn = obd.OBD(portstr=port, fast=False)
    if not conn.is_connected():
        print(f"error: not connected to the car (status: {conn.status()}).", file=sys.stderr)
        print("Check the ignition, the adapter and src/connect_bt.sh.", file=sys.stderr)
        conn.close()
        return 1
    print(f"Connected: {conn.protocol_name()}")

    try:
        report_dtcs(conn)

        supported = [cmd for cmd in commands if conn.supports(cmd)]
        skipped = [cmd.name for cmd in commands if cmd not in supported]
        if skipped:
            print(f"Not supported by this ECU, skipped: {', '.join(skipped)}")
        if not supported:
            print("error: none of the configured PIDs are supported.", file=sys.stderr)
            return 1

        LOG_DIR.mkdir(parents=True, exist_ok=True)
        path = LOG_DIR / f"trip_{datetime.now():%Y%m%d_%H%M%S}.csv"
        print(f"Logging {len(supported)} PIDs at ~{hz:g} Hz to {path}")
        print("Press Ctrl+C to stop.")

        rows = 0
        empty_rows = 0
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

                    writer.writerow([timestamp] + ["" if v is None else v for v in values])
                    fh.flush()
                    os.fsync(fh.fileno())
                    rows += 1
                    if all(v is None for v in values):
                        empty_rows += 1

                    now = time.monotonic()
                    if now - last_status >= STATUS_EVERY_S:
                        rate = rows / (now - started)
                        print(f"  {rows} rows, {rate:.2f} rows/s, {empty_rows} empty, status: {conn.status()}")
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
        print(f"Summary: python src/analyze.py {path}")
        return 0
    except KeyboardInterrupt:
        print("\nStopped before logging started.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
