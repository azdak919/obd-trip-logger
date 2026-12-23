"""Import BlueDriver Live Data exports into a separate folder for offline analysis."""

import argparse
import csv
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from analyze import build_report
from report import build_html
from telemetry import LOG_DIR, load_config, to_float

# Match the entire heading including its unit. Secondary O2 trim, absolute
# load and adapter voltage are different signals from their ECU counterparts.
FIELDS = {
    "engine rpm (rpm)": "RPM",
    "vehicle speed (km/h)": "SPEED",
    "vehicle speed (kmh)": "SPEED",
    "vehicle speed (mph)": "SPEED",
    "calculated engine load (%)": "ENGINE_LOAD",
    "calculated load value (%)": "ENGINE_LOAD",
    "engine coolant temperature (°c)": "COOLANT_TEMP",
    "intake air temperature (°c)": "INTAKE_TEMP",
    "ambient air temperature (°c)": "AMBIANT_AIR_TEMP",
    "mass air flow rate (g/s)": "MAF",
    "mass air flow sensor air flow rate (g/s)": "MAF",
    "maf air flow rate (g/s)": "MAF",
    "throttle position (%)": "THROTTLE_POS",
    "absolute throttle position (%)": "THROTTLE_POS",
    "short term fuel trim bank 1 (%)": "SHORT_FUEL_TRIM_1",
    "long term fuel trim bank 1 (%)": "LONG_FUEL_TRIM_1",
    "o2 bank 1 sensor 1 oxygen sensor voltage (v)": "O2_B1S1",
    "o2 bank 1 sensor 2 oxygen sensor voltage (v)": "O2_B1S2",
    "catalyst temperature bank 1 sensor 1 (°c)": "CATALYST_TEMP_B1S1",
    "control module voltage (v)": "CONTROL_MODULE_VOLTAGE",
    "timing advance for #1 cylinder (°)": "TIMING_ADVANCE",
    "fuel level input (%)": "FUEL_LEVEL",
}


def start_time(text: str) -> tuple[datetime, bool]:
    text = " ".join(text.replace(",", " ").split())
    for date in ("%b %d %Y", "%B %d %Y", "%Y-%m-%d", "%d %b %Y"):
        for clock in (" %I:%M:%S %p", " %H:%M:%S", ""):
            try:
                return datetime.strptime(text, date + clock).astimezone(), bool(clock)
            except ValueError:
                pass
    raise ValueError("Unknown BlueDriver date. Supply --start YYYY-MM-DDTHH:MM:SS.")


def convert(source: Path, start: datetime | None = None) -> tuple[str, str]:
    raw = source.read_bytes()
    encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    lines = iter(raw.decode(encoding).splitlines())
    if "bluedriver" not in next(lines, "").lower():
        raise ValueError("Expected a BlueDriver Live Data CSV export.")
    date = next(lines, "").strip('" ')
    note = "BlueDriver Live Data."
    if start is None:
        start, has_clock = start_time(date)
        if not has_clock:
            note += " Start time unknown. Times are elapsed from 00:00, not local clock readings."
    header = next(lines, "")
    delimiter = ";" if ";" in header else ","
    names = next(csv.reader([header], delimiter=delimiter))
    if not names or names[0].lower().replace(" ", "") not in ("time(s)", "temps(s)"):
        raise ValueError("Expected a Time (s) column after the BlueDriver date.")
    fields = {}
    for i, label in enumerate(names[1:], 1):
        key = re.sub(r"[-:\s]+", " ", label.lower()).strip()
        pid = FIELDS.get(key.replace("(°f)", "(°c)"))
        if pid:
            fields.setdefault(pid, (i, key))
    if not fields:
        raise ValueError("No supported BlueDriver columns. Select Engine RPM and Vehicle Speed in Live Data.")
    selected = {index for index, _ in fields.values()}
    skipped = [name.strip() for i, name in enumerate(names[1:], 1) if i not in selected and name.strip()]
    if skipped:
        print("Skipped columns:", ", ".join(name for name in skipped if name.isprintable()))
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["timestamp", *fields])
    previous = 0.0
    has_data = False
    for line, row in enumerate(csv.reader(lines, delimiter=delimiter, skipinitialspace=True), 4):
        if not any(cell.strip() for cell in row):
            continue
        seconds = to_float(row[0].replace(",", "."))
        if seconds is None or seconds < previous or any(cell.strip() for cell in row[len(names):]):
            raise ValueError(f"Invalid elapsed time or extra data on row {line}.")
        previous = seconds
        values = []
        for index, key in fields.values():
            value = to_float(row[index].replace(",", ".")) if index < len(row) else None
            if value is not None:
                has_data = True
                if key.endswith("(mph)"):
                    value *= 1.609344
                elif key.endswith("(°f)"):
                    value = (value - 32) / 1.8
            values.append(value)
        timestamp = start + timedelta(seconds=seconds)
        writer.writerow([timestamp.isoformat(timespec="milliseconds"), *values])
    if not has_data:
        raise ValueError("No numeric samples in supported BlueDriver columns.")
    note += f" Imported {len(fields)} of {sum(bool(n.strip()) for n in names[1:])} sensor columns."
    return output.getvalue(), note


def import_trip(source: Path, folder: Path, start: datetime | None = None) -> Path:
    data, note = convert(source, start)
    config = load_config()
    folder.mkdir(parents=True, exist_ok=True)
    # Keep imported sessions out of the live dashboard's trip_*.csv search.
    date = data.partition("\n")[2][:10]
    dest = Path(tempfile.mkdtemp(prefix=f"BlueDriver_{date}_", dir=folder))
    trip = dest / "bluedriver.csv"
    html = dest / "bluedriver_report.html"
    try:
        trip.write_text(data, encoding="utf-8")
        summary = build_report(trip, config)
        (dest / "bluedriver_summary.md").write_text(note + "\n\n" + summary, encoding="utf-8")
        html.write_text(build_html(trip, config, source_note=note), encoding="utf-8")
    except BaseException:
        shutil.rmtree(dest)
        raise
    print(note)
    return html


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--start", type=datetime.fromisoformat, help="override local start time (ISO format)")
    args = parser.parse_args()
    try:
        html = import_trip(args.csv, LOG_DIR, args.start.astimezone() if args.start else None)
    except (ValueError, OSError, OverflowError, csv.Error) as error:
        sys.exit(f"Import failed: {error}")
    print(f"Report: {html}")
    if not os.getenv("NO_BROWSER") and shutil.which("xdg-open") and (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        subprocess.Popen(["xdg-open", str(html)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return 0


if __name__ == "__main__":
    sys.exit(main())
