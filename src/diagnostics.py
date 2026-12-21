"""Session log for troubleshooting.

Every run (trip, demo, dashboard, analysis) appends to one plain-text log in
<trips folder>/diagnostics/. trip.sh exports FB20_SESSION_LOG so the logger,
the dashboard and the reports of one trip share a file. The 30 newest logs
are kept.
"""

from __future__ import annotations

import importlib.metadata
import logging
import os
import platform
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from telemetry import LOG_DIR, ROOT

DIAG_DIR = Path(os.environ.get("FB20_DIAG_DIR") or LOG_DIR / "diagnostics")
KEEP_LOGS = 30
FORMAT = "%(asctime)s.%(msecs)03d %(levelname)-7s %(name)s: %(message)s"
DATEFMT = "%Y-%m-%d %H:%M:%S"
PACKAGES = ("obd", "pyserial", "pandas", "rich", "tabulate", "pint")

_session_path: Path | None = None


def app_version() -> str:
    """The installed copy carries a VERSION file; the repository asks git."""
    version_file = ROOT / "VERSION"
    if version_file.is_file():
        return version_file.read_text(encoding="utf-8").strip()
    try:
        out = subprocess.run(["git", "-C", str(ROOT), "describe", "--always", "--dirty"],
                             capture_output=True, text=True, timeout=5, check=True)
        return f"git {out.stdout.strip()}"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def package_versions() -> dict[str, str]:
    versions = {}
    for name in PACKAGES:
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = "missing"
    return versions


def _prune() -> None:
    logs = sorted(DIAG_DIR.glob("*.log"))
    for old in logs[:-KEEP_LOGS]:
        try:
            old.unlink()
        except OSError:
            pass


def setup(component: str) -> tuple[logging.Logger, Path | None]:
    """Attach the session log to the root logger and record the context. Never raises."""
    global _session_path
    log = logging.getLogger(component)
    if _session_path is not None:
        return log, _session_path
    try:
        path = Path(os.environ.get("FB20_SESSION_LOG") or DIAG_DIR / f"{datetime.now():%Y%m%d_%H%M%S}_{component}.log")
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(path, encoding="utf-8")
    except OSError as error:
        print(f"warning: no diagnostic log ({error})", file=sys.stderr)
        return log, None

    handler.setFormatter(logging.Formatter(FORMAT, DATEFMT))
    handler.setLevel(logging.DEBUG)
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    root.addHandler(handler)
    _session_path = path

    versions = ", ".join(f"{k} {v}" for k, v in package_versions().items())
    log.info("start %s | app %s | python %s | %s", component, app_version(), platform.python_version(), platform.platform())
    log.info("packages: %s", versions)
    log.info("argv: %s", " ".join(sys.argv))
    log.info("env: %s", {k: v for k, v in os.environ.items() if k.startswith("FB20_") or k in ("PORT", "NO_BIND", "LAN")})

    previous_hook = sys.excepthook

    def log_uncaught(kind, value, tb):
        if not issubclass(kind, KeyboardInterrupt):
            log.critical("uncaught exception", exc_info=(kind, value, tb))
        previous_hook(kind, value, tb)

    sys.excepthook = log_uncaught
    _prune()
    return log, path
