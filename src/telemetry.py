"""Shared helpers: config, CSV reading, health checks, trip facts, downsampling.

Pure standard library, so the logger and the dashboard server stay light.
"""

from __future__ import annotations

import csv
import json
import math
import os
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROFILE_DIR = ROOT / "config" / "profiles"
PROFILE = os.environ.get("OBD_PROFILE") or "generic"
CONFIG_PATH = Path(os.environ.get("OBD_CONFIG") or PROFILE_DIR / f"{PROFILE}.json")
LOG_DIR = Path(os.environ.get("OBD_LOG_DIR") or ROOT / "logs")
LOG_GLOB = "trip_*.csv"

DIGITS_BY_UNIT = {"rpm": 0, "km/h": 0, "°C": 0, "%": 1, "g/s": 2, "°": 1, "V": 2,
                  "s": 0, "min": 0, "km": 0, "mA": 3, "λ": 3, "": 0}
MAX_GAP_S = 10.0  # longer gaps (Bluetooth drop, reconnect) are not integrated


def load_config(path: Path = CONFIG_PATH) -> dict:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def pid_meta(config: dict) -> dict[str, dict]:
    """name -> {name, label, unit, digits} for every configured PID."""
    meta = {}
    for pid in config["pids"]:
        unit = pid.get("unit", "")
        meta[pid["name"]] = {
            "name": pid["name"],
            "label": pid.get("description", pid["name"]),
            "unit": unit,
            "digits": DIGITS_BY_UNIT.get(unit, 2),
        }
    return meta


def limits(config: dict) -> dict:
    checks = config.get("checks", {})
    return {
        "running_rpm": float(checks.get("running_rpm", 400)),
        "ltft": float(checks.get("ltft_abs_mean_pct", 8.0)),
        "coolant": float(checks.get("coolant_max_c", 100.0)),
        "voltage": float(checks.get("voltage_min_v", 13.0)),
    }


def reference_lines(config: dict) -> dict[str, list[dict]]:
    """Threshold lines drawn on the charts, keyed by PID name."""
    lim = limits(config)
    return {
        "LONG_FUEL_TRIM_1": [
            {"value": lim["ltft"], "label": f"+{lim['ltft']:g} %"},
            {"value": -lim["ltft"], "label": f"−{lim['ltft']:g} %"},
        ],
        "COOLANT_TEMP": [{"value": lim["coolant"], "label": f"{lim['coolant']:g} °C limit"}],
        "CONTROL_MODULE_VOLTAGE": [{"value": lim["voltage"], "label": f"{lim['voltage']:g} V minimum"}],
    }


def to_float(text: str | None) -> float | None:
    if text is None or text == "":
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    return None if math.isnan(value) or math.isinf(value) else value


def parse_time(text: str) -> float | None:
    """ISO timestamp -> epoch seconds."""
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def read_trip(path: Path) -> tuple[list[float], dict[str, list[float | None]]]:
    """Read a logger CSV into epoch-second times and one value list per column."""
    times: list[float] = []
    columns: dict[str, list[float | None]] = {}
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if not header or header[0] != "timestamp":
            raise ValueError(f"{path} is not a logger CSV (no timestamp column)")
        names = header[1:]
        columns = {name: [] for name in names}
        for row in reader:
            if not row:
                continue
            t = parse_time(row[0])
            if t is None:
                continue
            times.append(t)
            for i, name in enumerate(names, start=1):
                columns[name].append(to_float(row[i]) if i < len(row) else None)
    return times, columns


def newest_log(log_dir: Path = LOG_DIR) -> Path | None:
    logs = sorted(log_dir.glob(LOG_GLOB))
    return logs[-1] if logs else None


def running_mask(config: dict, columns: dict[str, list[float | None]], length: int) -> list[bool]:
    """Only a measured RPM above the configured floor confirms a running engine."""
    rpm = columns.get("RPM")
    if not rpm:
        return [False] * length
    floor = limits(config)["running_rpm"]
    return [v is not None and v > floor for v in rpm]


def _values(columns: dict, name: str, mask: list[bool] | None = None) -> list[float]:
    values = columns.get(name) or []
    if mask is None:
        return [v for v in values if v is not None]
    return [v for v, keep in zip(values, mask) if keep and v is not None]


