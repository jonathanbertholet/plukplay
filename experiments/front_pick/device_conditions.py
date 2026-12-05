"""Paired Stage 4 verification on M6 and M2 with simulated joint 1 play and sensor streams."""
import argparse
from contextlib import ExitStack
from datetime import datetime
import json
from pathlib import Path
import sys
import tempfile

import numpy as np
import torch
import mujoco

from corrective_status import publish
from evaluate import MechArmTwin, Miss, arm_trial
from policy import OUT, ROOT
from qualify_orchard import station_for
from orchard_trials import ContactFootage
from station_registration import register_station
sys.path.insert(0, str(ROOT / "station/mecharm"))
sys.path.insert(0, str(ROOT / "station/lelab"))
from lelab.stage4 import Stage4Decoder
from lerobot_robot_mecharm.pick_feedback import BasketEvidence
from lerobot_robot_mecharm import MechArm270, MechArm270Config
from lerobot_robot_mecharm.waypoint import waypoint_action

CHECKPOINT = "scenario-4-sequential-harvest-sim-v1"
SEED = 3775374621


class TwinTransport:
    """Only receives the bounded writes emitted by the real LeLab driver."""
    def __init__(self, twin):
        self.twin = twin

    def send_angles(self, targets, speed):
        self.twin.last_command_time = self.twin.data.time

    def stop(self):
        pass


class BenchDriver(MechArm270):
    def _policy_time(self):
        return self._controller.twin.data.time

    def set_pump(self, enabled):
        self._pump_state = enabled


class BenchTwin(MechArmTwin):
    """Drive MuJoCo using the LeLab policy owner, substituting only its clock and devices."""
    def command(self, action):
        self.last_requested = self._action_array(action).copy()
        self.driver._last_measured = (self.data.time, self.joint_degrees.tolist())
        sent = np.array(list(self.driver.send_action(waypoint_action(action)).values()))
        self.targets_deg = sent[:6].copy()
        self.pump = bool(sent[6])
        self.data.ctrl[:] = np.deg2rad(self.targets_deg + self.offsets)
        self.effective_j1 = np.clip(self.effective_j1, sent[0] - self.play, sent[0] + self.play)
        self.data.ctrl[0] = np.deg2rad(self.effective_j1 + self.offsets[0])
        return sent


class BenchFeedback:
    def __init__(self, twin, feedback):
        self.twin = twin
        self.feedback = feedback
        self.drops = {}

    def reading(self):
        if self.feedback == "pump-only":
            return {"pump": self.twin.pump}
        reading = dict(sampled_at=self.twin.data.time, vacuum_sealed=self.twin.held is not None)
        if self.twin.held is None:
            return reading
        seal = self.twin.seals[-1]
        # The twin samples its rim sensors only while suction is commanded on.
        return dict(reading, seal_time_s=seal["time_s"], sample_period_s=seal["physics_step_s"],
                    rim_trace=[dict(row, pump_on=True) for row in seal["load_trace"]])

    def observe(self, twin, old_held, previous_pump):
        t = twin.data.time
        tip = twin.data.site_xpos[twin.tip_id]
        if old_held is not None and previous_pump and not twin.pump:
            self.drops[old_held["name"]] = (old_held, tip.copy(), BasketEvidence(t, 1 / 30))
        for name, (fruit, release_tip, evidence) in self.drops.items():
            evidence.observe(t, inside_red=bool(twin.in_target_basket(fruit)),
                             settled=name in twin.collected, detached=twin.held is not fruit,
                             withdrawal_mm=float(np.linalg.norm(tip - release_tip) * 1000))

    def confirmed(self, names, now):
        return names == self.drops.keys() and all(ev.confirmed(now) for _, _, ev in self.drops.values())


def attempt(folder, seed, width, compensation, source):
    station, layout = station_for(4, seed)
    if {m for m, f in layout.items() if f.startswith("apple")} != {"M2", "M6"}:
        raise ValueError("This paired diagnostic requires apples at M6 and M2")
    return run_station(folder, seed, station, layout, OUT / "policies" / CHECKPOINT, width,
                       compensation, source, reverse=True, single=False, registered=False)


