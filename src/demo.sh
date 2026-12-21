#!/usr/bin/env bash
# Rehearse the trip at home, without the car: an emulated ELM327 (ELM327-emulator,
# from requirements-dev.txt) feeds the real logger, dashboard and report.
# Its values are random, so expect odd numbers and flags. Ctrl+C ends the demo.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ELM="$ROOT/.venv/bin/elm"
if [[ ! -x $ELM ]]; then
    echo "error: ELM327-emulator missing; run: .venv/bin/pip install -r requirements-dev.txt" >&2
    exit 1
fi

WORK="$(mktemp -d)"
# Batch mode keeps the emulator running while its input stays open; the first
# line of its output file names the pseudo-terminal it serves.
mkfifo "$WORK/in"
(cd "$WORK" && exec "$ELM" -s car -b "$WORK/out" < "$WORK/in" > /dev/null 2>&1) &  # elm.log stays in $WORK
ELM_PID=$!
exec 3> "$WORK/in"
trap 'exec 3>&-; kill "$ELM_PID" 2>/dev/null || true; rm -rf "$WORK"' EXIT

for _ in $(seq 1 20); do
    [[ -s $WORK/out ]] && break
    sleep 0.5
done
PTY="$(head -n 1 "$WORK/out" 2>/dev/null || true)"
if [[ ! -e $PTY ]]; then
    echo "error: the emulator did not start" >&2
    exit 1
fi
echo "Emulated ELM327 on $PTY"

NO_BIND=1 PORT="$PTY" "$ROOT/src/trip.sh"
