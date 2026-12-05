"""Powered PlukPlay waypoint execution inside LeLab's inference worker."""

import argparse
import copy
import json
import math
import os
from pathlib import Path
import signal
import time

import cv2
import numpy as np
import torch

from lerobot_robot_mecharm import MechArm270, MechArm270Config
from lerobot_robot_mecharm.mecharm270 import JOINT_KEYS, JOINT_LIMITS, PUMP_OFF_BELOW
from lerobot_robot_mecharm.pick_feedback import BasketEvidence, finite
from lerobot_robot_mecharm.tree_boundary import require_tree_clearance, tree_boundary_enabled

from .inference_preview import FramePublisher, PREVIEW_DIR_ENV
from .record import _build_camera_configs, _platform_backend
from .stage4 import Stage4Decoder, REFERENCE_MOUNTS, detect_apples, frame_registration, plukplay_checkpoint


SUPPORTED_CAMERA_FPS = (30, 60)


def joint_pose(values):
    pose = np.asarray(values, dtype=float)
    limits = np.asarray(JOINT_LIMITS)
    if (pose.shape != (6,) or not np.isfinite(pose).all() or
            np.any(pose < limits[:, 0]) or np.any(pose > limits[:, 1])):
        raise ValueError(f"Expected six measured MechArm joint angles within limits, got {values}")
    return pose


def registered_plan(policy, poses, pick, initial, approach_only, plan, release, *, recorded_transfer=False):
    """Anchor the learned joint-space route to taught poses in the current setup."""
    mount = policy.target_mount
    phases = policy.spec["phases"]
    contact = phases.index("contact")
    end = len(plan) - 1
    keys = [(0, f"{mount}.approach")]
    if not approach_only:
        keys.extend([(contact, f"{mount}.{policy.appearance}.contact"), (release, f"drop.{pick}")])
    if recorded_transfer:
        align = [i for i, phase in enumerate(phases[:contact]) if phase == "align"]
        carry = [i for i, phase in enumerate(phases) if phase == "carry"]
        if len(align) != 2 or len(carry) < 3:
            raise ValueError("Training poses require the Stage 1 alignment and carry waypoints")
        # Register the final approach along the board normal, including the two
        # intermediate targets. Interpolating joint corrections can bow this path.
        keys.extend([(align[0], "M6.align_far"), (align[1], "M6.align_near")])
        keys.extend([(carry[-3], "carry.clear"), (carry[-1], "carry.above_basket")])
    anchors = {}
    for index, key in keys:
        if key not in poses:
            raise ValueError(f"Missing measured pose '{key}' for this station")
        anchors[index] = joint_pose(poses[key])
    anchors[end] = initial

    # The physical driver reports measured angles. Include the learned servo
    # bias in each convergence target so a settled servo can advance phases.
    plan = plan.copy()
    plan[:, :6] += plan[:, 6:12] * (2 / 90)
    plan[:, 6:12] = 0
    # Preserve predicted displacements between anchors. The retreat near the fruit
    # uses the contact correction until carry starts. Keep release and withdrawal
    # in the same basket frame until the final return to the observation pose.
    corrections = {i: q - plan[i, :6] * 90 for i, q in anchors.items()}
    if not approach_only:
        corrections[phases.index("carry") - 1] = corrections[contact]
        corrections[release - 1] = corrections[release]
        corrections[end - 1] = corrections[release]
    indices = sorted(corrections)
    corrected = plan.copy()
    for axis in range(6):
        corrected[:, axis] += np.interp(range(len(plan)), indices,
                                        [corrections[i][axis] for i in indices]) / 90
    count = 1 if approach_only else len(plan)
    if not np.isfinite(corrected[:count]).all():
        raise ValueError("Non-finite ACT route")
    for phase, row in zip(phases, corrected[:count]):
        try:
            require_tree_clearance(joint_pose(row[:6] * 90))
        except ValueError as error:
            raise ValueError(f"{mount} pick {pick}, {phase}: {error}") from error
    return corrected


