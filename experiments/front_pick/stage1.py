"""One fixed M6 apple. Run the calibrated teacher, then five consecutive ACT deposits."""
import argparse
from contextlib import ExitStack
from datetime import datetime
import json
from pathlib import Path
import tempfile
import time

import mujoco.viewer
import numpy as np
import torch

from basket_variation import BASKET_SHIFTS_MM, shift_baskets
from corrective_status import publish
from evaluate import OUT, MechArmTwin, Miss, arm_trial, harvest_station, seal_angles
from orchard_demos import Labels
from orchard_trials import ContactFootage
from station_registration import register_station, shift_camera_height
from waypoint_act import WaypointACT

CHECKPOINT = "orchard-rim-v4"
MOUNT = "M6"


def fixed_station(mount=MOUNT):
    station, layout = harvest_station(control="adapter")
    fruit = {item["name"]: item for item in station["fruits"]}
    station["tree"]["mounts"] = [
        dict(name=mount, position_m=fruit[name]["position_m"], radius_m=fruit[name]["radius_m"])
        for mount, name in layout.items()
    ]
    apple = fruit[layout[MOUNT]]
    station["fruits"] = [{**apple, "position_m": fruit[layout[mount]]["position_m"]}]
    station.pop("basket_contents", None)
    station["randomization"]["enabled"] = False
    return station, {slot: apple["name"] if slot == mount else None for slot in layout}


class Evidence:
    def __init__(self, twin, progress):
        self.t = twin
        self.fruit = twin.fruits[0]
        self.basket = twin.data.xpos[twin.basket_ids["red"]]
        self.normal = twin.data.xmat[twin.model.body("tree").id].reshape(3, 3)[:, 1]
        self.previous_q = twin.joint_degrees.copy()
        self.previous_pos = self.fruit_position()
        self.previous_tip = twin.data.site_xpos[twin.tip_id].copy()
        self.history = [self.previous_tip]
        self.was_held = False
        self.last_write = twin.last_command_time
        self.rows, self.writes, self.contacts = [], [], []
        self.release = None
        self.release_tip = None
        self.withdrawal = 0.
        self.progress = progress
        self.phase = None

    def fruit_position(self):
        return self.t.data.xpos[self.fruit["body_id"]].copy()

    def sample(self, phase):
        t = self.t
        tip = t.data.site_xpos[t.tip_id].copy()
        if len(t.seals) > len(self.contacts):
            self.contacts.append(seal_angles(self.history, t.seals[-1], self.normal))
        self.history.append(tip)
        if self.was_held and not t.pump and t.held is None:
            self.release = ((self.previous_pos - self.basket)*1000).tolist()
            self.release_tip = self.previous_tip
        if self.release_tip is not None and not t.pump:
            self.withdrawal = max(self.withdrawal, float(np.linalg.norm(tip-self.release_tip)*1000))
        if self.last_write != t.last_command_time:
            self.writes.append(dict(time_s=t.last_command_time, measured_deg=self.previous_q.tolist(),
                                    sent_deg=t.targets_deg.tolist()))
            self.last_write = t.last_command_time
        self.previous_q = t.joint_degrees.copy()
        self.previous_tip = tip
        self.previous_pos = self.fruit_position()
        self.was_held = t.held is not None
        self.rows.append([t.data.time, *t.last_requested, *t.targets_deg, *self.previous_q,
                          int(t.pump), int(self.was_held), *tip, *self.previous_pos])
        if phase != self.phase:
            self.phase = phase
            self.progress(phase)

    def finish(self, folder, status):
        t = self.t
        joints = [f"J{i}" for i in range(1, 7)]
        columns = ["time_s", *["requested_"+j for j in joints], "pump_request",
                   *["sent_"+j for j in joints], *["measured_"+j for j in joints],
                   "pump", "held", "tip_x", "tip_y", "tip_z", "apple_x", "apple_y", "apple_z"]
        np.savez_compressed(folder/"commands.npz", columns=columns, samples=self.rows)
        step = max((np.max(np.abs(np.subtract(w["sent_deg"], w["measured_deg"]))) for w in self.writes), default=0.)
        spacing = min(np.diff([w["time_s"] for w in self.writes]), default=None)
        settled = t.settle_times[self.fruit["name"]]
        front = len(self.contacts) == 1 and all(self.contacts[0][key] is not None and self.contacts[0][key] <= 8
                for key in ("approach_30mm", "approach_15mm", "centering")) and self.contacts[0]["wrist"] <= 18
        rim = len(t.rim_geoms) == 16 and len(t.seals) == 1 and all(
            s["duration_s"] >= .1-1e-9 and s["min_force_n"] > 0 and s["min_loaded_segments"] >= 2
            and s["min_contact_span_mm"] >= 3 and s["max_gap_mm"] <= 0 for s in t.seals)
        half = np.array(t.target_basket["inner_half_size_m"])*1000
        release_ok = self.release is not None and all(np.abs(self.release[:2]) <= half[:2]) and 0 < self.release[2] < 45
        checks = dict(front=front, rim=rim, release=bool(release_ok), withdraw=self.withdrawal >= 20,
                      settled=settled >= 1 and not t.pump and t.held is None and t.collected == {self.fruit["name"]},
                      adapter=bool(step <= 2+1e-9 and spacing is not None and spacing >= .30-1e-9 and
                                   all(np.all((t.limits[:,0] <= w["sent_deg"]) & (w["sent_deg"] <= t.limits[:,1])) for w in self.writes)))
        if status == "success" and not all(checks.values()):
            status = "failed " + ", ".join(k for k, v in checks.items() if not v)
        return dict(status=status, success=status=="success", checks=checks, angles_deg=self.contacts,
                    seals=t.seals, release_offset_mm=self.release, settled_seconds=settled,
                    withdrawal_mm=self.withdrawal, max_write_deg=step, min_write_interval_s=spacing,
                    joint_writes=self.writes, seconds=t.data.time)


