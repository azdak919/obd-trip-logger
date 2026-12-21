#!/usr/bin/env bash
# One command for the trip: bind the adapter, open the live dashboard, log with
# sleep and lid-close blocked, then write the Markdown summary and HTML report.
#
# Usage: src/trip.sh [MAC]          the MAC is remembered in config/adapter.mac;
#                                   without one, pick the adapter among paired devices
#        LAN=1 src/trip.sh          also serve the dashboard to a phone on the same network
#        NO_BIND=1 PORT=/dev/pts/N src/trip.sh   skip Bluetooth (used by src/demo.sh)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PY="$ROOT/.venv/bin/python"
export PYTHONUNBUFFERED=1
MAC_FILE="${FB20_MAC_FILE:-$ROOT/config/adapter.mac}"
LOG_DIR="${FB20_LOG_DIR:-$ROOT/logs}"
DIAG_DIR="${FB20_DIAG_DIR:-$LOG_DIR/diagnostics}"

# One diagnostic log per run, shared with the logger, dashboard and reports.
mkdir -p "$DIAG_DIR"
if [[ -z ${FB20_SESSION_LOG:-} ]]; then
    export FB20_SESSION_LOG="$DIAG_DIR/$(date +%Y%m%d_%H%M%S)_trip.log"
fi
log() {
    printf '%s INFO    trip.sh: %s\n' "$(date '+%Y-%m-%d %H:%M:%S.000')" "$*" >> "$FB20_SESSION_LOG"
}
log "start: args=[$*] NO_BIND=${NO_BIND:-} PORT=${PORT:-} LAN=${LAN:-} user=$USER groups=[$(id -nG)]"
trap 'log "exit status $?"' EXIT

if [[ ! -x $PY ]]; then
    echo "error: no virtual environment; run: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
    exit 1
fi

choose_mac() {
    local -a macs=() names=()
    local mac name pick i
    while read -r _ mac name; do
        macs+=("$mac")
        names+=("$name")
    done < <(bluetoothctl devices Paired 2>/dev/null)
    if [[ ${#macs[@]} -eq 0 ]]; then
        echo "No paired Bluetooth device. With the ignition on, pair the adapter in" >&2
        echo "Settings > Bluetooth (the PIN is usually 1234 or 0000), then start again." >&2
        return 1
    fi
    echo "Paired Bluetooth devices:"
    for i in "${!macs[@]}"; do
        printf '  %d) %s  %s\n' $((i + 1)) "${names[i]}" "${macs[i]}"
    done
    read -rp "Number of the OBD-II adapter: " pick
    if [[ ! $pick =~ ^[0-9]+$ ]] || (( pick < 1 || pick > ${#macs[@]} )); then
        echo "error: no device number $pick" >&2
        return 1
    fi
    MAC="${macs[pick - 1]}"
}

LOGGER_ARGS=()
if [[ -n ${PORT:-} ]]; then
    LOGGER_ARGS+=(--port "$PORT")
fi

if [[ -z ${NO_BIND:-} ]]; then
    if [[ $# -ge 1 ]]; then
        MAC="$1"
    elif [[ -s $MAC_FILE ]]; then
        MAC="$(<"$MAC_FILE")"
    elif [[ -t 0 ]]; then
        choose_mac || exit 2
    else
        echo "usage: $0 <adapter Bluetooth MAC address>   (remembered for next time)" >&2
        exit 2
    fi
    log "adapter $MAC: $(bluetoothctl info "$MAC" 2>&1 | grep -E 'Name|Paired|Trusted|Connected' | tr -s ' \t\n' ' ')"
    "$ROOT/src/connect_bt.sh" "$MAC" 2>&1 | tee -a "$FB20_SESSION_LOG"
    # Remember the adapter only once it binds.
    mkdir -p "$(dirname "$MAC_FILE")"
    echo "$MAC" > "$MAC_FILE"
fi

DASH_ARGS=()
if [[ -n ${LAN:-} ]]; then
    DASH_ARGS+=(--lan)
fi
"$PY" "$ROOT/src/dashboard.py" "${DASH_ARGS[@]}" &
DASH_PID=$!
trap 'kill "$DASH_PID" 2>/dev/null || true; log "exit status $?"' EXIT

sleep 1
if [[ -z ${NO_BROWSER:-} ]] && command -v xdg-open >/dev/null 2>&1 && [[ -n ${DISPLAY:-}${WAYLAND_DISPLAY:-} ]]; then
    xdg-open "http://127.0.0.1:8327" >/dev/null 2>&1 || true
fi

echo "Sleep and lid-close are blocked while the logger runs. Ctrl+C stops it."
systemd-inhibit --what=sleep:idle:handle-lid-switch --who="subaru-telemetry" \
    --why="OBD-II trip logging" "$PY" "$ROOT/src/logger.py" "${LOGGER_ARGS[@]}" && LOGGER_RC=0 || LOGGER_RC=$?
log "logger exit status $LOGGER_RC"
if [[ $LOGGER_RC -ne 0 && -z ${NO_BIND:-} ]]; then
    echo "If this is the wrong Bluetooth device, delete $MAC_FILE and start again to pick another one." >&2
fi

CSV="$(ls -1t "$LOG_DIR"/trip_*.csv 2>/dev/null | head -n 1 || true)"
if [[ -z $CSV || $(wc -l < "$CSV") -lt 2 ]]; then
    echo "No data was logged; nothing to summarize. Diagnostic log: $FB20_SESSION_LOG"
    exit 1
fi

echo
"$PY" "$ROOT/src/analyze.py" "$CSV"
"$PY" "$ROOT/src/report.py" "$CSV"
REPORT="${CSV%.csv}_report.html"
if [[ -z ${NO_BROWSER:-} ]] && command -v xdg-open >/dev/null 2>&1 && [[ -n ${DISPLAY:-}${WAYLAND_DISPLAY:-} ]]; then
    xdg-open "$REPORT" >/dev/null 2>&1 || true
fi
echo "Diagnostic log: $FB20_SESSION_LOG"
