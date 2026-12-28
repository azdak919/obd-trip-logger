#!/usr/bin/env python3
"""Summarize a logger CSV: min/mean/max/std per PID, plus three health flags.

Writes the report next to the CSV as <name>_summary.md and prints it.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd
from rich.console import Console
from rich.markdown import Markdown

import diagnostics

from telemetry import evaluate_checks, limits, load_config, pid_meta, trip_facts


def load_frame(csv_path: Path) -> pd.DataFrame:
    raw = pd.read_csv(csv_path)
    if "timestamp" not in raw.columns:
        sys.exit(f"error: {csv_path} has no timestamp column; is it a logger CSV?")
    if raw.empty:
        sys.exit(f"error: {csv_path} has no data rows.")
    return raw


def numeric_columns(raw: pd.DataFrame) -> pd.DataFrame:
    return raw.drop(columns="timestamp").apply(pd.to_numeric, errors="coerce")


def compute_stats(data: pd.DataFrame, config: dict) -> pd.DataFrame:
    meta = pid_meta(config)
    stats = data.agg(["min", "mean", "max", "std"]).T
    stats.insert(0, "unit", [meta.get(name, {}).get("unit", "") for name in stats.index])
    stats.insert(1, "samples", data.count())
    stats.index.name = "PID"
    return stats


def to_columns(data: pd.DataFrame) -> dict[str, list[float | None]]:
    return {name: [None if pd.isna(v) else float(v) for v in data[name]] for name in data.columns}


def epoch_times(raw: pd.DataFrame) -> list[float]:
    times = pd.to_datetime(raw["timestamp"], errors="coerce", utc=True)
    return [t.timestamp() for t in times if not pd.isna(t)]


def flag_lines(checks: list[dict]) -> list[str]:
    lines = []
    for check in checks:
        pid = check["pid"]
        if check["status"] == "missing":
            lines.append(f"- **{pid}**: {check['value_text']}.")
        elif check["status"] == "flag":
            lines.append(f"- ⚠ **{pid}** {check['value_text']} ({check['limit_text']}): {check['advice']}")
        else:
            lines.append(f"- OK **{pid}** {check['value_text']} ({check['limit_text']}).")
    return lines


def build_report(csv_path: Path, config: dict) -> str:
    raw = load_frame(csv_path)
    data = numeric_columns(raw)
    columns = to_columns(data)
    facts = trip_facts(epoch_times(raw), columns)
    rpm_floor = limits(config)["running_rpm"]
    running = "unknown (RPM not logged)"
    if "RPM" in data and data["RPM"].notna().any():
        running = f'{int((data["RPM"] > rpm_floor).sum())} rows'

    distance = facts["distance_km"]
    lines = [
        f"# Trip summary: {csv_path.name}",
        "",
        f"- Start: {raw['timestamp'].iloc[0]}",
        f"- End: {raw['timestamp'].iloc[-1]}",
        f"- Duration: {facts['duration_s'] / 60:.1f} min, {len(raw)} rows, {facts['rate_hz']:.2f} rows/s",
        f"- Distance (from speed): {distance:.1f} km" if distance is not None else "- Distance: speed not logged",
        f"- Engine running (RPM > {rpm_floor:g}): {running}",
        "",
        "## Statistics",
        "",
        compute_stats(data, config).to_markdown(floatfmt=".2f"),
        "",
        "## Flags",
        "",
        f"Fuel trim and voltage use only engine-running rows (RPM > {rpm_floor:g}).",
        "",
        *flag_lines(evaluate_checks(config, columns)),
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Summarize a logger CSV as Markdown.")
    parser.add_argument("csv", type=Path, help="CSV written by src/logger.py")
    args = parser.parse_args()
    log, _ = diagnostics.setup("analyze")

    if not args.csv.is_file():
        sys.exit(f"error: {args.csv} not found")

    report = build_report(args.csv, load_config())
    out = args.csv.with_name(f"{args.csv.stem}_summary.md")
    out.write_text(report, encoding="utf-8")
    log.info("summary written to %s", out)
    if sys.stdout.isatty():
        Console().print(Markdown(report))
    else:
        print(report)
    print(f"Saved to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
