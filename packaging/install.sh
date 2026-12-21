#!/usr/bin/env bash
# Install a standalone copy for this user, with an entry and icon in the app menu.
#
#   app:       ~/.local/share/obd-trip-logger/app     (code and its own Python environment)
#   trips:     ~/.local/share/obd-trip-logger/trips (CSV, summaries, reports; kept on reinstall)
#   command:   ~/.local/bin/obd-trip-logger
#   menu:      ~/.local/share/applications/obd-trip-logger.desktop
#
# Run it again after pulling changes to update the installed copy.
#
# Usage: packaging/install.sh [--profile NAME]   NAME is a file in config/profiles/ (default: generic,
#                                                 or the profile chosen at the last install)
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
PREFIX="$DATA_HOME/obd-trip-logger"
APP="$PREFIX/app"
BIN="$HOME/.local/bin"
DESKTOP="$DATA_HOME/applications/obd-trip-logger.desktop"
ICON="$DATA_HOME/icons/hicolor/scalable/apps/obd-trip-logger.svg"

PROFILE=""
if [[ ${1:-} == --profile && -n ${2:-} ]]; then
    PROFILE="$2"
elif [[ $# -gt 0 ]]; then
    echo "usage: $0 [--profile NAME]" >&2
    exit 2
fi
if [[ -n $PROFILE && ! -f $REPO/config/profiles/$PROFILE.json ]]; then
    echo "error: no profile $PROFILE; available: $(ls "$REPO/config/profiles" | sed 's/\.json$//' | tr '\n' ' ')" >&2
    exit 2
fi

echo "Installing into $PREFIX"
mkdir -p "$APP" "$PREFIX/trips" "$BIN" "$(dirname "$DESKTOP")" "$(dirname "$ICON")"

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
"$APP/.venv/bin/pip" install --quiet --disable-pip-version-check --prefer-binary -r "$APP/requirements.txt" "ELM327-emulator>=3.0.3"

if [[ -n $PROFILE ]]; then
    echo "$PROFILE" > "$PREFIX/profile"
fi
echo "Vehicle profile: $(cat "$PREFIX/profile" 2>/dev/null || echo generic)"

sed "s|@PREFIX@|$PREFIX|g" "$REPO/packaging/launcher.sh" > "$BIN/obd-trip-logger"
chmod +x "$BIN/obd-trip-logger"
cp "$REPO/packaging/obd-trip-logger.svg" "$ICON"
sed "s|@BIN@|$BIN|g" "$REPO/packaging/obd-trip-logger.desktop" > "$DESKTOP"
chmod +x "$DESKTOP"

update-desktop-database -q "$(dirname "$DESKTOP")" 2>/dev/null || true
gtk-update-icon-cache -q -t "$DATA_HOME/icons/hicolor" 2>/dev/null || true

echo "Done. Look for « OBD Trip Logger » (« Enregistreur de trajet OBD » in French) in the app menu, or run: obd-trip-logger --help"
