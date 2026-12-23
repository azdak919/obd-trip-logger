#!/usr/bin/env python3
"""Build a self-contained HTML trip report: checks, trouble codes, charts, statistics.

Writes <name>_report.html next to the CSV. The file works offline and can be
sent to a mechanic as is.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from html import escape
from pathlib import Path

import diagnostics
from analyze import compute_stats, epoch_times, load_frame, numeric_columns, to_columns
from telemetry import (ROOT, chart_payload, downsample, evaluate_checks, limits, load_config, pid_meta,
                       trip_facts)

WEB_DIR = ROOT / "web"
MAX_POINTS = 20000
STATUS_LABEL = {"ok": "OK", "flag": "Check", "missing": "Not logged"}


def fmt(value, digits: int) -> str:
    if value is None or value != value:  # None or NaN
        return "–"
    return f"{value:,.{digits}f}".replace("-", "−")


def duration_text(seconds: float) -> str:
    minutes = round(seconds / 60)
    return f"{minutes // 60} h {minutes % 60:02d} min" if minutes >= 60 else f"{minutes} min"


def codes_html(title: str, codes) -> str:
    if codes is None:
        body = "<p>Not read.</p>"
    elif not codes:
        body = "<p>None.</p>"
    else:
        items = "".join(f"<li><code>{escape(code)}</code>{escape(desc or '(no description)')}</li>"
                        for code, desc in codes)
        body = f'<ul class="codes">{items}</ul>'
    return f'<div><p class="muted">{escape(title)}</p>{body}</div>'


def read_state(csv_path: Path) -> dict | None:
    try:
        return json.loads(csv_path.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def minute_table(times: list[float], columns: dict, meta: dict) -> str:
    """Per-minute means: the table view behind the charts."""
    buckets: dict[int, list[int]] = {}
    for i, t in enumerate(times):
        buckets.setdefault(int(t // 60), []).append(i)
    names = list(columns)
    head = "".join(f"<th>{escape(meta.get(n, {}).get('label', n))}<br><span class='muted'>"
                   f"{escape(meta.get(n, {}).get('unit', ''))}</span></th>" for n in names)
    rows = []
    for minute, idx in buckets.items():
        cells = []
        for n in names:
            vals = [columns[n][i] for i in idx if columns[n][i] is not None]
            digits = meta.get(n, {}).get("digits", 2)
            cells.append(f"<td>{fmt(sum(vals) / len(vals) if vals else None, digits)}</td>")
        rows.append(f"<tr><td>{datetime.fromtimestamp(minute * 60):%H:%M}</td>{''.join(cells)}</tr>")
    return (f'<div class="table-wrap"><table><thead><tr><th>Minute</th>{head}</tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table></div>")


def build_html(csv_path: Path, config: dict, *, source_note: str = "") -> str:
    raw = load_frame(csv_path)
    data = numeric_columns(raw)
    columns = to_columns(data)
    times = epoch_times(raw)
    if len(times) != len(raw):
        sys.exit(f"error: {csv_path} has unreadable timestamps")
    meta = pid_meta(config)
    facts = trip_facts(times, columns)
    checks = evaluate_checks(config, columns)
    state = read_state(csv_path) or {}
    rpm_floor = limits(config)["running_rpm"]

    chart_times, chart_columns, bucket_s = downsample(times, columns, MAX_POINTS)
    chart = chart_payload(config, chart_times, chart_columns)
    chart_json = json.dumps(chart, ensure_ascii=False, allow_nan=False).replace("</", "<\\/")

    start = datetime.fromtimestamp(times[0])
    end = datetime.fromtimestamp(times[-1])
    fact_items = [
        ("Date", f"{start:%Y-%m-%d}"),
        ("Time", f"{start:%H:%M} – {end:%H:%M}"),
        ("Duration", duration_text(facts["duration_s"])),
        ("Distance", "–" if facts["distance_km"] is None else f"{facts['distance_km']:.1f} km"),
        ("Average moving speed", "–" if facts["moving_avg_kmh"] is None else f"{facts['moving_avg_kmh']:.0f} km/h"),
        ("Tank level change", "–" if facts["fuel_used_pct"] is None else f"{-facts['fuel_used_pct']:.1f} %"),
        ("Samples", f"{facts['rows']:,} at {facts['rate_hz']:.2f}/s"),
    ]
    if state.get("reconnects"):
        fact_items.append(("Bluetooth reconnects", str(state["reconnects"])))
    facts_html = "".join(f"<span>{escape(k)} <strong>{escape(v)}</strong></span>" for k, v in fact_items)

    check_cards = []
    for c in checks:
        advice = f'<p class="advice">{escape(c["advice"])}</p>' if c["status"] == "flag" else ""
        check_cards.append(
            f'<div class="card check"><h3>{escape(c["label"])}</h3>'
            f'<p class="value">{escape(c["value_text"])}</p>'
            f'<span class="status" data-status="{c["status"]}">{STATUS_LABEL[c["status"]]}</span>'
            f'<span class="limit">  {escape(c["limit_text"])}</span>{advice}</div>')

    codes = [codes_html("Stored at start", state.get("dtcs_start")),
             codes_html("Pending at start", state.get("pending_start"))]
    if state.get("dtcs_end") is not None:
        codes += [codes_html("Stored at end", state.get("dtcs_end")),
                  codes_html("Pending at end", state.get("pending_end"))]
    if not state:
        codes = ['<p class="muted">No logger state file next to this CSV, so no trouble codes.</p>']
        if source_note:
            codes = ['<p class="muted">Trouble codes were not included in this data export.</p>']
    elif state.get("unsupported"):
        codes.append(f'<p class="muted">Not supported by the ECU: {escape(", ".join(state["unsupported"]))}</p>')

    stats = compute_stats(data, config)
    stat_rows = []
    for name, row in stats.iterrows():
        digits = meta.get(name, {}).get("digits", 2)
        label = meta.get(name, {}).get("label", name)
        stat_rows.append(
            f"<tr><td>{escape(label)} <span class='muted'>{escape(name)}</span></td>"
            f"<td>{escape(row['unit'])}</td><td>{int(row['samples']):,}</td>"
            + "".join(f"<td>{fmt(row[k], digits + (1 if k == 'std' else 0))}</td>" for k in ("min", "mean", "max", "std"))
            + "</tr>")

    sampling_note = (f"Charts show averages over about {bucket_s:.0f} s; the tables use every sample."
                     if bucket_s else "Charts show every sample.")
    style = (WEB_DIR / "vendor" / "uplot" / "uPlot.min.css").read_text(encoding="utf-8") \
        + (WEB_DIR / "style.css").read_text(encoding="utf-8")
    script = ("/* uPlot, MIT License, Copyright (c) 2022 Leon Sorokin */\n"
              + (WEB_DIR / "vendor" / "uplot" / "uPlot.iife.min.js").read_text(encoding="utf-8") + "\n"
              + (WEB_DIR / "charts.js").read_text(encoding="utf-8"))
    title = f"Trip report, {start:%Y-%m-%d %H:%M}"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<style>{style}</style>
</head>
<body>
<main>
  <div class="topbar"><h1>{escape(title)}</h1></div>
  <p class="muted">{escape(config.get("vehicle", ""))} · {escape(csv_path.name)}</p>
  {f'<p>{escape(source_note)}</p>' if source_note else ''}
  <div class="facts">{facts_html}</div>

  <h2>Checks</h2>
  <p class="muted">Fuel trim and voltage use only samples with the engine running (RPM above {rpm_floor:g}).</p>
  <div class="checks">{''.join(check_cards)}</div>

  <h2>Trouble codes</h2>
  <div class="card codes-grid">{''.join(codes)}</div>

  <h2>Charts</h2>
  <p class="muted">Hover a chart to read every value at one moment; drag across one to zoom all of them, double-click to zoom out. {escape(sampling_note)}</p>
  <div class="charts" id="charts"></div>

  <h2>Statistics</h2>
  <div class="table-wrap"><table>
    <thead><tr><th>PID</th><th>Unit</th><th>Samples</th><th>Min</th><th>Mean</th><th>Max</th><th>Std</th></tr></thead>
    <tbody>{''.join(stat_rows)}</tbody>
  </table></div>

  <details><summary>Per-minute averages</summary>{minute_table(times, columns, meta)}</details>
</main>
<script type="application/json" id="trip-data">{chart_json}</script>
<script>{script}</script>
<script>
  new TelemetryCharts(document.getElementById("charts"), {{ readout: "mean" }})
    .update(JSON.parse(document.getElementById("trip-data").textContent));
</script>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a self-contained HTML trip report.")
    parser.add_argument("csv", type=Path, help="CSV written by src/logger.py")
    args = parser.parse_args()
    log, _ = diagnostics.setup("report")
    if not args.csv.is_file():
        sys.exit(f"error: {args.csv} not found")

    out = args.csv.with_name(f"{args.csv.stem}_report.html")
    out.write_text(build_html(args.csv, load_config()), encoding="utf-8")
    log.info("report written to %s", out)
    print(f"Report: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
