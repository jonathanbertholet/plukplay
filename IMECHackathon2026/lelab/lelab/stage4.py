"""Decode a PlukPlay waypoint plan against a LeLab observation."""
import argparse
import csv
import json
from pathlib import Path
import sys

import cv2
import numpy as np

from .plukplay_releases import PLUKPLAY_SCENARIOS, WORKSPACE, plukplay_checkpoint

sys.path.insert(0, str(WORKSPACE / "data_processing/front_pick"))
sys.path.insert(0, str(WORKSPACE / "IMECHackathon2026/mecharm"))
from waypoint_act import REFERENCE_MOUNTS, WaypointACT
from mecharm_twin.apple_detection import detect_apples
from lerobot_robot_mecharm.pick_feedback import finite, verified_seal
from lerobot_robot_mecharm.waypoint import waypoint_action

class Stage4Decoder:
    """Produces nine 30 Hz samples for the six-joint/pump policy adapter.

    The owner supplies a registered frame on each selection. Subsequent queries
    retain that selection and use fresh measured joints and attachment evidence.
    """
    def __init__(self, checkpoint, *, j1_deadband_deg=0., plan_transform=None):
        self.policy = WaypointACT(checkpoint, learned_pump=True, contact_recovery=True,
                                  j1_deadband_deg=j1_deadband_deg, plan_transform=plan_transform)
        if self.policy.spec["version"] != 3 or not self.policy.spec.get("require_seal_feedback"):
            raise ValueError("Expected a two-slot, seal-gated PlukPlay waypoint policy")
        self.started = self.last_reading = self.seal_edge = None
        self.selected = None

    def decode(self, observation, target, *, now, feedback=None, shadow=False):
        if not finite(now):
            raise ValueError("Invalid acquisition clock")
        if target["mount_id"] != self.selected:
            self.started = now
            self.seal_edge = None
            self.selected = target["mount_id"]
        sealed = False
        if not shadow:
            captured = observation.get("encoder_sample_s")
            if not finite(captured) or not 0 <= now - captured <= .25:
                raise ValueError("Missing or stale measured joint observation")
            reading = feedback or {}
            t = reading.get("sampled_at")
            sealed = reading.get("vacuum_sealed")
            if (not finite(t) or type(sealed) is not bool or not 0 <= now - t <= .1
                    or self.last_reading is not None and t <= self.last_reading):
                raise ValueError("Missing or stale independent vacuum reading")
            self.last_reading = t
            if sealed:
                edge = reading.get("seal_time_s")
                if not finite(edge) or not self.started <= edge <= t:
                    raise ValueError("Vacuum edge predates this pick or follows the reading")
                if self.seal_edge is not None and edge != self.seal_edge:
                    raise ValueError("Unexpected second vacuum edge during the same pick")
                if self.seal_edge != edge and not verified_seal(
                    reading.get("rim_trace", ()), edge, reading.get("sample_period_s")
                ):
                    raise ValueError("Vacuum edge lacks 100 ms of pre-attachment rim load")
                self.seal_edge = edge
            elif self.seal_edge is not None and self.policy.stage < self.policy.spec["release_stage"]:
                raise ValueError("Vacuum lost before release")
        elif self.policy.target is not None and self.policy.spec["phases"][self.policy.stage] == "contact":
            raise ValueError("Shadow approach reached contact without seal evidence")
        self.policy.vacuum_confirmed = sealed
        return self._actions(observation, target)

    def supervised_actions(self, observation, target, *, now, operator_lift=False):
        captured = observation.get("encoder_sample_s")
        if not finite(now) or not finite(captured) or not 0 <= now - captured <= .25:
            raise ValueError("Missing or stale supervised joint observation")
        self.policy.vacuum_confirmed = False
        return self._actions(observation, target, operator_lift=operator_lift)

    def _actions(self, observation, target, *, operator_lift=False):
        state = np.array([observation[f"joint{i}.pos"] for i in range(1, 7)] + [observation["pump.pos"]])
        if state.shape != (7,) or not np.isfinite(state).all():
            raise ValueError("Missing or invalid measured MechArm state")
        kwargs = {"operator_lift": True} if operator_lift else {}
        rows = self.policy.chunk(observation.get("standing_cam"), state, target["center_px"],
                                 mount_id=target["mount_id"], **kwargs)
        return [waypoint_action(row) for row in rows]


