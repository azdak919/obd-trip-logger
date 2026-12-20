#!/usr/bin/env bash
# One command for the trip: bind the adapter, open the live dashboard, log with
# sleep and lid-close blocked, then write the Markdown summary and HTML report.
#
# Usage: src/trip.sh [MAC]          the MAC is remembered in config/adapter.mac
#        LAN=1 src/trip.sh          also serve the dashboard to a phone on the same network
#        NO_BIND=1 PORT=/dev/pts/N src/trip.sh   skip Bluetooth (used by src/demo.sh)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PY="$ROOT/.venv/bin/python"
export PYTHONUNBUFFERED=1
MAC_FILE="$ROOT/config/adapter.mac"
LOG_DIR="${FB20_LOG_DIR:-$ROOT/logs}"

if [[ ! -x $PY ]]; then
    echo "error: no virtual environment; run: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
    exit 1
fi

LOGGER_ARGS=()
if [[ -n ${PORT:-} ]]; then
    LOGGER_ARGS+=(--port "$PORT")
fi

if [[ -z ${NO_BIND:-} ]]; then
    if [[ $# -ge 1 ]]; then
        MAC="$1"
        echo "$MAC" > "$MAC_FILE"
    elif [[ -f $MAC_FILE ]]; then
        MAC="$(<"$MAC_FILE")"
    else
        echo "usage: $0 <adapter Bluetooth MAC address>   (remembered for next time)" >&2
        exit 2
    fi
    "$ROOT/src/connect_bt.sh" "$MAC"
fi

DASH_ARGS=()
if [[ -n ${LAN:-} ]]; then
    DASH_ARGS+=(--lan)
fi
"$PY" "$ROOT/src/dashboard.py" "${DASH_ARGS[@]}" &
DASH_PID=$!
trap 'kill "$DASH_PID" 2>/dev/null || true' EXIT

sleep 1
if [[ -z ${NO_BROWSER:-} ]] && command -v xdg-open >/dev/null 2>&1 && [[ -n ${DISPLAY:-}${WAYLAND_DISPLAY:-} ]]; then
    xdg-open "http://127.0.0.1:8327" >/dev/null 2>&1 || true
fi

echo "Sleep and lid-close are blocked while the logger runs. Ctrl+C stops it."
systemd-inhibit --what=sleep:idle:handle-lid-switch --who="subaru-telemetry" \
    --why="OBD-II trip logging" "$PY" "$ROOT/src/logger.py" "${LOGGER_ARGS[@]}" || true

CSV="$(ls -1t "$LOG_DIR"/trip_*.csv 2>/dev/null | head -n 1 || true)"
if [[ -z $CSV || $(wc -l < "$CSV") -lt 2 ]]; then
    echo "No data was logged; nothing to summarize."
    exit 1
fi

echo
"$PY" "$ROOT/src/analyze.py" "$CSV"
"$PY" "$ROOT/src/report.py" "$CSV"
REPORT="${CSV%.csv}_report.html"
if [[ -z ${NO_BROWSER:-} ]] && command -v xdg-open >/dev/null 2>&1 && [[ -n ${DISPLAY:-}${WAYLAND_DISPLAY:-} ]]; then
    xdg-open "$REPORT" >/dev/null 2>&1 || true
fi
