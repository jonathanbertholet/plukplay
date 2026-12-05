#!/usr/bin/env python3
"""Launch the bundled LeLab application from the active Python environment.

When launch.sh has created an OAK-D webcam device (LELAB_OAKD_VIDEO_DEV), this
also runs the OAK-D -> webcam bridge (scripts/oakd_bridge.py) for as long as
LeLab runs, so the OAK-D appears in LeLab like a normal camera.
"""

import os
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BRIDGE_READY_MARKER = "OAKD_BRIDGE_READY"
BRIDGE_READY_TIMEOUT_S = 15.0


def start_oakd_bridge() -> subprocess.Popen | None:
    """Start the OAK-D bridge if launch.sh prepared a loopback device for it."""
    device = os.environ.get("LELAB_OAKD_VIDEO_DEV")
    if not device:
        return None
    command = [
        # launch.sh picks a Python that has depthai (may differ from LeLab's).
        os.environ.get("LELAB_OAKD_PYTHON") or sys.executable,
        str(ROOT / "scripts" / "oakd_bridge.py"),
        "--device", device,
        "--width", os.environ.get("LELAB_OAKD_WIDTH", "640"),
        "--height", os.environ.get("LELAB_OAKD_HEIGHT", "480"),
        "--fps", os.environ.get("LELAB_OAKD_FPS", "30"),
    ]
    print(f"[cameras] Starting the OAK-D bridge to {device}...", flush=True)
    bridge = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        # Own process group: Ctrl+C in the terminal goes to LeLab, and the bridge
        # is stopped explicitly afterwards, in order.
        start_new_session=True,
    )
    ready = threading.Event()

    def forward_output() -> None:
        assert bridge.stdout is not None
        for line in bridge.stdout:
            if BRIDGE_READY_MARKER in line:
                ready.set()
                line = line.replace(BRIDGE_READY_MARKER, "").strip() + "\n"
            print(f"[oakd] {line}", end="", flush=True)

    threading.Thread(target=forward_output, name="oakd-bridge-output", daemon=True).start()

    deadline_hit = not ready.wait(BRIDGE_READY_TIMEOUT_S)
    if bridge.poll() is not None:
        print(
            f"[cameras] WARNING: the OAK-D bridge exited (code {bridge.returncode}); "
            "LeLab starts without the OAK-D.",
            flush=True,
        )
        return None
    if deadline_hit:
        print("[cameras] WARNING: no OAK-D frames yet; continuing, it may appear shortly.", flush=True)
    else:
        index = device.removeprefix("/dev/video")
        print(f"[cameras] OAK-D is streaming: choose camera index {index} in LeLab.", flush=True)
    return bridge


def stop_oakd_bridge(bridge: subprocess.Popen | None) -> None:
    if bridge is None or bridge.poll() is not None:
        return
    bridge.terminate()
    try:
        bridge.wait(timeout=5)
    except subprocess.TimeoutExpired:
        bridge.kill()
        bridge.wait()
    print("[cameras] OAK-D bridge stopped.", flush=True)


def main() -> int:
    """Run LeLab after checking the environment and displaying its limitations."""
    if "--stop" in sys.argv[1:]:
        print(
            "The bundled --stop option is disabled because it may terminate "
            "unrelated processes. Stop this launcher with Ctrl+C instead.",
            file=sys.stderr,
        )
        return 2
    if sys.version_info < (3, 12):
        print("LeLab requires Python 3.12 or newer.", file=sys.stderr)
        return 1

    # Run LeLab and the MechArm adapter from source: neither needs to be
    # installed. PYTHONPATH carries them into subprocesses (inference, training).
    source_dirs = [str(ROOT / "lelab"), str(ROOT / "mecharm")]
    for path in reversed(source_dirs):
        if path not in sys.path:
            sys.path.insert(0, path)
    existing = os.environ.get("PYTHONPATH")
    os.environ["PYTHONPATH"] = os.pathsep.join([*source_dirs, *([existing] if existing else [])])
    try:
        from lelab.scripts.lelab import main as lelab_main
    except ModuleNotFoundError as error:
        print(
            f"Missing dependency: {error.name}. Install the environment using "
            "the instructions in README.md.",
            file=sys.stderr,
        )
        return 1

    bridge = None
    if "--help" not in sys.argv[1:]:
        if tree_profile := os.environ.get("LELAB_MECHARM_TREE_BOUNDARY"):
            print(f"MechArm tree boundary profile: {tree_profile}", flush=True)
        print(
            "WARNING: MechArm270 keyboard recording is experimental and has "
            "not been verified on hardware. A software stop is not a physical "
            "emergency stop. Pump-off may release a held object.\n"
            "LeLab opens at http://localhost:8000. Press Ctrl+C to stop.",
            flush=True,
        )
        bridge = start_oakd_bridge()
    try:
        lelab_main()
    finally:
        stop_oakd_bridge(bridge)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
