"""Run a camera-selected, one-at-a-time apple harvest in the fixed MechArm twin."""
import argparse
from contextlib import ExitStack
from datetime import datetime
import json
from pathlib import Path
import random
import secrets
import subprocess
import time

import mujoco
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from mecharm_twin import MechArmTwin
from mecharm_twin.apple_detection import REFERENCE_MOUNTS, annotated_image, detect_apples
from mecharm_twin.model import OUTPUT, load_station
from mecharm_twin.suction_ik import Miss, SuctionIK, unit


# Calibration of the empty mount locations from the reference station definition.
# The same table is used for every scan, including when fruit swap mounts.
REFERENCE_OCCUPANTS = {"M1": "apple_2", "M2": "orange_3", "M3": "pear_1", "M4": "orange_1",
                       "M5": "orange_2", "M6": "apple_1", "M7": "pear_2", "M8": "pear_3"}


# Front approach calibration. Tilt is measured from the inward panel normal;
# azimuth is in the plane of the board. The joint seed selects an elbow posture.
FRONT_APPROACHES = {
    "M1": (10, 0, [-74, 86, -71, 89, 90, 0]),
    "M2": (15, 0, [-72, 73, -63, 91, 83, 0]),
    "M3": (5, 0, [-75, 72, -87, 91, 95, 0]),
    "M4": (5, -45, [-77, 43, -48, 87, 99, 0]),
    "M5": (5, -45, [-80, 29, -1, 80, 99, 0]),
    "M6": (10, 0, [-85, 5, 8, 87, 99, 0]),
    "M7": (20, -45, [-89, -20, 26, 74, 99, 0]),
    "M8": (0, 0, [-85, 35, 22, 72, 99, 0]),
}


def fruit_layout(seed=None, *, swap=False):
    occupants = list(REFERENCE_OCCUPANTS.values())
    if seed is not None:
        random.Random(seed).shuffle(occupants)
    elif swap:
        a, b = occupants.index("apple_1"), occupants.index("pear_1")
        occupants[a], occupants[b] = occupants[b], occupants[a]
    return dict(zip(REFERENCE_OCCUPANTS, occupants, strict=True))


def harvest_station(seed=None, *, swap=False, control="direct"):
    station = load_station()
    station["control"]["mode"] = control
    if control == "adapter":
        station["episode_seconds"] = 600
    layout = fruit_layout(seed, swap=swap)
    fruit = {item["name"]: item for item in station["fruits"]}
    positions = {m: fruit[name]["position_m"] for m, name in REFERENCE_OCCUPANTS.items()}
    for mount, name in layout.items():
        fruit[name]["position_m"] = positions[mount]
    return station, layout


def harvest_suction(phase):
    """Hold suction from the first harvest command through carry; release until clear."""
    return phase not in {"release", "withdraw"}