def select_targets(rgb, matrix, scenario, picked):
    if rgb.shape != (480, 640, 3) or rgb.dtype != np.uint8:
        raise ValueError("Expected a native 640×480 RGB standing_cam observation")
    image = cv2.warpPerspective(rgb, matrix, (640, 480))
    detections = [d for d in detect_apples(image, mount_centers=REFERENCE_MOUNTS) if d["mount_id"]]
    mounts = [d["mount_id"] for d in detections]
    if scenario == 1 and mounts != ["M6"]:
        seen = ", ".join(mounts) if mounts else "no registered apple"
        raise ValueError(f"Stage 1 needs one visible apple at M6. Camera detected {seen}.")
    expected = (2 if scenario == 4 else 1) - len(picked)
    if (len(mounts) != expected or any(m in picked for m in mounts)
            or len(set(mounts)) != len(mounts)):
        raise ValueError(f"Scenario {scenario} expected {expected} remaining apple(s); detected {mounts}")
    return image, sorted(detections, key=lambda d: d["mount_id"])


def check_camera_rate(camera, check_lease, clock=time.perf_counter, *, required_fps):
    if required_fps not in SUPPORTED_CAMERA_FPS:
        raise ValueError("standing_cam must be configured for 30 or 60 fps")
    minimum = required_fps * .99
    if not math.isfinite(camera.fps) or camera.fps < minimum:
        raise ValueError(f"standing_cam negotiated {camera.fps:g} fps for a {required_fps} fps profile")
    # The UVC bridge can advertise a faster mode than its RGB sensor delivers.
    # Measure distinct images against the rate saved for this station.
    for window in range(1, 3):
        previous = camera.async_read()
        start = clock()
        distinct = 0
        for _ in range(120):
            check_lease()
            frame = camera.async_read()
            if frame.shape != (480, 640, 3) or frame.dtype != np.uint8:
                raise ValueError("standing_cam must deliver 640 × 480 RGB frames")
            distinct += int(not np.array_equal(frame, previous))
            previous = frame
        rate = distinct / (clock() - start)
        if rate >= minimum:
            print(f"standing_cam: {required_fps} fps requested, {camera.fps:.2f} fps negotiated, "
                  f"{rate:.2f} distinct frames/s delivered", flush=True)
            return
        print(f"standing_cam startup sample {window}: {distinct}/120 changing frames, "
              f"{rate:.2f} distinct frames/s", flush=True)
    raise ValueError(f"standing_cam delivered {rate:.2f} distinct frames/s during the {required_fps} fps startup check")


class HarvestFeedback:
    """Consume atomic instrument snapshots on the host's monotonic clock."""
    def __init__(self, path):
        self.path = Path(path)
        self.deposits = {}
        self.pending = {}
        self.last = None

    def arm_release(self, mount, now, period):
        self.pending[mount] = now
        self.deposits[mount] = BasketEvidence(now, period)

    def snapshot(self):
        if not self.path.is_file():
            raise ValueError("Station feedback must be a regular file")
        with self.path.open("rb") as stream:
            raw = stream.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError("Oversized station feedback snapshot")
        return json.loads(raw)

    def read(self, clock):
        data = self.snapshot()
        t = data["sampled_at"]
        now = clock()
        if not finite(t) or not 0 <= now - t <= .1 or self.last is not None and t < self.last:
            raise ValueError("Missing or stale station feedback")
        if type(data["vacuum_sealed"]) is not bool:
            raise ValueError("Missing independent vacuum-switch state")
        if t != self.last and self.deposits:
            # The USB exhaust pulse blocks for a second. Replay the tracker's
            # buffered observations across it, including the first detachment.
            rows = [*data.get("basket_history", []), data]
            for mount, evidence in self.deposits.items():
                for row in rows:
                    ts = row["sampled_at"]
                    if not finite(ts) or ts > t:
                        raise ValueError("Invalid basket observation timestamp")
                    previous = self.pending.get(mount, evidence.last)
                    if previous is not None and ts <= previous:
                        continue
                    if mount in self.pending and ts - previous > evidence.max_gap:
                        raise ValueError(f"Missing measured detachment for {mount}")
                    sample = row["basket"][mount]
                    if mount in self.pending:
                        if type(sample["detached"]) is not bool:
                            raise ValueError(f"Invalid detachment reading for {mount}")
                        if not sample["detached"]:
                            self.pending[mount] = ts
                            continue
                        evidence.release = ts
                        del self.pending[mount]
                    evidence.observe(ts, **sample)
                    if evidence.invalid:
                        raise ValueError(f"Lost basket evidence for {mount}")
        self.last = t
        return data


