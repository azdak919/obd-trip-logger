"""The real logger against an emulated ELM327 (skipped when ELM327-emulator is not installed)."""

import csv
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ELM = shutil.which("elm") or str(Path(sys.executable).parent / "elm")


@pytest.mark.skipif(not os.path.exists(ELM), reason="ELM327-emulator not installed")
def test_logger_against_emulator(tmp_path):
    out = tmp_path / "elm.out"
    emulator = subprocess.Popen([ELM, "-s", "car", "-b", str(out)], stdin=subprocess.PIPE, cwd=tmp_path,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(40):
            if out.exists() and out.read_text().strip():
                break
            time.sleep(0.25)
        pty = out.read_text().splitlines()[0].strip()

        env = dict(os.environ, FB20_LOG_DIR=str(tmp_path / "logs"))
        logger = subprocess.Popen([sys.executable, str(ROOT / "src" / "logger.py"), "--port", pty],
                                  env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        deadline = time.time() + 30
        logs = tmp_path / "logs"
        while time.time() < deadline:
            csvs = list(logs.glob("trip_*.csv"))
            if csvs and sum(1 for _ in csvs[0].open()) >= 6:
                break
            time.sleep(0.5)
        logger.send_signal(signal.SIGINT)
        output, _ = logger.communicate(timeout=30)
    finally:
        emulator.kill()
        emulator.wait()

    assert logger.returncode == 0, output
    assert "Stored DTCs" in output
    csv_path = next(logs.glob("trip_*.csv"))
    rows = list(csv.reader(csv_path.open()))
    assert rows[0][0] == "timestamp" and "RPM" in rows[0]
    assert len(rows) >= 6
    state = json.loads(csv_path.with_suffix(".json").read_text())
    assert state["state"] == "stopped"
    assert state["rows"] == len(rows) - 1
    assert "RPM" in state["supported"]
    session = list((logs / "diagnostics").glob("*_logger.log"))
    assert len(session) == 1
    text = session[0].read_text()
    assert "connected on" in text and "supported:" in text and "stopped:" in text
    assert "obd." in text  # python-obd's handshake is in the file, not in the terminal
