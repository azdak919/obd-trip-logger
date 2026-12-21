import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_py(code_or_script, env_extra, *args):
    env = dict(os.environ, **env_extra)
    cmd = [sys.executable] + ([str(code_or_script)] if isinstance(code_or_script, Path) else ["-c", code_or_script])
    return subprocess.run(cmd + list(args), capture_output=True, text=True, env=env, cwd=ROOT / "src", timeout=60)


def test_session_log_records_context_and_crashes(tmp_path):
    log = tmp_path / "session.log"
    result = run_py("import diagnostics, logging; diagnostics.setup('probe'); logging.getLogger('probe').info('hello'); 1/0",
                    {"FB20_SESSION_LOG": str(log)})
    assert result.returncode != 0
    text = log.read_text()
    assert "start probe | app " in text and "packages: obd " in text
    assert "probe: hello" in text
    assert "uncaught exception" in text and "ZeroDivisionError" in text


def test_logs_are_pruned(tmp_path):
    diag = tmp_path / "diagnostics"
    diag.mkdir()
    for i in range(40):
        (diag / f"20260101_0000{i:02d}_old.log").write_text("x")
    run_py("import diagnostics; diagnostics.setup('probe')", {"FB20_DIAG_DIR": str(diag), "FB20_SESSION_LOG": ""})
    assert len(list(diag.glob("*.log"))) == 30


def test_diagnose_writes_a_troubleshooting_file(tmp_path):
    diag = tmp_path / "logs" / "diagnostics"
    diag.mkdir(parents=True)
    (diag / "20261220_080000_trip.log").write_text("2026-12-20 08:00:00.000 INFO    trip.sh: start\n")
    result = run_py(ROOT / "src" / "diagnose.py", {"FB20_LOG_DIR": str(tmp_path / "logs"), "FB20_SESSION_LOG": ""})
    assert result.returncode == 0, result.stderr
    saved = list(diag.glob("diagnose_*.txt"))
    assert len(saved) == 1
    text = saved[0].read_text()
    assert "rfcomm installed" in text and "Packages" in text
    assert "trip.sh: start" in text