def first_step(robot, goal, initial, observe, clock, sleep):
    delta = goal - initial
    span = np.max(np.abs(delta))
    if not np.isfinite(span) or span < .65:
        raise ValueError("Already at the first approach waypoint; no distinct ACT step available")
    command = joint_pose(initial + delta * min(1., robot.config.max_relative_target / span))
    require_tree_clearance(initial, command)
    obs = observe()
    measured = joint_pose([obs[k] for k in JOINT_KEYS])
    if np.max(np.abs(measured - initial)) > .2:
        raise ValueError("Arm moved during ACT selection; start from a stationary clear pose")
    sent = robot.send_action({**dict(zip(JOINT_KEYS, command, strict=True)), "pump.pos": 0.})
    print(f"First step: measured {measured.round(2).tolist()}, sent {[round(sent[k], 2) for k in JOINT_KEYS]}", flush=True)
    change = np.array([sent[k] for k in JOINT_KEYS]) - measured
    axis = int(np.argmax(np.abs(change)))
    if abs(change[axis]) < .4:
        raise ValueError("Driver did not accept a distinct step")
    until = clock() + 3.
    while clock() < until:
        sleep(1/30)
        obs = observe()
        travel = (obs[JOINT_KEYS[axis]] - measured[axis]) * np.sign(change[axis])
        if travel >= .4:
            return axis + 1, travel
    raise TimeoutError("ACT step sent, but encoders did not confirm motion within 3 seconds")


