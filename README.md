# subaru-telemetry

Read-only OBD-II logger for a 2014 Subaru Impreza (FB20),
on Fedora with a Bluetooth ELM327 adapter bound to `/dev/rfcomm0`.

The logger sends only mode 01 (live data) and mode 03 (stored trouble codes)
requests. It never clears codes or writes to the ECU.

## Setup (once)

```bash
sudo dnf install bluez-deprecated python3   # bluez-deprecated provides rfcomm
sudo usermod -aG dialout "$USER"            # access to /dev/rfcomm0; log out and back in

python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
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

## Road trip

1. Plug in the adapter, turn the ignition on, then bind it:

   ```bash
   src/connect_bt.sh <MAC>
   ```

2. Start the engine, then start the logger before leaving:

   ```bash
   .venv/bin/python src/logger.py
   ```

   It prints stored DTCs, lists the PIDs the ECU does not support, then writes
   `logs/trip_YYYYMMDD_HHMMSS.csv`. Each row is flushed to disk, so a crash or
   a dead laptop keeps everything logged so far. A passenger runs the laptop.

3. On arrival, press `Ctrl+C`, then make the summary:

   ```bash
   .venv/bin/python src/analyze.py logs/trip_YYYYMMDD_HHMMSS.csv
   ```

   The Markdown report is printed and saved as `logs/trip_..._summary.md`.

## What the summary flags

| Check | Limit | Points to |
|-------|-------|-----------|
| Mean `LONG_FUEL_TRIM_1`, engine running | more than ±8 % | intake leak, MAF sensor, injectors |
| Max `COOLANT_TEMP` | above 100 °C | coolant level, thermostat, fans, water pump |
| Min `CONTROL_MODULE_VOLTAGE`, engine running | below 13.0 V | alternator, battery, connections |

"Engine running" means RPM above 400, so readings taken before the engine
starts do not raise false alarms.

## Notes

- Sampling targets ~2 Hz. A Bluetooth ELM327 answers one PID at a time, so with
  15 PIDs the real rate is usually lower; the logger prints it every 30 s.
- `O2_B1S1` may be reported as unsupported: the FB20 likely uses a wideband
  air/fuel sensor upstream, which the ECU does not expose as a plain O2 voltage.
- Options: `--port`, `--hz`, `--config` (see `src/logger.py --help`).