def run_station(folder, seed, station, layout, checkpoint, width, compensation, source, *,
                reverse, single, registered, closeup=False, contact_trim=None):
    path = folder / "station.json"
    path.write_text(json.dumps(station, indent=2))
    with tempfile.TemporaryDirectory() as model:
        twin = BenchTwin(path, output=model, seed=seed)
        try:
            twin.play = width
            twin.effective_j1 = twin.joint_degrees[0]
            config = MechArm270Config(port="simulated", id="stage4-sim", calibration_dir=Path(model),
                                      calibration_verified=True, policy_control=True, pump_enabled=True,
                                      allow_experimental_motion=True, policy_j1_deadband_deg=compensation)
            driver = BenchDriver(config)
            driver._controller = TwinTransport(twin)
            driver._setpoint = twin.joint_degrees.tolist()
            driver._last_write_time = -float("inf")
            driver._pump_state = False
            twin.driver = driver
            feedback = BenchFeedback(twin, source)
            image_transform, plan_transform = register_station(twin) if registered else (None, None)
            decoder = Stage4Decoder(checkpoint, j1_deadband_deg=compensation, plan_transform=plan_transform)
            policy = decoder.policy
            if contact_trim is not None:
                policy.m2_contact_trim_deg = tuple(contact_trim)
            contact_diagnostics = []

            def sample_contact():
                if policy.events[-1]["phase"] != "contact" or twin.held is not None or twin.steps % 6:
                    return
                fruit = next(f for f in twin.fruits if f["name"] == layout[policy.target_mount])
                normal = twin.data.xmat[twin.model.body("tree").id].reshape(3,3)[:,1]
                tip = twin.data.site_xpos[twin.tip_id]
                toward = twin.data.xpos[fruit["body_id"]]-tip
                axis = twin.data.site_xmat[twin.tip_id].reshape(3,3) @ twin.config["suction"]["axis_in_pump_head"]
                rim = []
                for index, c in enumerate(twin.data.contact):
                    pair = {c.geom1,c.geom2}
                    if fruit["surface_id"] in pair and pair & twin.rim_geoms:
                        wrench = np.zeros(6)
                        mujoco.mj_contactForce(twin.model,twin.data,index,wrench)
                        rim_geom = next(iter(pair & twin.rim_geoms))
                        point = twin.data.xpos[fruit["body_id"]]-c.pos
                        patch = np.degrees(np.arccos(np.clip(point@normal/np.linalg.norm(point),-1,1)))
                        direction = c.frame[:3] if c.geom1 == rim_geom else -c.frame[:3]
                        incidence = np.degrees(np.arccos(np.clip(axis@direction,-1,1)))
                        rim.append(dict(segment=twin.model.geom(rim_geom).name, force=round(wrench[0],4),
                            depth=round(1000*(tip-c.pos)@axis,3), patch=round(patch,2), incidence=round(incidence,2),
                            position_mm=(1000*c.pos).round(3).tolist()))
                contact_diagnostics.append(dict(time=twin.data.time, face=np.degrees(np.arccos(np.clip(normal@toward/np.linalg.norm(toward),-1,1))),
                    wrist=np.degrees(np.arccos(np.clip(normal@axis,-1,1))), partial_load_s=twin.seal_time, rim=rim,
                    tip_mm=(1000*tip).tolist(), fruit_mm=(1000*twin.data.xpos[fruit["body_id"]]).tolist()))

            def owner_commands(rgb, state, selected):
                observation = {**waypoint_action(state), "standing_cam": rgb, "encoder_sample_s": twin.data.time}
                try:
                    actions = decoder.decode(observation, selected, now=twin.data.time, feedback=feedback.reading())
                except ValueError as error:
                    raise Miss(str(error)) from error
                return np.array([list(action.values()) for action in actions])

            with ExitStack() as recordings:
                contact_frame = sample_contact
                if closeup:
                    footage = ContactFootage(twin, folder)
                    recordings.callback(footage.close)
                    def contact_frame():
                        sample_contact()
                        footage.capture(policy.events[-1]["phase"], policy.target_mount, layout)
                result = arm_trial(policy, twin, layout, seed, folder, reverse, full_harvest=True,
                                   single_native=single, camera_mount_input=True, qualify=True,
                                   register_image=image_transform, owner_commands=owner_commands,
                                   basket_feedback=feedback, on_step=contact_frame)
            result.update(last_phase=policy.events[-1]["phase"] if policy.events else "before motion",
                          phases=policy.events, checksum=policy.spec["sha256"])
            if not result["success"]:
                result["contact_diagnostics"] = contact_diagnostics
            return result
        finally:
            twin.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--play", type=float, required=True, choices=(1., 1.5))
    parser.add_argument("--adapted", action="store_true")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--feedback", choices=("instrumented", "pump-only"), default="instrumented")
    args = parser.parse_args()
    torch.set_num_threads(1)
    root = OUT / "evaluation/device-conditions"
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=root))
    run = folder.name
    row = dict(batch=run, mount="M6 then M2", seed=args.seed, play_deg=args.play, compensation=args.adapted,
               paced=args.adapted, decoder="LeLab", driver="LeLab", feedback=args.feedback, status="running", success=False)

    def save():
        (folder / "summary.json").write_text(json.dumps(row, indent=2))
        publish(group="device_conditions", key=run, record=row)

    save()
    try:
        result = attempt(folder, args.seed, args.play, args.play if args.adapted else 0., args.feedback)
        (folder / "result.json").write_text(json.dumps(result, indent=2))
        row.update(status=result["status"], success=result["success"], last_phase=result["last_phase"],
                   mounts=result["selected_mounts"], deposits=len(result["deposits"]),
                   replay="/media/" + str((folder / "rollout.mp4").relative_to(OUT)))
    except Exception as error:
        row["status"] = f"Execution error: {error}"
        raise
    finally:
        save()
        print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