def run_attempt(cfg, layout, folder, actor, progress, live, *, camera_select=False, station_tolerance=False):
    mount = next(slot for slot, fruit in layout.items() if fruit is not None)
    title = f"Stage {2 if camera_select else 1}  |  ACT  |  {mount}"
    with tempfile.TemporaryDirectory() as model, ExitStack() as stack:
        t = MechArmTwin(cfg, output=model, seed=0)
        stack.callback(t.close)
        evidence = Evidence(t, progress)
        video = ContactFootage(t, folder)
        stack.callback(video.close)
        view = None
        if live:
            view = stack.enter_context(mujoco.viewer.launch_passive(t.model, t.data, show_left_ui=False, show_right_ui=False))
            print("Live native viewer open", flush=True)
        start = time.monotonic()

        def sample(phase):
            evidence.sample(phase)
            video.capture(phase, mount, layout)
            if view is not None and t.steps % 2 == 0:
                if not view.is_running():
                    raise Miss("viewer closed")
                close = phase in {"align", "contact", "seal", "retreat"}
                view.cam.lookat[:] = t.data.site_xpos[t.tip_id] if close else [-.025, -.060, .13]
                view.cam.distance, view.cam.azimuth, view.cam.elevation = (.15, 120, -14) if close else (.62, 103, -25)
                view.set_texts((mujoco.mjtFontScale.mjFONTSCALE_100, mujoco.mjtGridPos.mjGRID_BOTTOMLEFT,
                                title, phase))
                view.sync()
                time.sleep(max(0., start + t.data.time/2 - time.monotonic()))

        status = "success"
        try:
            if actor == "Teacher":
                teacher = Labels(t, lambda h: sample(h.phase), basket_only_release=False)
                teacher.waypoints = []
                teacher.pick(mount)
                teacher.phase = "observe"
                teacher.joints(teacher.observation_pose)
            else:
                camera, plan = register_station(t) if station_tolerance else (None, None)
                policy = WaypointACT(OUT/"policies"/CHECKPOINT, learned_pump=True, plan_transform=plan)
                result = arm_trial(policy, t, layout, 0, folder, False,
                                   selected_mount=None if camera_select else mount, single_native=True, full_harvest=True,
                                   camera_mount_input=camera_select,
                                   register_image=camera,
                                   on_step=lambda: sample(policy.events[-1]["phase"]))
                result.update(events=policy.events, checkpoint=policy.spec["sha256"])
                (folder/"policy-result.json").write_text(json.dumps(result, indent=2))
                status = result["status"]
        except Miss as error:
            status = str(error)
        return evidence.finish(folder, status)


