#!/usr/bin/env bash
# Installed by packaging/install.sh as ~/.local/bin/subaru-telemetry.
# Runs the installed copy; trips are kept in @PREFIX@/trajets.
set -uo pipefail

PREFIX="@PREFIX@"
APP="$PREFIX/app"
export FB20_LOG_DIR="$PREFIX/trajets"
export FB20_MAC_FILE="$PREFIX/adapter.mac"

usage() {
    cat <<EOF
usage: subaru-telemetry [trip|demo|trips|diagnose] [--choose-adapter] [--hold]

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
        --choose-adapter) rm -f "$FB20_MAC_FILE" ;;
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

mkdir -p "$FB20_LOG_DIR"

if [[ $CMD == trips ]]; then
    exec xdg-open "$FB20_LOG_DIR"
fi

if ! "$APP/.venv/bin/python" -c "import obd, pandas, tabulate" 2>/dev/null; then
    echo "The installed copy does not start (Python was probably upgraded)."
    echo "Reinstall it: run packaging/install.sh from the subaru-telemetry repository."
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