def supervised_pick(robot, decoder, station, target, image, initial, directory, observe, clock, sleep):
    """Run a registered M6 plan with human lift/release authorization. This path produces no seal evidence."""
    policy = decoder.policy
    poses = station["poses"].copy()
    recorded_transfer = station.get("use_training_poses", False)
    if recorded_transfer:
        print("Using starttrial1 episode 7 for transfer and release, with M6 estimated from "
              "paired M3/M6 training picks in set_clean episodes 8 and 11.", flush=True)

    def transform(plan, release):
        if "M6.contact" in poses:
            poses.setdefault(f"M6.{policy.appearance}.contact", poses["M6.contact"])
        route = registered_plan(policy, poses, 1, initial, False, plan, release,
                                recorded_transfer=recorded_transfer)
        # Settle at the taught drop with suction on before offering the release.
        route[release - 1, :6] = route[release, :6]
        return route

    def wait_for_operator(gate, observation):
        # No new motor or pump targets while the operator watches the live camera.
        hold = joint_pose([observation[k] for k in JOINT_KEYS])
        (directory / f"pending-{gate}").touch(exist_ok=False)
        approval = directory / f"approved-{gate}"
        print(f"Waiting for operator to authorize {gate}", flush=True)
        while True:
            fresh = observe()  # Keeps publishing frames and enforces the deadline and the owner lease.
            pose = joint_pose([fresh[k] for k in JOINT_KEYS])
            if not fresh["pump.pos"] or np.max(np.abs(pose - hold)) > robot.config.max_relative_target:
                raise ValueError(f"Arm pose or pump command changed while waiting for {gate}")
            if approval.exists():
                approval.unlink()
                print(f"Operator authorized {gate} at {pose.round(2).tolist()}", flush=True)
                return fresh
            sleep(1/30)

    policy.plan_transform = transform
    policy.contact_recovery = False  # Do not push beyond the taught contact looking for a seal.
    lift_allowed = released = False
    last_stage = None
    while True:
        obs = observe()
        authorize_lift = False
        if policy.target is not None and policy.spec["phases"][policy.stage] == "contact":
            q = joint_pose([obs[k] for k in JOINT_KEYS])
            if policy.ticks / 30 >= policy.duration and np.max(np.abs(policy.plan[policy.stage, :6]*90 - q)) <= .65:
                if not obs["pump.pos"]:
                    raise ValueError("ACT reached contact with the pump commanded off")
                obs = wait_for_operator("lift", obs)
                lift_allowed = True
                authorize_lift = True
        chunk = decoder.supervised_actions({**obs, "standing_cam": image}, target, now=clock(),
                                           operator_lift=authorize_lift)
        phase = policy.spec["phases"][policy.stage]
        if policy.stage != last_stage:
            print(f"Supervised M6 {policy.appearance}, stage {policy.stage} ({phase}), "
                  f"measured {[round(obs[k], 2) for k in JOINT_KEYS]}", flush=True)
            last_stage = policy.stage
        for action in chunk:
            tick = clock()
            obs = observe()
            if not released and obs["pump.pos"] and action["pump.pos"] <= PUMP_OFF_BELOW:
                if phase != "release" or not lift_allowed:
                    raise ValueError("Unexpected ACT pump-off before the supervised release")
                obs = wait_for_operator("release", obs)
                if np.max(np.abs(joint_pose([obs[k] for k in JOINT_KEYS]) - poses["drop.1"])) > .65:
                    raise ValueError("Arm moved away from the taught red-basket release pose")
                # Vent at the exact position the operator approved. Replan the
                # remainder of this waypoint against fresh encoders after the exhaust pulse.
                held_pose = {key: obs[key] for key in JOINT_KEYS}
                if robot.send_action({**held_pose, "pump.pos": action["pump.pos"]})["pump.pos"]:
                    raise ValueError("Driver did not accept the supervised release")
                released = True
                break
            robot.send_action(action)
            sleep(max(0, 1/30 - (clock()-tick)))
        obs = observe()
        if policy.finished([obs[k] for k in JOINT_KEYS]):
            if not released:
                raise ValueError("Supervised route ended before release")
            if robot.pump_commanded:
                robot.set_pump(False)
            print("Supervised M6 route complete. Operator authorized lift and release. "
                  "Rim load and basket containment unverified. Qualification: unscored.", flush=True)
            return


