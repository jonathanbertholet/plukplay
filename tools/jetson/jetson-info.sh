#!/usr/bin/env sh
# Read-only inventory. No package installation, service changes, camera or motor access.
set -u
printf '\nBOARD\n'
if [ -r /proc/device-tree/model ]; then tr -d '\000' </proc/device-tree/model; printf '\n'; fi
printf '\nPLATFORM\n'
uname -m
if [ -r /etc/os-release ]; then cat /etc/os-release; fi
printf '\nJETSON LINUX RELEASE\n'
if [ -r /etc/nv_tegra_release ]; then head -n 1 /etc/nv_tegra_release; fi
printf '\nJETPACK PACKAGES\n'
if command -v dpkg-query >/dev/null 2>&1; then dpkg-query -W -f='${Package}: ${Version}\n' nvidia-jetpack nvidia-l4t-core 2>/dev/null || true; fi
printf '\nPYTHON\n'
python3 --version 2>/dev/null || true
printf '\nCUDA TOOLKIT\n'
if command -v nvcc >/dev/null 2>&1; then nvcc --version; fi
printf '\nCONTAINER RUNTIME\n'
command -v docker || true
