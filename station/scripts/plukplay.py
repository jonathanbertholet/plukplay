#!/usr/bin/env python3
"""Load, preview and run local PlukPlay releases through LeLab."""

import argparse
import json
import logging
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from urllib.parse import quote

from lelab_mcp import client


log = logging.getLogger("plukplay.command")
log.propagate = False


def report(message, *, error=False):
    log.info("%s", message)
    print(message, file=sys.stderr if error else sys.stdout, flush=True)


def open_command_log(args):
    root = os.getenv("HF_LEROBOT_HOME") or Path.home() / ".cache/huggingface/lerobot"
    path = Path(root) / "inference_logs" / f"plukplay-{time.time_ns()}-{args.command}.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(path, mode="x", encoding="utf-8")
    except OSError as error:
        print(f"Cannot save the command log to {path}: {error}", file=sys.stderr)
        return
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.info("Requested %s for scenario(s) %s on localhost", args.command,
             getattr(args, "scenario", None) or getattr(args, "scenarios", None) or "1–4")
    print(f"Command log: {path}", file=sys.stderr, flush=True)


def teach(args):
    if not re.fullmatch(r"M[1-8]\.(?:approach|apple_[12]\.contact)|drop\.[12]", args.label):
        raise ValueError("Expected M1..M8.approach, M1..M8.apple_1.contact / apple_2.contact, or drop.1 / drop.2")
    poses = json.loads(args.poses.read_text()) if args.poses.exists() else {}
    measured = client.request(f"/mcp/plukplay/pose/{quote(args.robot, safe='')}")
    poses[args.label] = measured["joints"]
    with tempfile.NamedTemporaryFile(mode="w", dir=args.poses.parent, delete=False) as stream:
        json.dump(poses, stream, indent=2, allow_nan=False)
        stream.write("\n")
    os.replace(stream.name, args.poses)
    print(f"Saved {args.label} in {args.poses}")


def powered(args):
    body = dict(robot_name=args.robot, interlock_confirmed=args.interlock_confirmed, mode=args.command)
    if args.mount_pixels:
        body["mount_pixels"] = json.loads(args.mount_pixels.read_text())
    if args.command == "step":
        body["same_camera_setup"] = args.same_camera_setup
    else:
        body["poses"] = json.loads(args.poses.read_text())
        body["j1_deadband_deg"] = args.j1_deadband_deg
    if args.command == "run":
        body["feedback"] = str(args.feedback.resolve(strict=True))
    result = client.request(f"/mcp/plukplay/{args.scenario}/start", body, timeout=60)
    run = f"/mcp/plukplay/runs/{result['run_id']}"
    report(f"Scenario {args.scenario} {args.command} started. Ctrl+C to stop. Worker log: {result['log_path']}")
    finished = False
    try:
        while True:
            status = client.request(f"{run}/heartbeat", {}, timeout=2)
            if not status["inference_active"]:
                finished = True
                if status.get("exit_code") != 0:
                    raise RuntimeError(status.get("error") or f"Worker stopped. See {result['log_path']}")
                report({"step": "Encoders confirmed the ACT step.", "approach": "Reached the taught standoff.",
                       "run": "Confirmed all deposits."}[args.command])
                return
            time.sleep(.5)
    finally:
        if not finished:
            try:
                client.request(f"{run}/stop", {}, timeout=8)
            except RuntimeError as error:
                report(f"Stop acknowledgement unavailable. {error}", error=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    load = commands.add_parser("load", help="Load and report each selected checkpoint in LeLab")
    load.add_argument("scenarios", nargs="*", type=int, metavar="SCENARIO",
                      help="Scenario numbers 1 to 4, or omit to load all four")
    frame = commands.add_parser("frame", help="Save a standing-camera JPEG for mount registration")
    frame.add_argument("output", type=Path)
    frame.add_argument("--robot", default="Robot", help="Saved LeLab robot name")
    preview = commands.add_parser("preview", help="Decode from a fresh LeLab recording observation")
    preview.add_argument("scenario", type=int, choices=range(1, 5))
    preview.add_argument("mount_pixels", type=Path, help="JSON mapping M1 to M8 to current camera [x, y] points")
    preview.add_argument("--pick", type=int, choices=(1, 2), default=1,
                         help="Use pick 2 for Scenario 4 after the first apple has been removed")
    capture = commands.add_parser("teach", help="Save measured joints from active teleoperation")
    capture.add_argument("label")
    capture.add_argument("poses", type=Path)
    capture.add_argument("--robot", default="Robot")
    for mode, help_text in (("step", "Send one bounded ACT approach step and confirm encoder motion"),
                            ("approach", "Move to the camera-selected taught standoff with suction off"),
                            ("run", "Run the harvest with live contact, vacuum and basket feedback")):
        command = commands.add_parser(mode, help=help_text)
        command.add_argument("scenario", type=int, choices=range(1, 5))
        if mode == "step":
            registration = command.add_mutually_exclusive_group(required=True)
            registration.add_argument("--mount-pixels", type=Path)
            registration.add_argument("--same-camera-setup", action="store_true",
                                      help="Use the recorded mount pixels for the unchanged camera and tree setup")
        else:
            command.add_argument("mount_pixels", type=Path)
            command.add_argument("poses", type=Path)
            command.add_argument("--j1-deadband-deg", type=float, default=0.,
                                 help="Measured joint 1 deadband for this arm, 0 to 1.5 degrees")
        command.add_argument("--interlock-confirmed", action="store_true", required=True,
                             help="Confirm the workspace is clear, the cup empty and the physical interlock working")
        command.add_argument("--robot", default="Robot")
        if mode == "run":
            command.add_argument("--feedback", type=Path, required=True)
    args = parser.parse_args()
    if args.command in ("load", "step", "approach", "run"):
        open_command_log(args)

    if args.command in ("teach", "step", "approach", "run"):
        try:
            if args.command == "teach":
                teach(args)
            else:
                powered(args)
        except KeyboardInterrupt:
            report("Interrupted by operator", error=True)
            return 130
        except (ValueError, KeyError, OSError, RuntimeError) as error:
            report(error, error=True)
            return 1
        return 0

    if args.command == "frame":
        try:
            data, _ = client.request("/mcp/camera-frame", {"robot_name": args.robot, "camera_name": "standing_cam"},
                                     raw=True)
            with args.output.open("xb") as stream:
                stream.write(data)
        except (OSError, RuntimeError) as error:
            print(error, file=sys.stderr)
            return 1
        print(args.output)
        return 0

    if args.command == "preview":
        try:
            mount_pixels = json.loads(args.mount_pixels.read_text())
            result = client.request(f"/mcp/plukplay/{args.scenario}/preview",
                                    {"mount_pixels": mount_pixels, "pick": args.pick}, timeout=60)
        except (OSError, RuntimeError, ValueError) as error:
            print(error, file=sys.stderr)
            return 1
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0

    scenarios = args.scenarios or range(1, 5)
    if any(scenario not in range(1, 5) for scenario in scenarios):
        load.error("scenario numbers must be between 1 and 4")
    status = 0
    for scenario in scenarios:
        try:
            result = client.request(f"/mcp/plukplay/{scenario}/load", {}, timeout=60)
        except RuntimeError as error:
            report(f"Scenario {scenario} — {error}", error=True)
            status = 1
        else:
            report(f"Scenario {scenario} — loaded {result['repo_id']} on {result['device']}")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