def main(live, *, basket_profile=None, station_tolerance=False):
    torch.set_num_threads(1)
    station, layout = fixed_station()
    offsets = shift_baskets(station, basket_profile) if basket_profile else {}
    camera_offset = shift_camera_height(station, basket_profile) if station_tolerance else 0
    batch = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    root = OUT/"evaluation/stage1"/CHECKPOINT/batch
    root.mkdir(parents=True)
    cfg = root/"station.json"
    cfg.write_text(json.dumps(station, indent=2))
    summary = dict(batch=batch, checkpoint=CHECKPOINT, layout=layout, reset_deg=station["initial_joints_deg"],
                   required_streak=5, streak=0, attempts=[])
    if basket_profile:
        summary.update(basket_variation=True, basket_profile=basket_profile, basket_offsets_mm=offsets)
    if station_tolerance:
        summary.update(station_tolerance=True, camera_height_offset_mm=camera_offset)
    for actor in ["Teacher", *(f"ACT {i}" for i in range(1, 6))]:
        folder = root/actor.lower().replace(" ", "-")
        folder.mkdir()
        row = dict(actor=actor, status="starting", success=False)
        summary["attempts"].append(row)

        def progress(status):
            row["status"] = status
            publish(group="stage1", key=batch, record=summary)
            (root/"summary.json").write_text(json.dumps(summary, indent=2))

        progress("starting")
        try:
            result = run_attempt(cfg, layout, folder, actor, progress, live and actor == "ACT 1",
                                 station_tolerance=station_tolerance)
        except Exception as error:
            progress(f"execution error: {error}")
            raise
        (folder/"result.json").write_text(json.dumps(result, indent=2))
        prefix = "/media/" + str(folder.relative_to(OUT)) + "/"
        row.update(success=result["success"], angles_deg=result["angles_deg"], release_offset_mm=result["release_offset_mm"],
                   settled_seconds=result["settled_seconds"], seals=[{k:v for k,v in s.items() if k not in ("contact","load_trace")} for s in result["seals"]])
        for file in ("cup-contact.mp4", "rollout.mp4"):
            if (folder/file).is_file():
                row[file] = prefix + file
        if actor != "Teacher":
            summary["streak"] = summary["streak"] + 1 if result["success"] else 0
        progress(result["status"])
        print(batch, actor, result["status"], result["angles_deg"], "streak", summary["streak"], flush=True)
        if actor != "Teacher" and not result["success"] and not basket_profile:
            break
    return summary["streak"] == 5


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Show the first ACT attempt in native MuJoCo")
    parser.add_argument("--basket-profile", choices=BASKET_SHIFTS_MM, help="Use a fixed shifted basket placement for the entire gate")
    parser.add_argument("--station-tolerance", action="store_true", help="Shift camera height and apply camera and basket calibration")
    args = parser.parse_args()
    if args.station_tolerance and not args.basket_profile:
        parser.error("--station-tolerance requires a basket profile")
    raise SystemExit(0 if main(args.live, basket_profile=args.basket_profile,
                              station_tolerance=args.station_tolerance) else 1)
