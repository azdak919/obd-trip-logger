#!/usr/bin/env bash
# Install a standalone copy for this user, with an entry and icon in the app menu.
#
#   app:       ~/.local/share/subaru-telemetry/app     (code and its own Python environment)
#   trips:     ~/.local/share/subaru-telemetry/trajets (CSV, summaries, reports; kept on reinstall)
#   command:   ~/.local/bin/subaru-telemetry
#   menu:      ~/.local/share/applications/subaru-telemetry.desktop
#
# Run it again after pulling changes to update the installed copy.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
PREFIX="$DATA_HOME/subaru-telemetry"
APP="$PREFIX/app"
BIN="$HOME/.local/bin"
DESKTOP="$DATA_HOME/applications/subaru-telemetry.desktop"
ICON="$DATA_HOME/icons/hicolor/scalable/apps/subaru-telemetry.svg"

echo "Installing into $PREFIX"
mkdir -p "$APP" "$PREFIX/trajets" "$BIN" "$(dirname "$DESKTOP")" "$(dirname "$ICON")"

# Code: replaced on every install. The trips and the saved adapter live outside app/.
for dir in src web config; do
    rm -rf "${APP:?}/$dir"
    cp -r "$REPO/$dir" "$APP/$dir"
done
rm -f "$APP/config/adapter.mac"
find "$APP" -name __pycache__ -type d -prune -exec rm -rf {} +
cp "$REPO/requirements.txt" "$REPO/requirements-dev.txt" "$APP/"
# Stamp the installed copy so diagnostic logs say which code ran.
VERSION="$(git -C "$REPO" describe --always --dirty 2>/dev/null || echo unknown)"
echo "git $VERSION ($(git -C "$REPO" branch --show-current 2>/dev/null || true)), installed $(date '+%Y-%m-%d %H:%M')" > "$APP/VERSION"
chmod +x "$APP"/src/*.sh "$APP"/src/*.py

# Python environment: rebuilt if missing or broken (for example after a Python upgrade).
if ! "$APP/.venv/bin/python" -c "import sys" 2>/dev/null; then
    rm -rf "$APP/.venv"
    python3 -m venv "$APP/.venv"
fi
"$APP/.venv/bin/pip" install --quiet --disable-pip-version-check -r "$APP/requirements.txt" "ELM327-emulator>=3.0"

sed "s|@PREFIX@|$PREFIX|g" "$REPO/packaging/launcher.sh" > "$BIN/subaru-telemetry"
chmod +x "$BIN/subaru-telemetry"
cp "$REPO/packaging/subaru-telemetry.svg" "$ICON"
sed "s|@BIN@|$BIN|g" "$REPO/packaging/subaru-telemetry.desktop" > "$DESKTOP"
chmod +x "$DESKTOP"

update-desktop-database -q "$(dirname "$DESKTOP")" 2>/dev/null || true
gtk-update-icon-cache -q -t "$DATA_HOME/icons/hicolor" 2>/dev/null || true

echo "Done. Look for « Télémétrie Subaru » in the app menu, or run: subaru-telemetry --help"
