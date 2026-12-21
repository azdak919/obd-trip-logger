import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC))

START = datetime(2026, 12, 20, 8, 0, 0, tzinfo=timezone(timedelta(hours=-5)))


def write_trip(path: Path, rows: list[dict], step_s: float = 0.5) -> Path:
    names = list(rows[0])
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["timestamp"] + names)
        for i, row in enumerate(rows):
            t = START + timedelta(seconds=i * step_s)
            writer.writerow([t.isoformat(timespec="milliseconds")] + ["" if row[n] is None else row[n] for n in names])
    return path


def bad_trip_rows() -> list[dict]:
    """10 rows engine off, then 390 rows at 100 km/h with a lean trim and an overheating engine."""
    rows = []
    for i in range(400):
        running = i >= 10
        rows.append({
            "RPM": 2000.0 if running else 0.0,
            "SPEED": 100.0 if running else 0.0,
            "LONG_FUEL_TRIM_1": 10.0 if running else None,
            "COOLANT_TEMP": 60.0 + i * 0.1,  # ends at 99.9 ...
            "CONTROL_MODULE_VOLTAGE": 14.1 if running else 12.3,
            "FUEL_LEVEL": 60.0 - i * 0.01,
        })
    rows[-1]["COOLANT_TEMP"] = 101.0  # ... then one reading over the limit
    return rows


@pytest.fixture
def bad_trip(tmp_path: Path) -> Path:
    path = write_trip(tmp_path / "trip_20261220_080000.csv", bad_trip_rows())
    state = {"state": "stopped", "reconnects": 1, "dtcs_start": [["P0171", "System Too Lean (Bank 1)"]],
             "pending_start": [], "dtcs_end": None, "pending_end": None, "unsupported": ["O2_B1S1"]}
    path.with_suffix(".json").write_text(json.dumps(state), encoding="utf-8")
    return path


@pytest.fixture
def config():
    # The checks below are written against the FB20 example profile's limits.
    from telemetry import PROFILE_DIR, load_config
    return load_config(PROFILE_DIR / "subaru-impreza-fb20.json")
