#!/usr/bin/env bash
# Launch LeLab, preparing the cameras first:
#   1. unload the Intel IPU6 camera modules, whose ~29 /dev/video* nodes hide
#      real cameras from LeLab (it only lists /dev/video0..9);
#   2. if an OAK-D is plugged in, create a v4l2loopback webcam for it
#      (/dev/video9 by default). launch.py then runs the OAK-D -> webcam bridge.
#
# Both need sudo (you are asked once). Changes last until reboot; restore IPU6 with
#   ./scripts/ipu6_cameras.sh enable
# First time on a new machine, run ./scripts/setup_system.sh (system packages,
# OAK-D udev rule, serial-port access).
#
# Options:
#   --no-camera-setup   start LeLab without touching cameras (no sudo)
# Environment overrides:
#   OAKD_VIDEO_NR=9  OAKD_WIDTH=640  OAKD_HEIGHT=480  OAKD_FPS=30
set -Eeuo pipefail
# Never exit silently: say where a failing command stopped the launcher.
trap 'printf "[launch] ERROR: launch.sh stopped at line %s (exit %s)\n" "$LINENO" "$?" >&2' ERR

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

export PYTHONNOUSERSITE=1

# Python: the active Conda env, else ./.venv (uv sync), else the older
# lelab/.venv, else python3 on PATH.
if [[ -n "${CONDA_PREFIX:-}" ]]; then
    python="$CONDA_PREFIX/bin/python"
elif [[ -x "$root/.venv/bin/python" ]]; then
    python="$root/.venv/bin/python"
elif [[ -x "$root/lelab/.venv/bin/python" ]]; then
    python="$root/lelab/.venv/bin/python"
else
    python="$(command -v python3)"
fi

camera_setup=1
args=()
for arg in "$@"; do
    case "$arg" in
        --no-camera-setup) camera_setup=0 ;;
        --help|-h|--stop) camera_setup=0; args+=("$arg") ;;
        *) args+=("$arg") ;;
    esac
done

OAKD_VIDEO_NR="${OAKD_VIDEO_NR:-9}"
OAKD_LABEL="OAKD-Virtual"
IPU6_MODULES=(intel_ipu6_psys intel_ipu6_isys intel_ipu6)   # unload order

say() { printf '[cameras] %s\n' "$*"; }

# sudo prompts in the terminal; without one (e.g. started from another program)
# it asks through a desktop password dialog instead, if zenity is available.
SUDO=(sudo)
if [[ ! -t 0 ]] && [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]] && command -v zenity >/dev/null 2>&1; then
    export SUDO_ASKPASS="$root/scripts/sudo_askpass.sh"
    SUDO=(sudo -A)
fi
module_loaded() { lsmod | awk '{print $1}' | grep -qx "$1"; }

disable_ipu6() {
    local loaded=0 failed=0 module
    for module in "${IPU6_MODULES[@]}"; do
        module_loaded "$module" && loaded=1
    done
    if [[ "$loaded" -eq 0 ]]; then
        say "IPU6 camera modules already disabled."
        return
    fi
    say "Disabling the IPU6 camera modules (until reboot)..."
    for module in "${IPU6_MODULES[@]}"; do
        if module_loaded "$module" && ! "${SUDO[@]}" modprobe -r "$module"; then
            failed=1
        fi
    done
    if [[ "$failed" -eq 1 ]]; then
        say "WARNING: some IPU6 modules are in use and stay loaded. Close apps or browser"
        say "         tabs using a camera and relaunch; until then LeLab may not list the OAK-D."
    else
        say "IPU6 camera modules disabled."
    fi
}

oakd_on_usb() { lsusb 2>/dev/null | grep -Eiq '03e7:|luxonis|movidius'; }

loopback_device() {
    # Path of the v4l2loopback node labelled $OAKD_LABEL, if it exists.
    # v4l2-ctl exits non-zero when there are no video devices at all (e.g. right
    # after IPU6 is unloaded); that just means "not found".
    { v4l2-ctl --list-devices 2>/dev/null || true; } | awk -v label="$OAKD_LABEL" '
        index($0, label) == 1 { found = 1; next }
        found && $1 ~ /^\/dev\/video[0-9]+$/ { print $1; exit }
        found && NF == 0 { found = 0 }'
}

prepare_oakd() {
    if ! oakd_on_usb; then
        say "No OAK-D found on USB; starting without it (plug it in and relaunch to use it)."
        return
    fi
    # The bridge is a separate process, so it may use a different Python from
    # LeLab: the active one if it has depthai, otherwise the lelab/.venv one.
    local bridge_python="" candidate
    for candidate in "$python" "$root/.venv/bin/python" "$root/lelab/.venv/bin/python"; do
        if [[ -x "$candidate" ]] && "$candidate" -c 'import depthai' >/dev/null 2>&1; then
            bridge_python="$candidate"
            break
        fi
    done
    if [[ -z "$bridge_python" ]]; then
        say "WARNING: depthai is missing, so the OAK-D cannot be bridged. Install it with:"
        say "         uv pip install --python $python \"depthai<3\""
        return
    fi
    if ! modinfo v4l2loopback >/dev/null 2>&1; then
        say "WARNING: the v4l2loopback kernel module is missing. Install it with:"
        say "         ./scripts/setup_system.sh"
        return
    fi

    local device
    device="$(loopback_device)"
    if [[ "$device" != "/dev/video${OAKD_VIDEO_NR}" ]]; then
        if module_loaded v4l2loopback && ! "${SUDO[@]}" modprobe -r v4l2loopback; then
            say "WARNING: v4l2loopback is in use by another program; cannot create the OAK-D webcam."
            return
        fi
        "${SUDO[@]}" modprobe v4l2loopback devices=1 video_nr="$OAKD_VIDEO_NR" \
            card_label="$OAKD_LABEL" exclusive_caps=0
        device="$(loopback_device)"
    fi
    if [[ -z "$device" ]]; then
        say "WARNING: could not create the OAK-D webcam device."
        return
    fi
    local index="${device#/dev/video}"
    if [[ "$index" -ge 10 ]]; then
        say "WARNING: the OAK-D webcam is $device, outside LeLab's camera range (0-9)."
        say "         Make sure IPU6 is disabled, or set OAKD_VIDEO_NR to a free index 0-9."
    fi
    say "OAK-D webcam ready at $device (camera index $index, \"$OAKD_LABEL\")."
    export LELAB_OAKD_VIDEO_DEV="$device"
    export LELAB_OAKD_PYTHON="$bridge_python"
    export LELAB_OAKD_WIDTH="${OAKD_WIDTH:-640}"
    export LELAB_OAKD_HEIGHT="${OAKD_HEIGHT:-480}"
    export LELAB_OAKD_FPS="${OAKD_FPS:-30}"
}

if [[ "$camera_setup" -eq 1 ]]; then
    if [[ "$(uname -s)" != "Linux" ]]; then
        say "Camera setup is Linux-only; skipping."
    elif ! "${SUDO[@]}" -v; then
        say "WARNING: no sudo; skipping camera setup (IPU6 stays enabled, no OAK-D webcam)."
    else
        disable_ipu6
        prepare_oakd
    fi
fi

exec "$python" "$root/launch.py" "${args[@]+"${args[@]}"}"
