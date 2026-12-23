#!/usr/bin/env python3
"""Read-only OBD-II trip logger.

Only mode 01 (current data), mode 03 (stored trouble codes) and mode 07
(pending trouble codes) requests are sent. The script never clears codes,
resets adaptations or writes to the ECU.

Next to each CSV it keeps a small JSON file with the logger's state, the
trouble codes and the PID list; the dashboard and the report read it.
Troubleshooting details go to the session log (see diagnostics.py).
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
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.live import Live

import diagnostics
from bluedriver_live import BlueDriver
from telemetry import CONFIG_PATH, LOG_DIR, limits, load_config, pid_meta

DEFAULT_PORT = "/dev/rfcomm0"
READ_ONLY_MODES = {"01", "03", "07"}
STATUS_EVERY_S = 30.0
STATE_EVERY_S = 2.0
DIAG_EVERY_S = 300.0
EMPTY_ROWS_BEFORE_RECONNECT = 6
RECONNECT_PAUSE_S = 5.0
LIVE_PIDS = {"SPEED": "Speed", "RPM": "Engine", "COOLANT_TEMP": "Coolant", "LONG_FUEL_TRIM_1": "Fuel trim (long)",
             "CONTROL_MODULE_VOLTAGE": "Voltage", "FUEL_LEVEL": "Fuel"}

console = Console(highlight=False)
log = logging.getLogger("logger")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Read-only OBD-II trip logger.")
    parser.add_argument("--port", default=None, help=f"serial port (default: config, then {DEFAULT_PORT})")
    parser.add_argument("--config", type=Path, default=CONFIG_PATH, help="PID list (JSON)")
    parser.add_argument("--hz", type=float, default=None, help="target sample rate (default: config, then 2)")
    parser.add_argument("--verbose", action="store_true", help="show python-obd warnings in the terminal")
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


def quiet_obd_console(verbose: bool) -> None:
    """python-obd prints to stderr; keep the terminal for the status view. The file log gets everything."""
    for handler in logging.getLogger("obd").handlers:
        if isinstance(handler, logging.StreamHandler) and not isinstance(handler, logging.FileHandler):
            handler.setLevel(logging.WARNING if verbose else logging.CRITICAL)


def read_codes(conn: obd.OBD, cmd: obd.OBDCommand) -> list[list[str]] | None:
    """[[code, description], ...], or None when the ECU did not answer."""
    assert_read_only(cmd)
    response = conn.query(cmd)
    if response.is_null():
        log.warning("%s: no answer", cmd.name)
        return None
    codes = [[code, description or ""] for code, description in (response.value or [])]
    log.info("%s: %s", cmd.name, codes or "none")
    return codes


def print_codes(title: str, codes: list[list[str]] | None) -> None:
    if codes is None:
        console.print(f"[yellow]?[/] {title}: could not be read (no response from the ECU).")
    elif not codes:
        console.print(f"[green]✓[/] {title}: none.")
    else:
        table = Table(title=f"{title}: {len(codes)}", title_justify="left", title_style="bold yellow")
        table.add_column("Code", style="bold")
        table.add_column("Description")
        for code, description in codes:
            table.add_row(code, description or "(no description)")
        console.print(table)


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
            "session_log": None,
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


class LiveView:
    """What the terminal shows while logging: state, counters, a few values, the three checks."""

    def __init__(self, config: dict, path: Path):
        self.title = f"{config.get('label', 'OBD-II')} · OBD trip logger"
        self.meta = pid_meta(config)
        self.limits = limits(config)
        self.path = path
        self.state = "logging"
        self.started = time.monotonic()
        self.rows = 0
        self.reconnects = 0
        self.latest: dict[str, float | None] = {}
        self.ltft_sum = 0.0
        self.ltft_n = 0
        self.coolant_max: float | None = None
        self.voltage_min: float | None = None

    def add(self, values: dict[str, float | None]) -> None:
        self.rows += 1
        self.latest = values
        rpm = values.get("RPM")
        running = rpm is not None and rpm > self.limits["running_rpm"]
        ltft = values.get("LONG_FUEL_TRIM_1")
        if running and ltft is not None:
            self.ltft_sum += ltft
            self.ltft_n += 1
        coolant = values.get("COOLANT_TEMP")
        if coolant is not None:
            self.coolant_max = coolant if self.coolant_max is None else max(self.coolant_max, coolant)
        volts = values.get("CONTROL_MODULE_VOLTAGE")
        if running and volts is not None:
            self.voltage_min = volts if self.voltage_min is None else min(self.voltage_min, volts)

    def _fmt(self, name: str) -> str:
        value = self.latest.get(name)
        info = self.meta.get(name, {"digits": 1, "unit": ""})
        return "–" if value is None else f"{value:.{info['digits']}f} {info['unit']}"

    def _check(self, label: str, value: float | None, text: str, bad: bool) -> Text:
        if value is None:
            return Text.assemble((f"{label} ", "dim"), ("–", "dim"))
        mark = ("⚠ ", "bold yellow") if bad else ("✓ ", "green")
        return Text.assemble(mark, (f"{label} ", "dim"), text)

    def __rich__(self):
        elapsed = int(time.monotonic() - self.started)
        rate = self.rows / max(1e-6, time.monotonic() - self.started)
        badge = {"logging": ("● Logging", "bold green"), "reconnecting": ("● Reconnecting", "bold red")}[self.state]
        head = Text.assemble(badge, "   ",
                             (f"{elapsed // 3600}:{elapsed % 3600 // 60:02d}:{elapsed % 60:02d}", "bold"), "   ",
                             (f"{self.rows:,} rows", ""), "   ", (f"{rate:.2f}/s", ""),
                             ("   " + f"{self.reconnects} reconnects" if self.reconnects else "", "yellow"))
        values = Table.grid(padding=(0, 3))
        names = [n for n in LIVE_PIDS if n in self.latest]
        for _ in names:
            values.add_column(justify="right")
        values.add_row(*[Text(LIVE_PIDS[n], style="dim") for n in names])
        values.add_row(*[Text(self._fmt(n), style="bold") for n in names])

        lim = self.limits
        mean = self.ltft_sum / self.ltft_n if self.ltft_n else None
        checks = Text("   ").join([
            self._check("Fuel trim", mean, f"mean {mean:+.1f} %" if mean is not None else "",
                        mean is not None and abs(mean) > lim["ltft"]),
            self._check("Coolant", self.coolant_max, f"max {self.coolant_max:.0f} °C" if self.coolant_max is not None else "",
                        self.coolant_max is not None and self.coolant_max > lim["coolant"]),
            self._check("Voltage", self.voltage_min, f"min {self.voltage_min:.2f} V" if self.voltage_min is not None else "",
                        self.voltage_min is not None and self.voltage_min < lim["voltage"]),
        ])
        footer = Text(f"{self.path.name} · dashboard http://127.0.0.1:8327 · Ctrl+C to stop", style="dim")
        return Panel(Group(head, Text(""), values, Text(""), checks, footer), title=self.title,
                     title_align="left", border_style="green" if self.state == "logging" else "red")


def connect(port: str) -> obd.OBD | BlueDriver | None:
    if port.startswith("bluedriver:"):
        try:
            conn = BlueDriver(port.split(":", 1)[1])
        except (OSError, ValueError) as error:
            log.warning("Cannot connect to BlueDriver: %s", error)
            return None
        log.info("connected on %s: %s", port, conn.protocol_name())
        return conn
    obd_log = logging.getLogger("obd")
    obd_log.setLevel(logging.DEBUG)  # the handshake is what fails on a bad adapter: keep it all
    try:
        conn = obd.OBD(portstr=port, fast=False)
    finally:
        obd_log.setLevel(logging.WARNING)
    if conn.is_connected():
        log.info("connected on %s: %s (status %s)", port, conn.protocol_name(), conn.status())
        return conn
    log.warning("not connected on %s (status %s)", port, conn.status())
    conn.close()
    return None


def reconnect(port: str, state: TripState, view: LiveView) -> obd.OBD | BlueDriver:
    """Retry until the car answers again. Ctrl+C still stops the logger."""
    state.update(force=True, state="reconnecting", reconnects=state.data["reconnects"] + 1)
    view.state = "reconnecting"
    view.reconnects = state.data["reconnects"]
    log.warning("lost the car; reconnect #%d", view.reconnects)
    console.print(f"[red]{datetime.now():%H:%M:%S} Lost the car; reconnecting every {RECONNECT_PAUSE_S:g} s...[/]")
    attempts = 0
    while True:
        attempts += 1
        conn = connect(port)
        if conn is not None:
            log.info("reconnected after %d attempt(s)", attempts)
            console.print(f"[green]{datetime.now():%H:%M:%S} Reconnected.[/]")
            state.update(force=True, state="logging")
            view.state = "logging"
            return conn
        time.sleep(RECONNECT_PAUSE_S)


def main() -> int:
    args = parse_args()
    _, session_log = diagnostics.setup("logger")
    quiet_obd_console(args.verbose)
    config = load_config(args.config)
    port = args.port or config.get("port", DEFAULT_PORT)
    hz = args.hz or float(config.get("sample_hz", 2))
    if hz <= 0:
        sys.exit("error: sample rate must be positive")
    period = 1.0 / hz

    commands = resolve_commands([pid["name"] for pid in config["pids"]])

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    stem = os.environ.get("OBD_TRIP_STEM") or f"trip_{datetime.now():%Y%m%d_%H%M%S}"
    path = LOG_DIR / f"{stem}.csv"
    display_port = "BlueDriver Classic" if port.startswith("bluedriver:") else port
    state = TripState(LOG_DIR / f"{stem}.json", display_port, hz)
    state.data["session_log"] = str(session_log) if session_log else None
    log.info("port %s, target %g Hz, csv %s", port, hz, path)

    modes = "mode 01" if port.startswith("bluedriver:") else "modes 01, 03, 07"
    console.print(Panel.fit(f"[bold]OBD trip logger[/] · read-only ({modes})\n[dim]Vehicle[/] {config.get('vehicle', '?')}\n"
                            f"[dim]Port[/] {display_port}   [dim]Target[/] {hz:g} Hz\n"
                            f"[dim]Diagnostic log[/] {session_log or 'none'}", border_style="blue"))
    state.update(force=True)
    with console.status(f"Connecting to {display_port}..."):
        conn = connect(port)
        if conn is None and port.startswith("bluedriver:"):
            console.print("Waiting for BlueDriver. Check its power and close other scanner apps. Ctrl+C cancels.")
            try:
                while conn is None:
                    time.sleep(RECONNECT_PAUSE_S)
                    conn = connect(port)
            except KeyboardInterrupt:
                state.update(force=True, state="stopped")
                return 1
    if conn is None:
        if port.startswith("bluedriver:"):
            console.print("[bold red]No BlueDriver live data.[/] Check ignition, Bluetooth pairing and whether another device is using the adapter.")
        else:
            console.print("[bold red]Not connected to the car.[/] Check the ignition, the adapter and the Bluetooth binding.")
        state.update(force=True, state="error")
        return 1
    console.print(f"[green]✓[/] Connected: {conn.protocol_name()}")

    rows = 0
    try:
        dtcs = pending = None
        if isinstance(conn, BlueDriver):
            console.print("BlueDriver live data only (mode 01). Trouble codes not read.")
        else:
            dtcs = read_codes(conn, obd.commands.GET_DTC)
            pending = read_codes(conn, obd.commands.GET_CURRENT_DTC)
            print_codes("Stored DTCs", dtcs)
            print_codes("Pending DTCs", pending)

        supported = [cmd for cmd in commands if conn.supports(cmd)]
        skipped = [cmd.name for cmd in commands if cmd not in supported]
        log.info("supported: %s", [c.name for c in supported])
        log.info("unsupported: %s", skipped)
        if skipped:
            console.print(f"[dim]Not supported by this ECU, skipped: {', '.join(skipped)}[/]")
        state.update(force=True, protocol=conn.protocol_name(), dtcs_start=dtcs, pending_start=pending,
                     supported=[c.name for c in supported], unsupported=skipped)
        if not supported:
            console.print("[bold red]None of the configured PIDs are supported.[/]")
            log.error("no supported PID")
            state.update(force=True, state="error")
            return 1

        console.print(f"Logging {len(supported)} PIDs at ~{hz:g} Hz to {path}")
        state.update(force=True, state="logging", csv=path.name)

        names = [cmd.name for cmd in supported]
        view = LiveView(config, path)
        nulls = dict.fromkeys(names, 0)
        query_time = dict.fromkeys(names, 0.0)
        empty_streak = 0
        cycles = 0
        started = time.monotonic()
        last_status = last_diag = started
        with path.open("w", newline="", encoding="utf-8") as fh, \
                Live(view, console=console, refresh_per_second=2, transient=False):
            writer = csv.writer(fh)
            writer.writerow(["timestamp"] + names)
            fh.flush()

            next_tick = time.monotonic()
            try:
                while True:
                    timestamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
                    values = []
                    cycles += 1
                    for cmd in supported:
                        t0 = time.monotonic()
                        response = conn.query(cmd)
                        query_time[cmd.name] += time.monotonic() - t0
                        value = None if response.is_null() else to_number(response.value)
                        if value is None:
                            nulls[cmd.name] += 1
                        values.append(value)

                    if all(v is None for v in values):
                        # Nothing came back: do not write the row, and reconnect if it lasts.
                        empty_streak += 1
                        if empty_streak >= EMPTY_ROWS_BEFORE_RECONNECT or not conn.is_connected():
                            conn.close()
                            conn = reconnect(port, state, view)
                            empty_streak = 0
                            next_tick = time.monotonic()
                            continue
                    else:
                        empty_streak = 0
                        writer.writerow([timestamp] + ["" if v is None else v for v in values])
                        fh.flush()
                        os.fsync(fh.fileno())
                        rows += 1
                        view.add(dict(zip(names, values)))

                    now = time.monotonic()
                    rate = rows / (now - started) if now > started else 0.0
                    state.update(rows=rows, rate_hz=round(rate, 2))
                    if not console.is_terminal and now - last_status >= STATUS_EVERY_S:
                        console.print(f"  {datetime.now():%H:%M:%S}  {rows} rows, {rate:.2f} rows/s")
                        last_status = now
                    if now - last_diag >= DIAG_EVERY_S:
                        log.info("%d rows, %.2f rows/s, nulls %s, mean query ms %s", rows, rate,
                                 {k: v for k, v in nulls.items() if v},
                                 {k: round(1000 * v / cycles) for k, v in query_time.items()})
                        last_diag = now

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
        log.info("stopped: %d rows in %.0f s, nulls %s", rows, elapsed, {k: v for k, v in nulls.items() if v})
        console.print(f"\n[bold]Stopped.[/] {rows} rows in {elapsed:.0f} s written to {path}")
        state.update(force=True, state="stopping", rows=rows)

        if conn.is_connected() and not isinstance(conn, BlueDriver):
            console.print("Reading trouble codes again (Ctrl+C to skip)...")
            try:
                dtcs_end = read_codes(conn, obd.commands.GET_DTC)
                pending_end = read_codes(conn, obd.commands.GET_CURRENT_DTC)
                print_codes("Stored DTCs", dtcs_end)
                print_codes("Pending DTCs", pending_end)
                state.update(force=True, dtcs_end=dtcs_end, pending_end=pending_end)
            except KeyboardInterrupt:
                console.print("Skipped.")
        return 0
    except KeyboardInterrupt:
        console.print("\nStopped before logging started.")
        log.info("stopped before logging started")
        return 0
    finally:
        state.update(force=True, state="stopped", rows=rows)
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