class Harvest(SuctionIK):
    def __init__(self, twin, frame_callback, *, basket_only_release=True):
        super().__init__(twin, np.random.default_rng(0))
        reference_station = load_station()
        reference = {f["name"]: np.array(f["position_m"]) for f in reference_station["fruits"]}
        self.mounts = {m: reference[name] for m, name in REFERENCE_OCCUPANTS.items()}
        self.frame_callback = frame_callback
        self.basket_only_release = basket_only_release
        self.phase = "observe"
        self.mount = ""
        self.deposits = []
        self.scans = []
        self.distractors = [(f, twin.data.xpos[f["body_id"]].copy()) for f in twin.fruits
                            if f.get("role") != "preload" and f["kind"] != "apple"]
        self.max_disturbance = 0.0
        observe = twin.config.get("observation_joints_deg", reference_station["initial_joints_deg"])
        self.observation_pose = np.radians(np.asarray(observe) + twin.offsets)
        self.contact_angles = []
        self.adapter = twin.config["control"]["mode"] == "adapter"
        self.writes = []
        self.max_tracking_error = 0.0

    def tick(self, goal, pump):
        if self.basket_only_release:
            pump = harvest_suction(self.phase)
        t = self.t
        correction = np.clip(t.data.qfrc_bias[t.vadr] / t.model.actuator_gainprm[:, 0], -.045, .045)
        action = np.r_[np.degrees(goal + correction) - t.offsets, float(pump)]
        if self.adapter:
            previous = t.last_command_time
            measured = t.joint_degrees
            self.max_tracking_error = max(self.max_tracking_error, float(np.max(np.abs(measured - t.targets_deg))))
        _, _, _, expired, info = t.step(action, images=False)
        if self.adapter and t.last_command_time != previous:
            self.writes.append({"time_s": t.last_command_time, "phase": self.phase, "mount": self.mount,
                                "measured_deg": measured.tolist(), "sent_deg": t.targets_deg.tolist(),
                                "pump": t.pump})
        self.frame_callback(self)
        for fruit, initial in self.distractors:
            drift = np.linalg.norm(t.data.xpos[fruit["body_id"]] - initial)
            self.max_disturbance = max(self.max_disturbance, float(drift))
            if drift > .003 or fruit["name"] in t.picked or not t.data.eq_active[fruit["stem_id"]]:
                raise Miss(f"Disturbed {fruit['name']} during {self.phase} ({drift*1000:.1f} mm)")
        if info.get("failure") or expired:
            raise Miss(info.get("failure", "simulation time limit"))

    def joints(self, goal, pump=False, seconds=.65):
        start = self.t.data.qpos[self.t.qadr].copy()
        # A smoothstep peaks at 1.5 times its mean speed. Leave room for
        # tracking and gravity compensation within the adapter's measured-step cap.
        speed = np.radians(3.0) if self.adapter else .8
        n = int(np.ceil(30 * max(seconds, np.max(np.abs(goal-start)) / speed)))
        for u in np.linspace(0, 1, n):
            self.tick(start + (goal-start) * u*u*(3-2*u), pump)
            if self.phase=="contact" and self.t.rim_geoms and self.t.held:
                return
            if self.phase in {"retreat", "carry", "lower"} and self.t.held is None:
                raise Miss(f"Lost suction during {self.phase}")
        if self.adapter:
            for _ in range(90):
                error = np.degrees(goal - self.t.data.qpos[self.t.qadr])
                if np.max(np.abs(error)) <= .65:
                    return
                self.tick(goal, pump)
                if self.phase=="contact" and self.t.rim_geoms and self.t.held:
                    return
                if self.phase in {"retreat", "carry", "lower"} and self.t.held is None:
                    raise Miss(f"Lost suction during {self.phase}")
            raise Miss(f"Tracking stalled during {self.phase}: joint errors {error.round(2)} deg")

    def move(self, point, axis, phase, pump=False, seconds=.65):
        self.phase = phase
        if phase=="retreat" and self.t.cup_geom is not None:
            for i in (1,2):
                q=np.radians(self.contact_path[i]["joint_deg"])
                self.joints(q,pump,seconds)
            return q
        q = self.ik(point, axis, self.t.data.qpos[self.t.qadr])
        self.joints(q, pump, seconds)
        return q

    def basket_drop_xy(self, basket):
        if not self.deposits:
            return basket[:2] + [.003, .0145]
        previous = self.t.model.body(self.deposits[-1]["fruit"]).id
        occupied_y = self.t.data.xpos[previous, 1] - basket[1]
        return basket[:2] + [-.003, -np.copysign(.0145, occupied_y)]

    def calibrated_front_approach(self,mount,p,right,normal):
        path=json.loads((Path(__file__).parent/"mecharm_twin/harvest_assets/front_contact_poses.json").read_text())[mount]
        if self.t.rim_geoms:
            # Scripted teacher can use station labels. ACT selects the corresponding output from RGB.
            fruit=min(self.t.fruits,key=lambda f:np.linalg.norm(self.t.data.xpos[f["body_id"]]-self.mounts[mount]))
            path=json.loads((Path(__file__).parent/"mecharm_twin/harvest_assets/front_rim_poses.json").read_text())[mount][fruit["name"]]
        self.phase="approach"
        for i in (3,2,1,0):
            q=np.radians(path[i]["joint_deg"])
            if i==2:
                pre_tip=self.t.data.site_xpos[self.t.tip_id].copy()
            if i<3:
                self.phase="align" if i else "contact"
            self.joints(q,pump=bool(i==0 and self.t.rim_geoms),seconds=.8)
            if i==0 and self.t.rim_geoms and self.t.held:
                q=self.t.data.qpos[self.t.qadr].copy()
        # Withdraw along the same panel-normal line after attachment.
        tilt,azimuth,_=FRONT_APPROACHES[mount]
        az=np.radians(azimuth)
        carry_axis=unit(normal+np.tan(np.radians(tilt))*(np.cos(az)*right+np.sin(az)*unit(np.cross(right,normal))))
        self.contact_path=path
        return pre_tip,p-.036*normal,carry_axis,q

    def front_approach(self,mount,p,right,normal):
        if self.t.cup_geom is not None:
            return self.calibrated_front_approach(mount,p,right,normal)
        tilt, azimuth, elbow_seed = FRONT_APPROACHES[mount]
        azimuth = np.radians(azimuth)
        tangent = np.cos(azimuth)*right + np.sin(azimuth)*unit(np.cross(right,normal))
        axis=unit(normal+np.tan(np.radians(tilt))*tangent)
        contact=p-.0175*axis
        pre=contact-.023*axis
        self.phase="approach"
        self.joints(self.ik(pre,axis,np.radians(elbow_seed)))
        pre_tip=self.t.data.site_xpos[self.t.tip_id].copy()
        q=self.move(contact,axis,"contact",seconds=.8)
        return pre_tip,pre,axis,q

    def pick(self, mount):
        t = self.t
        p = self.mounts[mount]
        self.mount = mount
        print(f"Selecting {mount} at {t.data.time:.1f}s", flush=True)
        right, normal = np.asarray(t.config["tree"]["axes_xy"]).reshape(2, 3)
        normal = unit(normal)
        pre_tip,pre,axis,q = self.front_approach(mount,p,right,normal)
        self.phase = "seal"
        for _ in range(25):
            self.tick(q, True)
            if t.held:
                break
        if not t.held:
            raise Miss(f"No seal at {mount}; tip is {np.round(1000*(t.data.site_xpos[t.tip_id]-p),1)} mm from center")
        fruit = t.held
        name = fruit["name"]
        if fruit["kind"] != "apple" or np.linalg.norm(t.data.xpos[fruit["body_id"]] - p) > .025:
            raise Miss(f"Attached to the wrong fruit at {mount}")
        tip = t.data.site_xpos[t.tip_id]
        face = t.data.xpos[fruit["body_id"]] - tip
        directions = {"cup_axis": t.data.site_xmat[t.tip_id].reshape(3, 3) @ self.axis_local,
                      "front_surface": face, "approach_travel": tip - pre_tip}
        angles = {key: float(np.degrees(np.arccos(np.clip(unit(vec) @ normal, -1, 1))))
                  for key, vec in directions.items()}
        self.contact_angles.append({"mount_id": mount, **angles})
        if max(angles.values()) > 30:
            raise Miss(f"Grasp outside the 30-degree front cone at {mount}: {angles}")
        self.move(pre, axis, "retreat", True)
        # Keep the fruit center on the requested route while letting the wrist
        # rotate during carry. Front orientation is required only at the tree.
        carry_axis = unit([.92, -.10, -.40])
        center = t.data.xpos[fruit["body_id"]]
        local_offset = t.data.site_xmat[t.tip_id].reshape(3, 3).T @ (center - t.data.site_xpos[t.tip_id])
        basket = t.data.xpos[t.basket_ids["red"]]
        xy = self.basket_drop_xy(basket)
        # Bring every mount into the same clear elbow posture in front of the
        # board. This also keeps subsequent basket motion away from the tree.
        self.phase = "carry"
        # Follow the outward normal until the apple clears neighboring fruit.
        # Joint interpolation straight to the transfer posture can cut back
        # through a lower mount while the elbow changes configuration.
        for distance in (.036, .050, .065):
            q = self.ik(p - distance * axis, axis, t.data.qpos[t.qadr], held_offset=local_offset)
            self.joints(q, True, .36)
        transit = self.ik([-.030, -.094, .150], carry_axis,
                          np.radians([-45, 16, -42, 4, 76, 0]), held_offset=local_offset)
        self.joints(transit, True)
        for waypoint in (np.r_[xy,.105], np.r_[xy,.054], np.r_[xy,.023], np.r_[xy,.0185]):
            self.phase = "carry" if waypoint[2] > .06 else "lower"
            q = self.ik(waypoint, carry_axis, t.data.qpos[t.qadr], held_offset=local_offset)
            self.joints(q, True)
        for _ in range(12):
            self.tick(q, True)
        if np.linalg.norm(t.data.xpos[fruit["body_id"]] - np.r_[xy,.0185]) > .012:
            raise Miss(f"Apple blocked above basket slot at {mount}")
        tip = t.data.site_xpos[t.tip_id].copy()
        tool_axis = t.data.site_xmat[t.tip_id].reshape(3, 3) @ self.axis_local
        self.phase = "release"
        self.tick(q, False)
        self.phase = "withdraw"
        away = tip - .030 * tool_axis + [0, 0, .027]
        q = self.ik(away, tool_axis, t.data.qpos[t.qadr], held_offset=np.zeros(3))
        self.joints(q)
        self.phase = "settle"
        for _ in range(45):
            self.tick(q, False)
            if name in t.collected:
                break
        if name not in t.collected or t.held:
            pos = t.data.xpos[fruit["body_id"]] - basket
            raise Miss(f"{name} did not settle in red basket (offset {np.round(pos*1000,1)} mm)")
        self.deposits.append({"mount_id": mount, "fruit": name, "sim_seconds": round(t.data.time, 3)})
        print(f"Confirmed {name} in red basket at {t.data.time:.1f}s", flush=True)

    def run(self, folder):
        if np.max(np.abs(self.t.data.qpos[self.t.qadr] - self.observation_pose)) > np.radians(.65):
            self.phase = "move to observation pose"
            self.joints(self.observation_pose)
        while True:
            self.phase = "observe"
            self.mount = ""
            rgb = self.t.observation()["observation.images.standing_cam"]
            centers = self.t.config["camera"].get("mount_centers_px")
            if centers:
                # The calibrated tree is farther left in the recorded camera.
                dots = np.asarray(list(centers.values()))
                lo = np.maximum(0, np.floor(dots.min(axis=0) - 50)).astype(int)
                hi = np.minimum([640, 480], np.ceil(dots.max(axis=0) + 50)).astype(int)
                detections = detect_apples(rgb, mount_centers=centers, canopy=(*lo, *hi))
            else:
                detections = detect_apples(rgb, mount_centers=REFERENCE_MOUNTS)
            self.scans.append({"sim_seconds": round(self.t.data.time, 3), "apples": detections})
            annotated_image(rgb, detections).save(folder / f"scan-{len(self.scans)}.png")
            self.frame_callback(self, force=True)
            print("Scan:", [item["mount_id"] for item in detections], flush=True)
            if not detections:
                if self.t.info()["is_success"] and self.t.held is None:
                    return
                raise Miss("No apple visible before all deposits were confirmed")
            done = {d["mount_id"] for d in self.deposits}
            target = next((a["mount_id"] for a in detections if a["mount_id"] in self.mounts and a["mount_id"] not in done), None)
            if target is None:
                raise Miss("No unambiguous remaining apple mount")
            self.pick(target)
            self.phase = "return to observation pose"
            self.joints(self.observation_pose)


