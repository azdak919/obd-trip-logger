#!/usr/bin/env bash
# Remove the installed copy and its menu entry. The trips are kept unless --purge is given.
set -euo pipefail

DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
PREFIX="$DATA_HOME/subaru-telemetry"

rm -rf "$PREFIX/app"
rm -f "$HOME/.local/bin/subaru-telemetry" \
      "$DATA_HOME/applications/subaru-telemetry.desktop" \
      "$DATA_HOME/icons/hicolor/scalable/apps/subaru-telemetry.svg"
update-desktop-database -q "$DATA_HOME/applications" 2>/dev/null || true

if [[ ${1:-} == --purge ]]; then
    rm -rf "$PREFIX"
    echo "Removed, trips included."
else
    echo "Removed. Trips kept in $PREFIX/trajets (use --purge to delete them too)."
fi
