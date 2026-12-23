#!/usr/bin/env python3
"""Check the setup and gather what is needed to troubleshoot, in one text file.

Prints a checklist (Bluetooth tools, permissions, adapter, Python packages,
recent trips and logs) and saves it, with the end of the latest diagnostic
log, to <trips folder>/diagnostics/diagnose_YYYYMMDD_HHMMSS.txt. That file is
what to hand to Claude Code when something does not work.
"""

from __future__ import annotations

import grp
import os
import platform
import pwd
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.table import Table

import diagnostics
from telemetry import CONFIG_PATH, LOG_DIR, LOG_GLOB, ROOT

TAIL_LINES = 80
DEVICE = Path("/dev/rfcomm0")


def run(*cmd: str) -> str:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        return (out.stdout + out.stderr).strip()
    except (OSError, subprocess.SubprocessError) as error:
        return f"({error})"


def checks() -> list[tuple[str, bool | None, str]]:
    """(label, ok, detail); ok is None when it is only information."""
    user = pwd.getpwuid(os.getuid()).pw_name
    in_dialout = user in grp.getgrnam("dialout").gr_mem if "dialout" in {g.gr_name for g in grp.getgrall()} else False
    active_groups = {grp.getgrgid(g).gr_name for g in os.getgroups()}
    mac_file = Path(os.environ.get("OBD_MAC_FILE") or ROOT / "config" / "adapter.mac")
    mac = mac_file.read_text().strip() if mac_file.is_file() else ""
    info = run("bluetoothctl", "info", mac) if mac else ""

    rows = [
        ("App version", None, diagnostics.app_version()),
        ("Vehicle profile", CONFIG_PATH.is_file() or None, str(CONFIG_PATH)),
        ("Python", None, f"{platform.python_version()} ({sys.executable})"),
        ("Packages", None, ", ".join(f"{k} {v}" for k, v in diagnostics.package_versions().items())),
        ("rfcomm installed", shutil.which("rfcomm") is not None, shutil.which("rfcomm") or "sudo dnf install bluez-deprecated"),
        ("bluetoothctl installed", shutil.which("bluetoothctl") is not None, shutil.which("bluetoothctl") or "sudo dnf install bluez"),
        ("systemd-inhibit installed", shutil.which("systemd-inhibit") is not None, "blocks sleep during a trip"),
        ("User in dialout group", in_dialout or "dialout" in active_groups,
         "active in this session" if "dialout" in active_groups else
         ("added, but log out and back in" if in_dialout else f"sudo usermod -aG dialout {user}")),
        ("Bluetooth powered", "Powered: yes" in run("bluetoothctl", "show"), "bluetoothctl show"),
        ("Adapter saved", bool(mac), f"{mac} in {mac_file}" if mac else "picked on the next trip"),
    ]
    if mac:
        rows.append(("Adapter paired", "Paired: yes" in info, "pair it in Settings > Bluetooth"))
        rows.append(("Adapter trusted", "Trusted: yes" in info, "bluetoothctl trust " + mac))
    if re.search(r"^\s*Name:\s*BlueDriver(?:\s|$)", info, re.I | re.M):
        rows = [row for row in rows if row[0] not in {"rfcomm installed", "User in dialout group"}]
        rows.append(("BlueDriver Classic", None, "Direct Bluetooth, live data only (mode 01)"))
    else:
        rows.append(("/dev/rfcomm0", DEVICE.exists() or None,
                     run("ls", "-l", str(DEVICE)) if DEVICE.exists() else "not bound (normal outside a trip)"))
    rows.append(("Paired devices", None, run("bluetoothctl", "devices", "Paired").replace("\n", "; ") or "none"))
    return rows


def main() -> int:
    diagnostics.setup("diagnose")
    console = Console(highlight=False, record=True)
    console.print(f"[bold]OBD trip logger diagnosis[/] · {datetime.now():%Y-%m-%d %H:%M:%S}")

    table = Table(show_header=False, box=None, padding=(0, 1))
    table.add_column(width=2)
    table.add_column(style="bold")
    table.add_column(overflow="fold")
    for label, ok, detail in checks():
        mark = "[dim]·[/]" if ok is None else ("[green]✓[/]" if ok else "[bold red]✗[/]")
        table.add_row(mark, label, detail)
    console.print(table)

    trips = sorted(LOG_DIR.glob(LOG_GLOB))[-5:]
    console.print(f"\n[bold]Last trips[/] in {LOG_DIR}")
    for path in trips:
        console.print(f"  {path.name}  {sum(1 for _ in path.open(encoding='utf-8')) - 1} rows")
    if not trips:
        console.print("  none")

    logs = sorted(p for p in diagnostics.DIAG_DIR.glob("*.log") if "_diagnose" not in p.name)
    console.print(f"\n[bold]Diagnostic logs[/] in {diagnostics.DIAG_DIR}")
    for path in logs[-5:]:
        console.print(f"  {path.name}")
    if logs:
        latest = logs[-1]
        lines = latest.read_text(encoding="utf-8", errors="replace").splitlines()[-TAIL_LINES:]
        console.print(f"\n[bold]End of {latest.name}[/]")
        console.print("\n".join(lines), markup=False)

    out = diagnostics.DIAG_DIR / f"diagnose_{datetime.now():%Y%m%d_%H%M%S}.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(console.export_text(), encoding="utf-8")
    console.print(f"\n[bold]Saved:[/] {out}\nGive this file (or this folder) to Claude Code to troubleshoot.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