def frame_registration(points):
    if set(points) != set(REFERENCE_MOUNTS):
        raise ValueError("Image registration requires all eight labeled mount points")
    pixels = np.float32([points[k] for k in REFERENCE_MOUNTS])
    if pixels.shape != (8, 2) or not np.isfinite(pixels).all() or (pixels < 0).any() or (pixels >= [640, 480]).any():
        raise ValueError("Mount coordinates must lie inside the native 640 × 480 frame")
    reference = np.float32(list(REFERENCE_MOUNTS.values()))
    transform, _ = cv2.findHomography(pixels, reference)
    if transform is None or not np.isfinite(transform).all():
        raise ValueError("Invalid recorded board registration")
    projected = cv2.perspectiveTransform(pixels.reshape(-1, 1, 2), transform).reshape(-1, 2)
    if not np.isfinite(projected).all() or np.max(np.linalg.norm(projected - reference, axis=1)) > 11:
        raise ValueError("Mount labels disagree with the registered board by more than the 11-pixel detection radius")
    return transform


def recorded_mount_pixels(path):
    with path.open(newline="") as stream:
        rows = [r for r in csv.DictReader(stream) if int(r["episode"]) == 0]
    return {r["mount_id"]: [float(r["reference_ep0_frame0_x_px_approx"]),
                            float(r["reference_ep0_frame0_y_px_approx"])] for r in rows}


def recorded_registration(path):
    return frame_registration(recorded_mount_pixels(path))


def shadow_observation(rgb, state, t, checkpoint, transform, *, scenario=None, pick=1):
    if rgb.shape != (480, 640, 3) or rgb.dtype != np.uint8:
        raise ValueError("Expected a native 640 × 480 physical RGB frame")
    observation = waypoint_action(state)
    image = cv2.warpPerspective(rgb, transform, (640, 480))
    targets = sorted((d for d in detect_apples(image, mount_centers=REFERENCE_MOUNTS) if d["mount_id"]),
                     key=lambda d: d["mount_id"])
    result = dict(source_time_s=float(t), detected=[d["mount_id"] for d in targets],
                  measured_deg=list(map(float, state[:6])), recorded_pump=float(state[6]),
                  hardware_writes=0, pick_evidence="unverified")
    if not targets:
        return dict(result, status="no camera target")
    if scenario == 1 and result["detected"] != ["M6"]:
        return dict(result, status="Scenario 1 expects one apple at M6")
    if scenario in (2, 3, 4):
        expected = 2 if scenario == 4 and pick == 1 else 1
        if len(targets) != expected:
            return dict(result, status=f"Scenario {scenario} expects {expected} detected apple(s)")
    decoder = Stage4Decoder(checkpoint)
    decoder.policy.pick_count = pick - 1
    chunk = decoder.decode({**observation, "standing_cam": image}, targets[0], now=float(t), shadow=True)
    if scenario is not None:
        policy = decoder.policy
        result["pick"] = pick
        result["nominal_waypoints"] = [
            {"phase": phase, "goal": waypoint_action([*(row[:6] * 90 + row[6:12] * 2), row[12]])}
            for phase, row in zip(policy.spec["phases"], policy.plan, strict=True)
        ]
    return dict(result, selected=targets[0]["mount_id"], phase=decoder.policy.events[-1]["phase"],
                commands=chunk, status="shadow prediction")


def replay(clip, checkpoint, transform):
    """First camera-selected plan only. The recording lacks seal and deposit measurements."""
    with np.load(clip / "joints.npz") as joints:
        states = joints["state"]
        timestamps = joints["source_timestamp_s"]
    reader = cv2.VideoCapture(str(clip / "approach.mp4"))
    try:
        for state, t in zip(states, timestamps, strict=True):
            ok, frame = reader.read()
            if not ok:
                raise ValueError("Recorded camera ended before its corresponding state")
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            result = shadow_observation(rgb, state, t, checkpoint, transform)
            if result["detected"]:
                return dict(clip=clip.name, **result)
        return dict(clip=clip.name, status="no camera target", hardware_writes=0, pick_evidence="unverified")
    finally:
        reader.release()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Preview a waypoint plan from saved recordings without opening the arm.")
    parser.add_argument("clips", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, help="Save the replay report as JSON")
    parser.add_argument("--checkpoint", type=Path, default=WORKSPACE /
                        "data/front_pick_act/policies/scenario-4-sequential-harvest-sim-v1")
    parser.add_argument("--mount-pixels", type=Path, default=WORKSPACE /
                        "data/clean_set_magnet_map_152304/magnet_contact_poses.csv")
    args = parser.parse_args()
    matrix = recorded_registration(args.mount_pixels)
    report = json.dumps([replay(clip, args.checkpoint, matrix) for clip in args.clips], indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(report + "\n")
    else:
        print(report)
