# subaru-telemetry

Read-only OBD-II logger for a 2014 Subaru Impreza (FB20),
on Fedora with a Bluetooth ELM327 adapter bound to `/dev/rfcomm0`.

The logger sends only mode 01 (live data), mode 03 (stored trouble codes) and
mode 07 (pending trouble codes) requests. It refuses anything else, so it can
never clear codes or write to the ECU. While connecting, python-obd also asks
which PIDs the car supports, including the support lists of modes 06 and 09;
those are read-only too.

| Piece | What it does |
|-------|--------------|
| `src/trip.sh` | One command for the trip: binds the adapter, opens the live dashboard, logs with sleep and lid-close blocked, then writes the summary and the report |
| `src/logger.py` | Reads trouble codes, then logs every supported PID at ~2 Hz to `logs/trip_YYYYMMDD_HHMMSS.csv`; reconnects by itself after a Bluetooth drop |
| `src/dashboard.py` | Live page at <http://127.0.0.1:8327>: checks, trouble codes, one chart per PID (drag to zoom) |
| `src/analyze.py` | Markdown summary: min/mean/max/std per PID and three health flags |
| `src/report.py` | Self-contained HTML report (works offline; can be sent to a mechanic) |
| `src/demo.sh` | Rehearsal at home with an emulated ELM327 |
| `src/connect_bt.sh` | Binds the adapter's MAC to `/dev/rfcomm0` |
| `src/diagnose.py` | Checks the setup and saves a troubleshooting file |

## Setup (once)

```bash
sudo dnf install bluez-deprecated python3   # bluez-deprecated provides rfcomm
sudo usermod -aG dialout "$USER"            # access to /dev/rfcomm0; log out and back in

python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt   # or requirements.txt, without the demo and tests
```

Pair the adapter with the ignition on (the PIN is usually `1234` or `0000`):

```bash
bluetoothctl
  power on
  scan on        # note the MAC of the OBDII / ELM327 device
  pair <MAC>
  trust <MAC>
  quit
```

The adapter must be Bluetooth Classic (SPP). BLE-only adapters do not work with `rfcomm`.

## Install as an app (optional)

```bash
packaging/install.sh
```

This puts a standalone copy in `~/.local/share/subaru-telemetry/app` (with its own
Python environment), a `subaru-telemetry` command, and **Télémétrie Subaru** in the
app menu. Clicking it runs the trip in a terminal window. The first time, it lists
the paired Bluetooth devices so you can pick the adapter; it is remembered after
that. Right-click the icon for: rehearsal without the car, the trips and reports
folder (`~/.local/share/subaru-telemetry/trajets`), and choosing another adapter.

Run `packaging/install.sh` again to update the installed copy (trips are kept);
`packaging/uninstall.sh` removes it (`--purge` also deletes the trips).

## Rehearse at home

```bash
src/demo.sh
```

An emulated car feeds the real logger and dashboard. Its values are random, so
odd numbers and flags are expected. Press `Ctrl+C` after a minute: the summary
and the HTML report should appear, as they will after the trip.

## Road trip

Before leaving: charge the laptop and the external battery, and plug the laptop
into the battery before starting.

1. Plug in the adapter and start the engine.
2. Start everything:

   ```bash
   src/trip.sh           # or click Télémétrie Subaru in the app menu
   ```

   The first time, pick the adapter in the list of paired devices (or pass its
   MAC: `src/trip.sh <MAC>`). The terminal prints the stored and pending trouble codes and the PIDs the
   ECU does not support. The dashboard opens in the browser. Wait for
   **Logging** at the top of it, then drive.
3. On arrival, press `Ctrl+C` **before** turning off the ignition: the logger
   reads the trouble codes once more, then the summary is printed and the HTML
   report opens. Everything is in `logs/`.
4. Unplug the adapter: many ELM327 clones never sleep and slowly drain the battery.

Each row is written to disk as soon as it is read, so a crash keeps everything
logged so far. If the Bluetooth link drops, the logger retries every 5 s and
continues the same file; the dashboard shows **Reconnecting** meanwhile.

The laptop can stay closed: `trip.sh` blocks sleep and the lid switch with
`systemd-inhibit` while the logger runs, and releases them when it stops.

The passenger runs the laptop. The driver keeps their eyes on the road.

### Watching from a phone (optional)

Connect the laptop to the phone's hotspot, then:

```bash
sudo firewall-cmd --add-port=8327/tcp    # until the next reboot
LAN=1 src/trip.sh
```

The terminal prints the address to open on the phone.

### Running the pieces by hand

```bash
src/connect_bt.sh <MAC>
.venv/bin/python src/dashboard.py &        # optional
.venv/bin/python src/logger.py             # Ctrl+C to stop
.venv/bin/python src/analyze.py logs/trip_YYYYMMDD_HHMMSS.csv
.venv/bin/python src/report.py logs/trip_YYYYMMDD_HHMMSS.csv
```

## When something goes wrong

Every run writes a diagnostic log: versions, the adapter handshake, trouble
codes, reconnects, errors with their tracebacks, and every 5 minutes the rate,
the PIDs that came back empty and how long each one takes to answer. The 30
newest are kept in `diagnostics/`, next to the trips (`logs/diagnostics/` in the
repository, `~/.local/share/subaru-telemetry/trajets/diagnostics/` once installed).
The logger prints the path when it starts.

```bash
subaru-telemetry diagnose            # or right-click the app: Diagnose a problem
.venv/bin/python src/diagnose.py     # from the repository
```

This checks Bluetooth, permissions, the adapter and the Python packages, then
saves everything, with the end of the latest log, to `diagnostics/diagnose_*.txt`.
Hand that file, or the whole `diagnostics/` folder, to Claude Code.

## What the checks flag

| Check | Limit | Points to |
|-------|-------|-----------|
| Mean `LONG_FUEL_TRIM_1`, engine running | more than ±8 % | intake leak, MAF sensor, injectors |
| Max `COOLANT_TEMP` | above 100 °C | coolant level, thermostat, fans, water pump |
| Min `CONTROL_MODULE_VOLTAGE`, engine running | below 13.0 V | alternator, battery, connections |

"Engine running" means RPM above 400, so readings taken before the engine
starts do not raise false alarms. The limits live in `config/pids_fb20.json`.

## Notes

- Sampling targets ~2 Hz. A Bluetooth ELM327 answers one PID at a time, so with
  15 PIDs the real rate is often lower; the logger prints it every 30 s.
- `O2_B1S1` may be reported as unsupported: the FB20 likely uses a wideband
  air/fuel sensor upstream, which the ECU does not expose as a plain O2 voltage.
- In winter the engine takes longer to warm up; the coolant chart shows when
  the thermostat opens.
- Distance is integrated from the speed PID; gaps longer than 10 s are skipped.
- Logger options: `--port`, `--hz`, `--config`, `--verbose` (see `src/logger.py --help`).
- In the charts, hover to read every value at one moment, drag across a chart to
  zoom all of them, double-click to zoom out. Arrow keys work on a focused chart.
- Third-party code: [uPlot](https://github.com/leeoniya/uPlot) (MIT) is vendored
  in `web/vendor/uplot/` so the report works offline; [Rich](https://github.com/Textualize/rich)
  (MIT) draws the terminal view.

## Tests

```bash
.venv/bin/pytest
```

The end-to-end test runs the real logger against ELM327-emulator
(CC BY-NC-SA 4.0, installed from PyPI for this personal use, never copied here).