def evaluate_checks(config: dict, columns: dict[str, list[float | None]]) -> list[dict]:
    """The three health checks. Fuel trim and voltage use engine-running samples only."""
    lim = limits(config)
    length = max((len(v) for v in columns.values()), default=0)
    mask = running_mask(config, columns, length)
    results = []

    ltft = _values(columns, "LONG_FUEL_TRIM_1", mask)
    check = {
        "key": "ltft",
        "pid": "LONG_FUEL_TRIM_1",
        "label": "Long-term fuel trim",
        "limit_text": f"limit ±{lim['ltft']:g} %",
        "advice": "Check for an intake/vacuum leak, a dirty or failing MAF sensor, or injectors.",
    }
    if ltft:
        mean = sum(ltft) / len(ltft)
        check.update(value=mean, value_text=f"mean {mean:+.1f} %",
                     status="flag" if abs(mean) > lim["ltft"] else "ok")
    else:
        check.update(value=None, value_text="not logged", status="missing")
    results.append(check)

    coolant = _values(columns, "COOLANT_TEMP")
    check = {
        "key": "coolant",
        "pid": "COOLANT_TEMP",
        "label": "Coolant temperature",
        "limit_text": f"limit {lim['coolant']:g} °C",
        "advice": "Check the cooling system: coolant level, thermostat, radiator fans, water pump.",
    }
    if coolant:
        peak = max(coolant)
        check.update(value=peak, value_text=f"max {peak:.0f} °C",
                     status="flag" if peak > lim["coolant"] else "ok")
    else:
        check.update(value=None, value_text="not logged", status="missing")
    results.append(check)

    voltage = _values(columns, "CONTROL_MODULE_VOLTAGE", mask)
    check = {
        "key": "voltage",
        "pid": "CONTROL_MODULE_VOLTAGE",
        "label": "Charging voltage",
        "limit_text": f"minimum {lim['voltage']:g} V",
        "advice": "Check the alternator, battery and connections.",
    }
    if voltage:
        low = min(voltage)
        check.update(value=low, value_text=f"min {low:.2f} V",
                     status="flag" if low < lim["voltage"] else "ok")
    else:
        check.update(value=None, value_text="not logged with the engine running", status="missing")
    results.append(check)

    return results


def trip_facts(times: list[float], columns: dict[str, list[float | None]]) -> dict:
    """Duration, distance (integrated speed, gaps skipped), average moving speed, fuel used."""
    facts = {"rows": len(times), "duration_s": 0.0, "distance_km": None,
             "moving_avg_kmh": None, "fuel_used_pct": None, "rate_hz": 0.0}
    if len(times) < 2:
        return facts
    facts["duration_s"] = times[-1] - times[0]
    if facts["duration_s"] > 0:
        facts["rate_hz"] = (len(times) - 1) / facts["duration_s"]

    speed = columns.get("SPEED")
    if speed and any(v is not None for v in speed):
        distance_km = 0.0
        moving_s = 0.0
        for i in range(1, len(times)):
            dt = times[i] - times[i - 1]
            a, b = speed[i - 1], speed[i]
            if a is None or b is None or dt <= 0 or dt > MAX_GAP_S:
                continue
            distance_km += (a + b) / 2 * dt / 3600
            if (a + b) / 2 > 1:
                moving_s += dt
        facts["distance_km"] = distance_km
        if moving_s > 0:
            facts["moving_avg_kmh"] = distance_km / (moving_s / 3600)

    fuel = [v for v in columns.get("FUEL_LEVEL") or [] if v is not None]
    if len(fuel) >= 10:
        # Average the first and last minute or so: the sender sloshes.
        n = max(1, min(len(fuel) // 10, 120))
        facts["fuel_used_pct"] = sum(fuel[:n]) / n - sum(fuel[-n:]) / n
    return facts


def downsample(times: list[float], columns: dict[str, list[float | None]], max_points: int):
    """Bucket means, so long trips stay light to draw. Returns (times, columns, bucket_s)."""
    n = len(times)
    if n <= max_points or max_points < 1:
        return times, columns, 0.0
    size = math.ceil(n / max_points)
    out_t: list[float] = []
    out_c: dict[str, list[float | None]] = {name: [] for name in columns}
    for start in range(0, n, size):
        stop = min(start + size, n)
        out_t.append(sum(times[start:stop]) / (stop - start))
        for name, values in columns.items():
            chunk = [v for v in values[start:stop] if v is not None]
            out_c[name].append(sum(chunk) / len(chunk) if chunk else None)
    bucket_s = (times[-1] - times[0]) / max(1, len(out_t) - 1)
    return out_t, out_c, bucket_s


def chart_payload(config: dict, times: list[float], columns: dict[str, list[float | None]]) -> dict:
    """The shape web/charts.js draws: times in ms, one series per logged PID."""
    meta = pid_meta(config)
    series = []
    for name, values in columns.items():
        info = meta.get(name, {"name": name, "label": name, "unit": "", "digits": 2})
        digits = info["digits"] + 1
        series.append({**info, "values": [None if v is None else round(v, digits) for v in values]})
    return {
        "times": [round(t * 1000) for t in times],
        "series": series,
        "refs": reference_lines(config),
    }
