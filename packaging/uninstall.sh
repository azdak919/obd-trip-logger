#!/usr/bin/env bash
# Remove the installed copy and its menu entry. The trips are kept unless --purge is given.
set -euo pipefail

DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
PREFIX="$DATA_HOME/obd-trip-logger"

rm -rf "$PREFIX/app"
rm -f "$HOME/.local/bin/obd-trip-logger" \
      "$DATA_HOME/applications/obd-trip-logger.desktop" \
      "$DATA_HOME/icons/hicolor/scalable/apps/obd-trip-logger.svg"
update-desktop-database -q "$DATA_HOME/applications" 2>/dev/null || true

if [[ ${1:-} == --purge ]]; then
    rm -rf "$PREFIX"
    echo "Removed, trips included."
else
    echo "Removed. Trips kept in $PREFIX/trips (use --purge to delete them too)."
fi