def execute_harvest(twin, folder, layout, seed, frame_callback=lambda harvest, **kw: None):
    harvest = Harvest(twin, frame_callback)
    error = None
    try:
        harvest.run(folder)
    except Miss as exc:
        error = str(exc)
        rgb = twin.observation()["observation.images.standing_cam"]
        Image.fromarray(rgb).save(folder / "failure.png")
    report = {"success": error is None and twin.info()["is_success"], "error": error,
              "phase": harvest.phase, "mount": harvest.mount, "control": twin.config["control"]["mode"],
              "contact_angles_deg": harvest.contact_angles, "layout_seed": seed, "layout": layout, "scans": harvest.scans, "deposits": harvest.deposits,
              "max_distractor_motion_mm": round(1000*harvest.max_disturbance, 3), "final": twin.info()}
    report["initial_joints_deg"] = twin.config["initial_joints_deg"]
    if harvest.adapter:
        writes = harvest.writes
        times = [w["time_s"] for w in writes]
        steps = [np.max(np.abs(np.subtract(w["sent_deg"], w["measured_deg"]))) for w in writes]
        report["adapter"] = {"config": twin.config["control"], "joint_limits_deg": twin.limits.tolist(),
                             "joint_writes": len(writes),
                             "min_write_interval_s": float(min(np.diff(times))) if len(times) > 1 else None,
                             "max_step_from_measured_deg": float(max(steps, default=0)),
                             "max_tracking_error_deg": harvest.max_tracking_error}
        (folder / "joint-writes.jsonl").write_text("".join(json.dumps(w) + "\n" for w in writes))
    (folder / "result.json").write_text(json.dumps(report, indent=2))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--viewer", action="store_true", help="Display the live run in MuJoCo")
    parser.add_argument("--control", choices=("direct", "adapter"), default="adapter",
                        help="Use adapter to enforce the physical arm's policy command limits")
    parser.add_argument("--no-video", action="store_true", help="Save scans and metrics without rendering the replay")
    parser.add_argument("--start-joints", type=float, nargs=6, metavar="DEG",
                        help="Initial simulated encoder readings, in joint order")
    layouts = parser.add_mutually_exclusive_group()
    layouts.add_argument("--seed", type=int, help="Reproduce a shuffled fruit layout")
    layouts.add_argument("--reference", action="store_true", help="Use the original fruit layout")
    layouts.add_argument("--swap", action="store_true", help="Swap the upper apple and its neighboring pear")
    args = parser.parse_args()
    if args.no_video and args.viewer:
        parser.error("--no-video and --viewer cannot be combined")
    seed = args.seed
    if seed is None and not (args.reference or args.swap):
        seed = secrets.randbits(32)
    folder = OUTPUT / "harvests" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    folder.mkdir(parents=True)
    station, layout = harvest_station(seed, swap=args.swap, control=args.control)
    if args.start_joints is not None:
        station["initial_joints_deg"] = args.start_joints
    print(f"Layout seed {seed}: {layout}", flush=True)
    config = folder / "station.json"
    config.write_text(json.dumps(station, indent=2))
    print(folder, flush=True)
    with ExitStack() as stack:
        twin = MechArmTwin(config, output=folder / "model", seed=0)
        stack.callback(twin.close)
        if args.no_video and not args.viewer:
            report = execute_harvest(twin, folder, layout, seed)
            if not report["success"]:
                raise SystemExit(report["error"] or "Incomplete harvest")
            return
        camera = mujoco.MjvCamera()
        camera.lookat[:] = [-.025, -.060, .13]
        camera.distance, camera.azimuth, camera.elevation = .62, 103, -25
        renderer = stack.enter_context(mujoco.Renderer(twin.model, height=480, width=640))
        viewer = None
        if args.viewer:
            import mujoco.viewer as mjviewer
            viewer = stack.enter_context(mjviewer.launch_passive(twin.model, twin.data))
            viewer.cam.lookat[:] = camera.lookat
            viewer.cam.distance, viewer.cam.azimuth, viewer.cam.elevation = camera.distance, camera.azimuth, camera.elevation

        video = subprocess.Popen([
            "ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1280x480",
            "-r", "15", "-i", "pipe:0", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-preset", "veryfast", "-movflags", "+faststart", str(folder / "harvest.mp4"),
        ], stdin=subprocess.PIPE)
        font = ImageFont.load_default(size=17)

        def frame(harvest, *, force=False):
            status = f"{harvest.phase.capitalize()} {harvest.mount}".strip()
            if force:
                apples = harvest.scans[-1]["apples"]
                mounts = ", ".join(item["mount_id"] or "unknown" for item in apples)
                status = f"Detected {mounts}" if mounts else "No apples visible on tree"
            count = f"{len(twin.collected)} / 2 in red basket"
            if viewer:
                if not viewer.is_running():
                    raise Miss("Viewer closed")
                viewer.set_texts((mujoco.mjtFontScale.mjFONTSCALE_100, mujoco.mjtGridPos.mjGRID_BOTTOMLEFT,
                                  status, count))
                viewer.sync()
                time.sleep(1/30)
            stride = 12 if args.control == "adapter" else 2
            if twin.steps % stride and not force:
                return
            renderer.update_scene(twin.data, camera=camera)
            overview = renderer.render()
            rgb = twin.observation()["observation.images.standing_cam"]
            if force:
                rgb = np.asarray(annotated_image(rgb, harvest.scans[-1]["apples"]))
            picture = Image.fromarray(np.concatenate([rgb, overview], axis=1))
            draw = ImageDraw.Draw(picture)
            draw.rectangle((0,450,1280,480), fill="#10242f")
            draw.text((10,455), f"Standing camera   |   {status}", fill="white", font=font)
            playback = "6x replay" if args.control == "adapter" else "1x replay"
            draw.text((650,455), f"Digital twin   |   {count}   |   {twin.data.time:.1f} s   |   {playback}", fill="white", font=font)
            pixels = picture.tobytes()
            for _ in range(15 if force else 1):
                video.stdin.write(pixels)

        try:
            report = execute_harvest(twin, folder, layout, seed, frame)
        finally:
            video.stdin.close()
            encoding_status = video.wait()
        if encoding_status:
            raise SystemExit(f"Video encoding failed ({encoding_status})")
        if not report["success"]:
            raise SystemExit(report["error"] or "Incomplete harvest")
        print(f"Harvest complete in {twin.data.time:.1f} simulated seconds", flush=True)
        if viewer:
            print("Close the viewer when you are finished inspecting the basket.", flush=True)
            while viewer.is_running():
                viewer.sync()
                time.sleep(.1)


if __name__ == "__main__":
    main()
