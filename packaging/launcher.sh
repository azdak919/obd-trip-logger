#!/usr/bin/env bash
# Installed by packaging/install.sh as ~/.local/bin/obd-trip-logger.
# Runs the installed copy; trips are kept in @PREFIX@/trips.
set -uo pipefail

PREFIX="@PREFIX@"
APP="$PREFIX/app"
export OBD_LOG_DIR="$PREFIX/trips"
export OBD_MAC_FILE="$PREFIX/adapter.mac"
if [[ -s $PREFIX/profile ]]; then
    export OBD_PROFILE="$(<"$PREFIX/profile")"
fi

usage() {
    cat <<EOF
usage: obd-trip-logger [trip|demo|trips|diagnose] [--choose-adapter] [--hold]

  trip              log a trip (default): adapter, dashboard, logger, report
  demo              rehearse with an emulated car
  trips             open the folder with the trips and reports
  diagnose          check the setup and save a troubleshooting file
  --choose-adapter  forget the saved adapter and pick it again
  --hold            wait for Enter before closing (used by the app menu)
EOF
}

HOLD=0
CMD=trip
for arg in "$@"; do
    case $arg in
        trip|demo|trips|diagnose) CMD=$arg ;;
        --choose-adapter) rm -f "$OBD_MAC_FILE" ;;
        --hold) HOLD=1 ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done

hold() {
    if (( HOLD )); then
        echo
        read -rp "Press Enter to close this window. " _ || true
    fi
}

mkdir -p "$OBD_LOG_DIR"

if [[ $CMD == trips ]]; then
    exec xdg-open "$OBD_LOG_DIR"
fi

if ! "$APP/.venv/bin/python" -c "import obd, pandas, tabulate" 2>/dev/null; then
    echo "The installed copy does not start (Python was probably upgraded)."
    echo "Reinstall it: run packaging/install.sh from the obd-trip-logger repository."
    hold
    exit 1
fi

if [[ $CMD == diagnose ]]; then
    "$APP/.venv/bin/python" "$APP/src/diagnose.py"
else
    "$APP/src/$CMD.sh"
fi
STATUS=$?
hold
exit $STATUS
