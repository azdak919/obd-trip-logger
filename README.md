# obd-trip-logger

Record a car's OBD-II data during a trip from a Linux laptop and a Bluetooth
ELM327 or BlueDriver Classic adapter. A live dashboard shows the data. Afterwards
you get an offline HTML report with zoomable charts and three health checks.

**Strictly read-only.** The logger sends only mode 01 (live data), mode 03
(stored trouble codes) and mode 07 (pending trouble codes) requests, and
refuses anything else, so it can never clear codes or write to the ECU. While
connecting, python-obd also asks which PIDs the car supports, including the
support lists of modes 06 and 09; those are read-only too.

> Tested with an emulated ELM327 and live data from a BlueDriver OSAPI 2.39
> on a Subaru Impreza. BlueDriver support is limited to live measurements.

| Piece | What it does |
|-------|--------------|
| `src/trip.sh` | One command for a trip: binds the adapter, opens the live dashboard, logs with sleep and lid-close blocked, then writes the summary and the report |
| `src/logger.py` | Logs supported measurements to `logs/trip_YYYYMMDD_HHMMSS.csv`, reconnects after a Bluetooth drop and reads trouble codes with ELM327 |
| `src/bluedriver_live.py` | Direct Bluetooth Classic connection for BlueDriver mode 01 data |
| `src/dashboard.py` | Live page at <http://127.0.0.1:8327>: checks, trouble codes, one chart per PID |
| `src/report.py` | Self-contained HTML report that works offline and can be sent to a mechanic |
| `src/analyze.py` | Markdown summary: min/mean/max/std per PID and the health checks |
| `src/diagnose.py` | Checks the setup and saves a troubleshooting file |
| `src/demo.sh` | Rehearsal without a car, with an emulated ELM327 |
| `src/connect_bt.sh` | Binds the adapter's Bluetooth address to `/dev/rfcomm0` |
| `config/profiles/` | Vehicle profiles: PIDs to log and check limits |
| `packaging/` | Installs a standalone copy with an app-menu entry |

## Requirements

- Linux with BlueZ and systemd. Tested on Fedora; the package names below are Fedora's.
- Python 3.11 or later.
- A **Bluetooth Classic (SPP)** ELM327 or BlueDriver adapter. BLE-only adapters are not supported.
- A car with an OBD-II port (most cars from 1996 in the US, 1998 in Canada, 2001 in the EU).

### BlueDriver

For **live logging on the laptop**, pair BlueDriver in Linux Bluetooth settings,
close any other app connected to the adapter and launch OBD Trip Logger.
Select BlueDriver on the first run or use `obd-trip-logger --choose-adapter`.
The launcher recognizes the Bluetooth name and opens RFCOMM channel 1 directly.
No phone, sudo, dialout group or /dev/rfcomm0 binding is needed.

