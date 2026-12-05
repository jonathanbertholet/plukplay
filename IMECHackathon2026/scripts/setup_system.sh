#!/usr/bin/env bash
# One-time system setup for the MechArm270 + OAK-D Lite station (Ubuntu/Debian).
#
#   ./scripts/setup_system.sh
#
# Installs the video tooling used to expose the OAK-D as a webcam
# (ffmpeg, v4l-utils, v4l2loopback-dkms), adds the Movidius udev rule so the
# OAK-D is accessible without root, and adds you to the serial-port group so
# the MechArm (e.g. /dev/ttyACM0) can be opened. Needs sudo. Log out and back in
# afterwards if it reports that you were added to a group.
set -euo pipefail

if [[ "$(uname -s)" != "Linux" ]] || ! command -v apt-get >/dev/null 2>&1; then
    echo "This script supports Debian/Ubuntu Linux only." >&2
    exit 1
fi

echo "==> Installing ffmpeg, v4l-utils and v4l2loopback-dkms"
sudo apt-get update
sudo apt-get install -y ffmpeg v4l-utils v4l2loopback-dkms usbutils

echo "==> Installing the OAK-D (Movidius, USB vendor 03e7) udev rule"
echo 'SUBSYSTEM=="usb", ATTRS{idVendor}=="03e7", MODE="0666", GROUP="video"' \
    | sudo tee /etc/udev/rules.d/80-movidius.rules >/dev/null
sudo udevadm control --reload-rules
sudo udevadm trigger

serial_group="dialout"
if ! getent group "$serial_group" >/dev/null; then
    serial_group="uucp"  # Arch-style name, just in case
fi
if id -nG "$USER" | tr ' ' '\n' | grep -qx "$serial_group"; then
    echo "==> $USER is already in the $serial_group group (serial ports)"
else
    echo "==> Adding $USER to the $serial_group group for the MechArm serial port"
    sudo usermod -aG "$serial_group" "$USER"
    echo "    Log out and back in for this to take effect."
fi

echo "==> Done. Plug in the OAK-D and run ./launch.sh"
