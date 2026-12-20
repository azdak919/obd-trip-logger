#!/usr/bin/env python3
"""Summarize a logger CSV: min/mean/max/std per PID, plus three health flags.

Writes the report next to the CSV as <name>_summary.md and prints it.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "pids_fb20.json"
RUNNING_RPM = 400  # below this the engine is off or cranking

LTFT_LIMIT_PCT = 8.0
COOLANT_LIMIT_C = 100.0
VOLTAGE_LIMIT_V = 13.0


def load_units() -> dict[str, str]:
    try:
        with CONFIG.open(encoding="utf-8") as fh:
            return {pid["name"]: pid.get("unit", "") for pid in json.load(fh)["pids"]}
    except (OSError, ValueError, KeyError):
        return {}


def column(data: pd.DataFrame, name: str) -> pd.Series | None:
    if name not in data.columns:
        return None
    series = data[name].dropna()
    return series if not series.empty else None


def check_flags(data: pd.DataFrame, running: pd.DataFrame) -> list[str]:
    lines = []

    ltft = column(running, "LONG_FUEL_TRIM_1")
    if ltft is None:
        lines.append("- **LONG_FUEL_TRIM_1**: not logged.")
    else:
        mean = ltft.mean()
        if abs(mean) > LTFT_LIMIT_PCT:
            lines.append(
                f"- ⚠ **LONG_FUEL_TRIM_1** mean {mean:+.1f} % (limit ±{LTFT_LIMIT_PCT:g} %): "
                "check for an intake/vacuum leak, a dirty or failing MAF sensor, or injectors."
            )
        else:
            lines.append(f"- OK **LONG_FUEL_TRIM_1** mean {mean:+.1f} % (limit ±{LTFT_LIMIT_PCT:g} %).")

    coolant = column(data, "COOLANT_TEMP")
    if coolant is None:
        lines.append("- **COOLANT_TEMP**: not logged.")
    else:
        peak = coolant.max()
        if peak > COOLANT_LIMIT_C:
            lines.append(
                f"- ⚠ **COOLANT_TEMP** max {peak:.0f} °C (limit {COOLANT_LIMIT_C:g} °C): "
                "check the cooling system: coolant level, thermostat, radiator fans, water pump."
            )
        else:
            lines.append(f"- OK **COOLANT_TEMP** max {peak:.0f} °C (limit {COOLANT_LIMIT_C:g} °C).")

    voltage = column(running, "CONTROL_MODULE_VOLTAGE")
    if voltage is None:
        lines.append("- **CONTROL_MODULE_VOLTAGE**: not logged with the engine running.")
    else:
        low = voltage.min()
        if low < VOLTAGE_LIMIT_V:
            lines.append(
                f"- ⚠ **CONTROL_MODULE_VOLTAGE** min {low:.2f} V with the engine running "
                f"(limit {VOLTAGE_LIMIT_V:g} V): check the alternator, battery and connections."
            )
        else:
            lines.append(f"- OK **CONTROL_MODULE_VOLTAGE** min {low:.2f} V with the engine running.")

    return lines


def build_report(csv_path: Path) -> str:
    raw = pd.read_csv(csv_path)
    if "timestamp" not in raw.columns:
        sys.exit(f"error: {csv_path} has no timestamp column; is it a logger CSV?")
    if raw.empty:
        sys.exit(f"error: {csv_path} has no data rows.")

    times = pd.to_datetime(raw["timestamp"], errors="coerce", utc=True)
    data = raw.drop(columns="timestamp").apply(pd.to_numeric, errors="coerce")

    rpm = column(data, "RPM")
    running = data[data["RPM"] > RUNNING_RPM] if rpm is not None else data

    units = load_units()
    stats = data.agg(["min", "mean", "max", "std"]).T
    stats.insert(0, "unit", [units.get(name, "") for name in stats.index])
    stats.insert(1, "samples", data.count())
    stats.index.name = "PID"

    duration = (times.max() - times.min()).total_seconds() if times.notna().any() else 0.0
    rate = (len(raw) - 1) / duration if duration > 0 else 0.0

    lines = [
        f"# Trip summary: {csv_path.name}",
        "",
        f"- Start: {raw['timestamp'].iloc[0]}",
        f"- End: {raw['timestamp'].iloc[-1]}",
        f"- Duration: {duration / 60:.1f} min, {len(raw)} rows, {rate:.2f} rows/s",
        f"- Engine running (RPM > {RUNNING_RPM}): {len(running)} rows",
        "",
        "## Statistics",
        "",
        stats.to_markdown(floatfmt=".2f"),
        "",
        "## Flags",
        "",
        f"Fuel trim and voltage use only engine-running rows (RPM > {RUNNING_RPM}).",
        "",
        *check_flags(data, running),
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Summarize a logger CSV as Markdown.")
    parser.add_argument("csv", type=Path, help="CSV written by src/logger.py")
    args = parser.parse_args()

    if not args.csv.is_file():
        sys.exit(f"error: {args.csv} not found")

    report = build_report(args.csv)
    out = args.csv.with_name(f"{args.csv.stem}_summary.md")
    out.write_text(report, encoding="utf-8")
    print(report)
    print(f"Saved to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