def execute(robot, decoder, scenario, station, feedback, duration, publish, *,
            clock=time.monotonic, sleep=time.sleep, check_lease=lambda: None, single_step=False,
            supervision_dir=None):
    matrix = frame_registration(station["mount_pixels"])
    poses = station["poses"]
    approach_only = feedback is None
    deadline = clock() + duration
    picked = []
    initial = None

    def observe():
        check_lease()
        if clock() >= deadline:
            raise TimeoutError("PlukPlay run reached its time limit")
        before = clock()
        obs = robot.get_observation()
        obs["encoder_sample_s"] = before
        publish(obs)
        check_lease()
        if clock() - before > .25 or clock() >= deadline:
            raise ValueError("Delayed joint or camera observation")
        return obs

    while len(picked) < (2 if scenario == 4 else 1):
        obs = observe()
        image, targets = select_targets(obs["standing_cam"], matrix, scenario, picked)
        target = targets[0]
        if initial is None:
            initial = joint_pose([obs[k] for k in JOINT_KEYS])
        pick = len(picked) + 1
        mount = target["mount_id"]
        print(f"Pick {pick}, camera target {mount}", flush=True)
        policy = decoder.policy
        if supervision_dir is not None:
            if scenario != 1 or single_step or feedback is not None:
                raise ValueError("Supervision requires the single-apple Stage 1 route")
            return supervised_pick(robot, decoder, station, target, image, initial,
                                   supervision_dir, observe, clock, sleep)
        if not approach_only and len(targets) == 2:
            # Validate the second fruit and basket slot before moving on pick one.
            # Rescan and decode again after the first actual deposit.
            probe = copy.copy(policy)
            probe.pick_count, probe.events = 1, []
            probe.plan_transform = lambda plan, release: registered_plan(
                probe, poses, 2, initial, False, plan, release)
            second = targets[1]
            probe.chunk(image, [*initial, obs["pump.pos"]], second["center_px"], mount_id=second["mount_id"])
        if single_step:
            decoder.decode({**obs, "standing_cam": image}, target, now=clock(), shadow=True)
            goal = policy.plan[0, :6] * 90 + policy.plan[0, 6:12] * 2
            axis, travel = first_step(robot, goal, initial, observe, clock, sleep)
            print(f"Encoder confirmed ACT motion for {mount}: joint {axis} moved {travel:.2f} degrees", flush=True)
            return
        policy.plan_transform = lambda plan, release: registered_plan(
            policy, poses, pick, initial, approach_only, plan, release)
        released = False
        last_stage = None
        while True:
            obs = observe()
            reading = feedback.read(clock) if feedback else None
            now = clock()
            if reading and policy.target_mount != mount and reading["vacuum_sealed"]:
                raise ValueError("New pick requires a clear vacuum switch")
            if reading and reading["vacuum_sealed"] and decoder.seal_edge is None and (
                    policy.target_mount != mount or policy.spec["phases"][policy.stage] != "contact"):
                raise ValueError("Unexpected seal before contact with the selected apple")
            # Image features are needed only when selecting a new target.
            obs["standing_cam"] = image
            chunk = decoder.decode(obs, target, now=now, feedback=reading, shadow=approach_only)
            phase = policy.spec["phases"][policy.stage]
            if approach_only and policy.stage != 0:
                print(f"Reached calibrated standoff for {mount}. Pump off.", flush=True)
                return
            if policy.stage != last_stage:
                print(f"Pick {pick} {mount} {policy.appearance}, stage {policy.stage} ({phase}), "
                      f"measured {[round(obs[k], 2) for k in JOINT_KEYS]}, "
                      f"target {np.round(policy.plan[policy.stage, :6].astype(float)*90, 2).tolist()}",
                      flush=True)
                last_stage = policy.stage
            for action in chunk:
                tick = clock()
                obs = observe()
                if feedback:
                    sample = feedback.read(clock)
                    if decoder.seal_edge is not None and not released and not sample["vacuum_sealed"]:
                        raise ValueError("Lost seal before the commanded release")
                    if sample["vacuum_sealed"] and decoder.seal_edge is not None and (
                            released or sample.get("seal_time_s") != decoder.seal_edge):
                        raise ValueError("Unexpected second seal edge during the pick")
                    if sample["vacuum_sealed"] and decoder.seal_edge is None:
                        if phase != "contact":
                            raise ValueError("Unexpected seal outside contact")
                        # Let the decoder validate the new edge before further motion.
                        break
                    if action["pump.pos"] <= PUMP_OFF_BELOW and obs["pump.pos"] and not released:
                        if phase != "release" or decoder.seal_edge is None or not sample["vacuum_sealed"]:
                            raise ValueError("Unexpected pump release")
                        if sample.get("over_red", {}).get(mount) is not True:
                            raise ValueError("Released fruit must be observed above the red basket")
                        feedback.arm_release(mount, clock(), sample["basket_period_s"])
                else:
                    action = {**action, "pump.pos": 0.}
                check_lease()
                if clock() - obs["encoder_sample_s"] > .25 or clock() >= deadline:
                    raise TimeoutError("Observation or run expired before motor dispatch")
                sent = robot.send_action(action)
                if feedback and obs["pump.pos"] and not sent["pump.pos"] and not released:
                    released = True
                    # Hold the cup over the basket until the tracker and the
                    # vacuum switch both report the actual release.
                    while True:
                        observe()
                        sample = feedback.read(clock)
                        if mount not in feedback.pending and not sample["vacuum_sealed"]:
                            break
                        sleep(1/30)
                sleep(max(0, 1 / 30 - (clock() - tick)))
            if not approach_only and policy.finished([obs[k] for k in JOINT_KEYS]):
                if (not released or sample["vacuum_sealed"]
                        or not all(ev.confirmed(clock()) for ev in feedback.deposits.values())):
                    raise ValueError("Route ended without a confirmed settled deposit")
                picked.append(mount)
                print(f"Confirmed deposit {pick} from {mount}", flush=True)
                break
    if robot.pump_commanded:
        robot.set_pump(False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("settings")
    args = json.loads(parser.parse_args().settings)
    if not tree_boundary_enabled():
        raise ValueError("Start LeLab with the registered Northstar tree boundary")
    torch.set_num_threads(1)
    station = args["station"]
    frame_registration(station["mount_pixels"])
    for values in station["poses"].values():
        joint_pose(values)
    feedback = HarvestFeedback(args["feedback"]) if args["feedback"] else None
    checkpoint = plukplay_checkpoint(args["scenario"], args.get("checkpoint"))
    print(f"Loading Scenario {args['scenario']} ({args['mode']}) from {checkpoint}", flush=True)
    decoder = Stage4Decoder(checkpoint, j1_deadband_deg=args["j1_deadband_deg"])
    print(f"ACT loaded on {decoder.policy.device}", flush=True)
    decoder.policy.contact_recovery = False
    if feedback and feedback.read(time.monotonic)["vacuum_sealed"]:
        raise ValueError("Vacuum switch must be clear before starting a pick")
    robot = MechArm270(MechArm270Config(
        id="mecharm270", port=args["port"], calibration_verified=True, policy_control=True,
        allow_experimental_motion=True, pump_enabled=True, home_on_connect=False,
        policy_j1_deadband_deg=args["j1_deadband_deg"],
        cameras=_build_camera_configs(args["cameras"], _platform_backend())))
    directory = Path(os.environ[PREVIEW_DIR_ENV])
    supervised = args["mode"] == "supervised"
    if supervised:
        print("Supervised physical attempt. Vacuum and rim load unmeasured. Qualification: unscored.", flush=True)
    publisher = FramePublisher(directory, ["standing_cam"])
    def check_lease():
        age = time.time() - (directory / "heartbeat").stat().st_mtime
        if not 0 <= age < 3 or os.getppid() != args["server_pid"]:
            raise RuntimeError("Lost localhost operator heartbeat")
    def stop(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try:
        check_lease()
        cam = args["cameras"]["standing_cam"]
        print(f"Opening MechArm USB at {args['port']} and standing_cam "
              f"{cam.get('device_name') or cam.get('unique_id')} at index {cam['camera_index']}", flush=True)
        robot.connect()
        print("USB connected and encoders read. Measuring camera delivery.", flush=True)
        check_camera_rate(robot.cameras["standing_cam"], check_lease, required_fps=cam.get("source_fps", cam["fps"]))
        print("Rollout setup complete", flush=True)
        execute(robot, decoder, args["scenario"], station, feedback, args["duration_s"],
                publisher.publish, check_lease=check_lease, single_step=args["mode"] == "step",
                supervision_dir=directory if supervised else None)
    finally:
        if robot._controller is not None:
            try:
                robot.stop()
            finally:
                # The driver disconnects without releasing torque or venting a held fruit.
                robot.disconnect()


if __name__ == "__main__":
    main()