This community implementation uses the [documented BlueDriver message format](https://github.com/sjalkote/bluedriver-reverse-engineering#wire-encoding)
over Bluetooth Classic. It verifies the adapter identity and the car's supported
PID list, then reads one mode 01 PID at a time. The supplied profiles use PIDs
below 0x60. With 14 readings, one full sample took about 1.3 seconds on OSAPI
2.39. The expanded Impreza profile reads up to 38 supported numeric signals
on the test car, taking about 3.5 seconds per full scan. Values in one row
are acquired sequentially. Trouble codes are marked as unread. Other firmware
versions are untested.

The charts distinguish engine intake air (PID 0F) from outside air (PID 46,
named `AMBIANT_AIR_TEMP` in python-OBD). Outside air appears only if the
vehicle supports it. Intake air can warm up while idling.

For **offline reports with BlueDriver**, record Live Data in the BlueDriver
phone app. Include Engine RPM, Vehicle Speed, Engine Coolant Temperature,
Long Term Fuel Trim Bank 1 and Control Module Voltage if available. Share
the session as CSV, transfer it to the laptop, then right-click the installed
app and choose **Import BlueDriver CSV**, or run:

```bash
obd-trip-logger import "/path/to/Live Data.csv"
# From the repository:
.venv/bin/python src/bluedriver.py "/path/to/Live Data.csv"
```

Each import creates a separate BlueDriver folder under the trips directory
with a converted CSV, a Markdown summary and an offline HTML report.
The source file stays intact. The importer recognizes English sensor headings
in UTF-8 or UTF-16 exports with a title, date and Time (s) column. It converts
mph and °F to km/h and °C, lists skipped columns and leaves missing readings
blank. If the export omits the start time, the report counts from 00:00.
Use `--start 2026-01-16T15:00:09` after the filename to supply the local
start time or override an unrecognized date. A CSV export does not provide
live readings or trouble codes.

## Setup

```bash
sudo dnf install bluez python3
# The next two commands are only for ELM327:
sudo dnf install bluez-deprecated                 # provides rfcomm
sudo usermod -aG dialout "$USER"                  # access to /dev/rfcomm0; log out and back in

git clone https://github.com/azdak919/obd-trip-logger.git
cd obd-trip-logger
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt     # or requirements.txt, without the demo and tests
```

Pair the adapter once, with the ignition on: Settings → Bluetooth, or
`bluetoothctl` (`scan on`, `pair <MAC>`, `trust <MAC>`). The PIN is usually
`1234` or `0000`.

### Vehicle profile

A profile is a JSON file in `config/profiles/`: the vehicle's name, the PIDs to
log and the check limits. `generic` is the default; `subaru-impreza-fb20` is an
example tuned for one car. Pick one with `OBD_PROFILE=<name>`, or at install
time (below). Copy `generic.json` to make yours. PIDs the car does not support
are skipped automatically.

### Install as an app (optional)

```bash
packaging/install.sh --profile generic
```

This puts a standalone copy in `~/.local/share/obd-trip-logger/app` (with its
own Python environment), an `obd-trip-logger` command, and **OBD Trip Logger**
in the app menu (« Enregistreur de trajet OBD » in French). Clicking it starts
a trip in a terminal window. The first time, it lists the paired Bluetooth
devices so you can pick the adapter; it is remembered after that. Right-click
the icon for the rehearsal, the trips folder, another adapter or a diagnosis.

Run the installer again to update the copy (trips are kept);
`packaging/uninstall.sh` removes it (`--purge` also deletes the trips).

## Rehearse

```bash
src/demo.sh
```

An emulated car feeds the real logger and dashboard. Its values are random, so
odd numbers and flags are expected. Press `Ctrl+C` after a minute: the summary
and the HTML report appear, as they will after a real trip.

## On the road

1. Plug in the adapter and start the engine. If the laptop runs on an external
   battery, plug it in before starting.
2. Start the trip:

   ```bash
   src/trip.sh            # or click OBD Trip Logger in the app menu
   ```

   The first time, pick the adapter in the list of paired devices (or pass its
   address: `src/trip.sh <MAC>`). The terminal shows any unsupported PIDs,
   stored and pending trouble codes (ELM327 only), then a live panel. The
   dashboard opens in the browser; wait for **Logging**, then drive.
3. On arrival, press `Ctrl+C` **before** turning off the ignition: the logger
   reads trouble codes once more on ELM327, then the summary is printed and the HTML
   report opens.
4. Unplug the adapter: many ELM327 clones never sleep and slowly drain the battery.

Each row is written to disk as soon as it is read, so a crash keeps everything
logged so far. If the Bluetooth link drops, the logger retries every 5 s and
continues the same file. The laptop can stay closed: `trip.sh` blocks sleep and
the lid switch with `systemd-inhibit` while the logger runs.

A passenger runs the laptop. The driver keeps their eyes on the road.

### Recording a road test

Open the local dashboard at <http://127.0.0.1:8327/>. The live view is in
French. **Aperçu** groups the current readings by system. Click a sensor to
inspect its chart. Clear the search box to restore the other charts. **Tableau**
shows the latest reading, minimum, mean and maximum over the selected window.

1. Wait for **En direct**, then click **Démarrer l’essai**. The timer keeps
   running if you reload the page.
2. Click **Arrêter l’essai** after at least one new complete row. The local
   dashboard offers the latest report, CSV and summary. Each test stays in
   the `road-tests/` subdirectory of your trips folder.
3. Stop the test before stopping the logger with Ctrl+C. The main CSV is
   continuous and keeps all samples even if a test is interrupted. The buttons
   only mark segments of that log. Remote viewers cannot operate them.

### Watching from a phone

Connect the laptop to the phone's hotspot, then:

```bash
sudo firewall-cmd --add-port=8327/tcp    # Fedora; until the next reboot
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

## What the checks flag

| Check | Generic limit | Points to |
|-------|---------------|-----------|
| Mean `LONG_FUEL_TRIM_1`, engine running | more than ±10 % | intake leak, MAF sensor, injectors |
| Max `COOLANT_TEMP` | above 105 °C | coolant level, thermostat, fans, water pump |
| Min `CONTROL_MODULE_VOLTAGE`, engine running | below 13.0 V | alternator, battery, connections |

"Engine running" means RPM above 400, so readings taken before the engine
starts do not raise false alarms. Each profile sets its own limits. Cars with
ECU-controlled charging may dip below 13 V while cruising; confirm a voltage
flag with a multimeter before replacing anything.

## When something goes wrong

Every run writes a diagnostic log: versions, the adapter handshake, trouble
codes, reconnects, errors with their tracebacks, and every 5 minutes the rate,
the PIDs that came back empty and how long each one takes to answer. The 30
newest are kept in `diagnostics/`, next to the trips (`logs/diagnostics/` in the
repository, `~/.local/share/obd-trip-logger/trips/diagnostics/` once installed).

```bash
obd-trip-logger diagnose               # installed copy, or right-click the app
.venv/bin/python src/diagnose.py       # from the repository
```

This checks Bluetooth, permissions, the adapter, the profile and the Python
packages, then saves everything, with the end of the latest log, to
`diagnostics/diagnose_*.txt`. Attach that file to a bug report.

## Notes

- Sampling targets ~2 Hz. A Bluetooth ELM327 answers one PID at a time, so with
  15 PIDs the real rate is often lower; the diagnostic log shows the time each PID takes.
- Distance is integrated from the speed PID; gaps longer than 10 s are skipped.
- In the charts, hover to read every value at one moment, drag across a chart to
  zoom all of them, and double-click to zoom out. The arrow keys work on a focused chart.
- Logger options: `--port`, `--hz`, `--config`, `--verbose` (see `src/logger.py --help`).

## Tests

```bash
.venv/bin/pytest
```

The end-to-end test runs the real logger against ELM327-emulator.

## License

Copyright © 2026 Charles Tison.

obd-trip-logger is free software: you can redistribute it and/or modify it
under the terms of the GNU General Public License as published by the Free
Software Foundation, either **version 2 of the License, or (at your option) any
later version** (`GPL-2.0-or-later`). See [`LICENSE`](LICENSE). This choice
stays compatible with python-obd, which is GPL-2.0-only.

Third-party code and tools:

- [uPlot](https://github.com/leeoniya/uPlot), MIT, vendored in `web/vendor/uplot/` with its license so reports work offline.
- [python-obd](https://github.com/brendan-w/python-OBD) (GPL-2.0), [Rich](https://github.com/Textualize/rich) (MIT),
  [pandas](https://pandas.pydata.org/) (BSD-3-Clause), [pySerial](https://github.com/pyserial/pyserial) (BSD),
  [tabulate](https://github.com/astanin/python-tabulate) (MIT): installed from PyPI.
- [ELM327-emulator](https://github.com/Ircama/ELM327-emulator) (CC BY-NC-SA 4.0): used only by the demo and the tests,
  installed from PyPI, never shipped here. Its license forbids commercial use.
