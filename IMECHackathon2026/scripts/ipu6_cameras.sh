#!/usr/bin/env bash
set -euo pipefail

# Simple IPU6 camera stack management for cleaner camera lists (Firefox/LeLab).
#
# Usage:
#   ./scripts/ipu6_cameras.sh disable   # hide IPU6 /dev/video* nodes (temporary)
#   ./scripts/ipu6_cameras.sh enable    # restore IPU6 modules
#   ./scripts/ipu6_cameras.sh status    # show module and camera status
#
# Notes:
# - Changes are temporary (until reboot) unless you also blacklist modules.
# - Run from any shell; sudo is required for enable/disable.

ACTION="${1:-status}"
MODULES_DISABLE_ORDER=("intel_ipu6_psys" "intel_ipu6_isys" "intel_ipu6")
MODULES_ENABLE_ORDER=("intel_ipu6" "intel_ipu6_isys" "intel_ipu6_psys")

require_cmd() {
  command -v "$1" >/dev/null 2>&1 || {
    echo "Missing required command: $1"
    exit 1
  }
}

is_loaded() {
  local module="$1"
  lsmod | awk '{print $1}' | grep -qx "${module}"
}

show_status() {
  echo "==> IPU6 module status"
  for m in "${MODULES_ENABLE_ORDER[@]}"; do
    if is_loaded "${m}"; then
      echo "  - ${m}: loaded"
    else
      echo "  - ${m}: not loaded"
    fi
  done

  echo
  echo "==> Video devices"
  if command -v v4l2-ctl >/dev/null 2>&1; then
    v4l2-ctl --list-devices 2>/dev/null || true
  else
    ls -1 /dev/video* 2>/dev/null || echo "No /dev/video* devices found."
  fi
}

disable_ipu6() {
  echo "==> Disabling IPU6 camera modules (temporary)"
  local failed=0
  for m in "${MODULES_DISABLE_ORDER[@]}"; do
    if is_loaded "${m}"; then
      if ! sudo modprobe -r "${m}"; then
        echo "Could not unload ${m} (probably in use by another process)."
        failed=1
      fi
    fi
  done

  if [[ "${failed}" -eq 1 ]]; then
    echo
    echo "Some IPU6 modules are still in use."
    echo "Close camera apps (browser, Zoom, etc.) and run again."
    exit 1
  fi

  echo "IPU6 modules disabled."
  show_status
}

enable_ipu6() {
  echo "==> Enabling IPU6 camera modules"
  for m in "${MODULES_ENABLE_ORDER[@]}"; do
    sudo modprobe "${m}"
  done
  echo "IPU6 modules enabled."
  show_status
}

require_cmd lsmod
require_cmd modprobe

case "${ACTION}" in
  disable)
    disable_ipu6
    ;;
  enable)
    enable_ipu6
    ;;
  status)
    show_status
    ;;
  *)
    echo "Invalid command: ${ACTION}"
    echo "Usage: $0 [enable|disable|status]"
    exit 1
    ;;
esac

