#!/usr/bin/env bash
# Bind a paired Bluetooth ELM327 adapter to /dev/rfcomm0 on RFCOMM channel 1.
# Usage: src/connect_bt.sh AA:BB:CC:DD:EE:FF
set -euo pipefail

DEVICE=/dev/rfcomm0

if [[ $# -ne 1 ]]; then
    echo "usage: $0 <adapter Bluetooth MAC address>" >&2
    exit 2
fi

MAC="${1^^}"
if [[ ! $MAC =~ ^([0-9A-F]{2}:){5}[0-9A-F]{2}$ ]]; then
    echo "error: '$1' is not a Bluetooth MAC address (expected XX:XX:XX:XX:XX:XX)" >&2
    exit 2
fi

if ! command -v rfcomm >/dev/null 2>&1; then
    echo "error: rfcomm not found; install it with: sudo dnf install bluez-deprecated" >&2
    exit 1
fi

echo "Releasing $DEVICE if it is bound..."
sudo rfcomm release 0 2>/dev/null || true

echo "Binding $MAC (channel 1) to $DEVICE..."
sudo rfcomm bind 0 "$MAC" 1

# The node can appear as root:root 0600 before udev grants serial access.
for _ in 1 2 3 4 5 6; do
    [[ -c $DEVICE && -r $DEVICE && -w $DEVICE ]] && break
    sleep 0.5
done

if [[ ! -c $DEVICE ]]; then
    echo "error: $DEVICE was not created" >&2
    exit 1
fi

ls -l "$DEVICE"
if [[ ! -r $DEVICE || ! -w $DEVICE ]]; then
    echo "error: $USER cannot read/write $DEVICE" >&2
    if id -nG | grep -qw dialout; then
        echo "dialout is already active. Check the device owner and udev rules." >&2
    else
        echo "Run sudo usermod -aG dialout $USER, then log out and back in." >&2
    fi
    exit 1
fi

echo "OK: $DEVICE is bound to $MAC. The radio link opens when the logger connects."
