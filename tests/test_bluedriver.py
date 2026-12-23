import os
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from bluedriver import import_trip
from telemetry import read_trip


def test_import_preserves_gaps_converts_units_and_keeps_original(tmp_path):
    source = tmp_path / "Live Data.csv"
    source.write_text(
        "BlueDriver Data Log\nJul 1, 2018 6:10:48 PM\n"
        "Time (s),Engine RPM (rpm),Vehicle Speed (MPH),Engine Coolant Temperature (°F),"
        "Long Term Fuel Trim - Bank 1 (%),Control Module Voltage (V)\n"
        "0.0,,0,68,,11.2\n0.6,912,60,212,2.3,14.1\n", encoding="utf-8-sig")
    original = source.read_bytes()
    report = import_trip(source, tmp_path)
    times, columns = read_trip(report.parent / "bluedriver.csv")
    assert datetime.fromtimestamp(times[0]) == datetime(2018, 7, 1, 18, 10, 48)
    assert times[1] - times[0] == pytest.approx(0.6)
    assert columns["RPM"] == [None, 912]
    assert columns["SPEED"] == pytest.approx([0, 96.56064])
    assert columns["COOLANT_TEMP"] == pytest.approx([20, 100])
    assert columns["LONG_FUEL_TRIM_1"] == [None, 2.3]
    assert "min 14.10 V" in report.read_text()
    assert import_trip(source, tmp_path) != report
    assert source.read_bytes() == original
    assert not list(tmp_path.glob("trip_*.csv"))


def test_utf16_date_only_does_not_infer_running_engine(tmp_path, capsys):
    source = tmp_path / "DataLog.csv"
    source.write_text(
        "BlueDriver Data Log\nJan 16, 2026\n"
        "Time(s), Long Term Secondary Oxygen Sensor Trim Bank 1 (%), "
        "O2 Bank 1 - Sensor 2 - Oxygen Sensor Voltage (V), Control Module Voltage (V)\n"
        "0.00, 22.0, 0.721, 11.9\n0.50, 21.0, , 11.8\n", encoding="utf-16")
    report = import_trip(source, tmp_path)
    _, columns = read_trip(report.parent / "bluedriver.csv")
    assert columns == {"O2_B1S2": [0.721, None], "CONTROL_MODULE_VOLTAGE": [11.9, 11.8]}
    assert "Secondary Oxygen" in capsys.readouterr().out
    assert "Start time unknown" in report.read_text()
    assert "unknown (RPM not logged)" in (report.parent / "bluedriver_summary.md").read_text()
    assert report.read_text().count('<span class="status" data-status="missing">') == 3


@pytest.mark.parametrize("data", ["0, \n", "0,NaN\n", "1,930\n0,850\n", "0,930,12\n"])
def test_invalid_data_leaves_no_report(tmp_path, data):
    source = tmp_path / "data.csv"
    source.write_text("BlueDriver Data Log\nJan 1, 2026\nTime(s),Engine RPM (rpm)\n" + data)
    with pytest.raises(ValueError):
        import_trip(source, tmp_path)
    assert list(tmp_path.iterdir()) == [source]


def test_bluedriver_uses_direct_socket_without_rfcomm_binding(tmp_path):
    root = Path(__file__).resolve().parents[1]
    src = tmp_path / "src"
    src.mkdir()
    (src / "trip.sh").write_bytes((root / "src/trip.sh").read_bytes())
    python = tmp_path / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text("#!/bin/sh\nexit 0\n")
    python.chmod(0o755)
    inhibit = tmp_path / "systemd-inhibit"
    inhibit.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\nexit 1\n')
    inhibit.chmod(0o755)
    bt = tmp_path / "bluetoothctl"
    bt.write_text("#!/bin/sh\necho '    Name: BlueDriver 2.39-ABCD'\n")
    bt.chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", NO_BIND="", NO_BROWSER="1", OBD_SESSION_LOG="",
               OBD_MAC_FILE=str(tmp_path / "adapter.mac"),
               OBD_LOG_DIR=str(tmp_path), OBD_DIAG_DIR=str(tmp_path), USER="tester")
    result = subprocess.run(["bash", src / "trip.sh", "00:00:00:00:00:00"], env=env,
                            capture_output=True, text=True, timeout=5)
    assert result.returncode == 1
    assert "--port\nbluedriver:00:00:00:00:00:00" in result.stdout
    assert "No data was logged" in result.stdout
    assert "exit status 1" in next(tmp_path.glob("*_trip.log")).read_text()
