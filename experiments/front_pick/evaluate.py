"""Paired, closed-loop twin benchmark. ACT commands the entire pick through release."""
import argparse
from collections import deque
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import cv2
import numpy as np
import torch

from policy import CAM, OUT, ROOT, STATE, FrontPickPolicy, REPLAN
sys.path.insert(0, str(ROOT / "simulation/mecharm"))
from harvest import Harvest, harvest_station
from harvest_batch import layout_key
from mecharm_twin import MechArmTwin
from mecharm_twin.apple_detection import REFERENCE_MOUNTS, detect_apples
from mecharm_twin.suction_ik import Miss, unit
from train import MILESTONES, TRAIN_SEEDS

# Four unseen mount pairs, with different complete fruit layouts for validation and final testing.
VALIDATION = (6, 13, 15, 141)
TEST = (41, 21, 27, 197, 50, 30, 28, 236)
DEADLINE = 190  # seconds per pick; longer than the scripted demonstrations


def degrees(a, normal):
    return float(np.degrees(np.arccos(np.clip(unit(a) @ normal, -1, 1))))


def travel_angle(history, tip, distance, normal):
    # Intersect the measured polyline with a sphere centered on the seal tip.
    inner = np.zeros(3)
    for position in reversed(history):
        outer = tip - position
        if np.linalg.norm(outer) >= distance:
            delta = outer - inner
            a, b = delta @ delta, inner @ delta
            u = (-b + np.sqrt(b*b + a*(distance**2 - inner @ inner))) / a
            return degrees(inner + u*delta, normal)
        inner = outer
    return None


def seal_angles(history, seal, normal):
    tip = np.asarray(seal["tip_at_seal_m"])
    return dict(approach_30mm=travel_angle(history, tip, .030, normal),
                approach_15mm=travel_angle(history, tip, .015, normal),
                centering=seal["contact"]["fruit_face_deg"], wrist=seal["contact"]["cup_deg"])


def arm_trial(policy, twin, layout, seed, folder, reverse, *, single_suction_on=False, selected_mount=None, single_native=False, on_step=None, full_harvest=False, camera_mount_input=False, qualify=False, register_image=None, owner_commands=None, basket_feedback=None):
    supervisor = Harvest(twin, lambda *args, **kw: None, basket_only_release=single_suction_on)
    normal = twin.data.xmat[twin.model.body("tree").id].reshape(3, 3)[:, 1]
    prior_deposits=set()
    fruits_by_name = {f["name"]: f for f in twin.fruits}
    basket_center=twin.data.xpos[twin.basket_ids[twin.target_basket["name"]]]
    def basket_positions():
        return {f["name"]:((twin.data.xpos[f["body_id"]]-basket_center)*1000).round(2).tolist()
                for f in twin.fruits if f.get("role")!="preload" and f["kind"]=="apple"}
    scans, targets, contacts, deposits = [], [], [], []
    minimums, max_drift, max_step, min_spacing, writes = [], 0., 0., None, 0
    traces, pump_ticks = [], 0
    pump_transitions, held_at_release = [], None
    in_range = True
    rearmed_ticks = 0
    single_native = single_native or (selected_mount is not None and not single_suction_on)
    single = single_suction_on or single_native
    settled_ticks = 0
    status = "incomplete"
    frame_stride = REPLAN*(10 if full_harvest and (on_step is None or qualify) else 2)
    writer = subprocess.Popen(["ffmpeg","-v","error","-f","rawvideo","-pixel_format","rgb24","-video_size",
                               "640x480","-framerate",("3" if frame_stride==90 else "8"),"-i","pipe:0","-c:v","libx264","-threads","1",
                               "-pix_fmt","yuv420p","-movflags","+faststart",str(folder/"rollout.mp4")], stdin=subprocess.PIPE)
    def frame(rgb, label):
        rgb = rgb.copy()
        cv2.rectangle(rgb,(0,452),(640,480),(15,26,38),-1)
        cv2.putText(rgb,f"{label}  |  {twin.data.time:.1f} s",(7,471),cv2.FONT_HERSHEY_SIMPLEX,.45,(245,245,245),1,cv2.LINE_AA)
        writer.stdin.write(rgb.tobytes())

    def policy_image(rgb):
        return rgb if register_image is None else register_image(rgb)

    try:
        for index in range(1 if single else 2):
            settled_ticks=0
            held_at_release=None
            release_tip = None
            withdrawal_mm = 0.
            observation = twin.observation()
            registered = policy_image(observation[CAM])
            candidates = [d for d in detect_apples(registered,mount_centers=REFERENCE_MOUNTS)
                          if d["mount_id"] is not None and d["mount_id"] not in targets]
            candidates.sort(key=lambda d: d["mount_id"], reverse=reverse)
            scans.append(candidates)
            if selected_mount is not None:
                candidates = [d for d in candidates if d["mount_id"] == selected_mount]
            if not candidates:
                raise Miss("no camera target")
            if single_native and selected_mount is None and len(candidates) != 1:
                raise Miss("ambiguous camera target")
            selected = candidates[0]
            mount = selected["mount_id"]
            targets.append(mount)
            target = layout[mount]  # evaluator only; the policy receives the detected pixel
            if target is None:
                raise Miss(f"camera selected empty mount {mount}")
            fruit = next(f for f in twin.fruits if f["name"] == target)
            if fruit["kind"] != "apple":
                raise Miss("camera selected a distractor")
            if single:
                supervisor.distractors = [(f,twin.data.xpos[f["body_id"]].copy()) for f in twin.fruits
                                          if f.get("role") != "preload" and f["name"] != target]
            pixel = selected["center_px"]
            camera_input = {"mount_id": mount} if camera_mount_input else {}
            frame(observation[CAM], "Selected " + mount)
            nearest = float("inf")
            if full_harvest and (single_native or qualify):
                history = deque()
            else:
                history = deque(maxlen=900 if full_harvest and twin.cup_geom is not None else 150)
            stationary = deque(maxlen=451)
            minimums.append(None)
            for tick in range((DEADLINE+80 if full_harvest else DEADLINE)*30):
                q = twin.joint_degrees
                stationary.append(q.copy())
                if tick % REPLAN == 0:
                    record_frame = tick % frame_stride == 0
                    images = record_frame or getattr(policy,"needs_camera_after_selection",True)
                    obs = observation if tick == 0 else twin.observation(images=images)
                    if owner_commands is None and getattr(policy,"spec",{}).get("require_seal_feedback"):
                        # Simulated vacuum switch. No fruit identity or pose passes to ACT.
                        policy.vacuum_confirmed=twin.held is not None
                    rgb = registered if tick == 0 else obs.get(CAM)
                    commands = (policy.chunk(rgb,obs[STATE],pixel,**camera_input) if owner_commands is None
                                else owner_commands(rgb, obs[STATE], selected))
                    traces.append([twin.data.time, index, *obs[STATE], *commands[0], *twin.data.site_xpos[twin.tip_id]])
                    if record_frame:
                        phase = policy.events[-1]["phase"] if getattr(policy, "events", []) else ""
                        pump_label = "ON" if twin.pump else "OFF"
                        frame(obs[CAM], f"ACT {mount}  {phase}  |  Suction {pump_label}" if single_suction_on else "ACT " + mount)
                history.append(twin.data.site_xpos[twin.tip_id].copy())
                previous_write, old_held = twin.last_command_time, twin.held
                previous_pump = twin.pump
                before_fruit = twin.data.xpos[fruit["body_id"]].copy() if single or full_harvest else None
                _, _, _, expired, info = twin.step(commands[tick % REPLAN], images=False)
                if basket_feedback is not None:
                    basket_feedback.observe(twin, old_held, previous_pump)
                if on_step is not None:
                    on_step()
                pump_ticks += int(twin.pump)
                if single_suction_on:
                    if tick == 0 or previous_pump != twin.pump:
                        pump_transitions.append({"on":bool(twin.pump),"time_s":round(twin.data.time,3)})
                        if [s["on"] for s in pump_transitions] != [True,False,True][:len(pump_transitions)]:
                            raise Miss("unexpected pump transition")
                        if not twin.pump:
                            offset = before_fruit-twin.data.xpos[twin.basket_ids[twin.target_basket["name"]]]
                            half = twin.target_basket["inner_half_size_m"]
                            held_at_release = {"fruit":old_held["name"] if old_held else None,
                                               "basket_offset_mm":(offset*1000).round(2).tolist()}
                            if not old_held or old_held["name"]!=target or np.any(np.abs(offset[:2])>half[:2]) or not 0<offset[2]<.045:
                                raise Miss("pump switched off outside selected apple's basket drop")
                    if len(pump_transitions)==3:
                        rearmed_ticks += 1
                        if info["held_fruit"] or target not in twin.collected:
                            raise Miss("apple unsettled after suction rearmed")
                if (single_native or full_harvest) and (tick == 0 or previous_pump != twin.pump):
                    pump_transitions.append({"on":bool(twin.pump),"time_s":round(twin.data.time,3)})
                    if old_held and not twin.pump:
                        release_tip = history[-1]
                        offset = before_fruit-twin.data.xpos[twin.basket_ids[twin.target_basket["name"]]]
                        held_at_release = {"fruit":old_held["name"],"basket_offset_mm":(offset*1000).round(2).tolist()}
                        if old_held["name"] != target or np.any(np.abs(offset[:2]) > twin.target_basket["inner_half_size_m"][:2]) or not 0 < offset[2] < .045:
                            raise Miss("released outside basket")
                if twin.last_command_time != previous_write:
                    max_step = max(max_step, float(np.max(np.abs(twin.targets_deg-q))))
                    if np.isfinite(previous_write):
                        spacing = twin.last_command_time - previous_write
                        min_spacing = spacing if min_spacing is None else min(min_spacing, spacing)
                    writes += 1
                    in_range &= bool(np.all((twin.limits[:, 0] <= twin.targets_deg)
                                            & (twin.targets_deg <= twin.limits[:, 1])))
                tip = twin.data.site_xpos[twin.tip_id].copy()
                if release_tip is not None and not twin.pump:
                    withdrawal_mm = max(withdrawal_mm, float(1000*np.linalg.norm(tip-release_tip)))
                face = twin.data.xpos[fruit["body_id"]]-tip
                nearest = min(nearest,float(np.linalg.norm(face)*1000))
                minimums[-1] = round(nearest,2)
                if twin.held is not None and old_held is None:
                    if twin.held["name"] != target:
                        raise Miss("attached to a non-target fruit")
                    anchor = next((p for p in reversed(history) if np.linalg.norm(tip-p) >= .015), None)
                    angles = {"mount":mount, "cup_axis":degrees(twin.data.site_xmat[twin.tip_id].reshape(3,3) @ supervisor.axis_local, normal),
                              "front_surface":degrees(face,normal), "approach_travel":degrees(tip-anchor,normal) if anchor is not None else None}
                    if full_harvest and (single_native or qualify) and twin.seals:
                        sealed = seal_angles(history, twin.seals[-1], normal)
                        angles.update(cup_axis=sealed["wrist"], front_surface=sealed["centering"],
                                      approach_travel=sealed["approach_15mm"], approach_30mm=sealed["approach_30mm"])
                    elif full_harvest and twin.cup_geom is not None:
                        anchor30=next((p for p in reversed(history) if np.linalg.norm(tip-p)>=.030),None)
                        angles["approach_30mm"]=degrees(tip-anchor30,normal) if anchor30 is not None else None
                    contacts.append(angles)
                    if full_harvest and twin.cup_geom is not None:
                        if any(angles[k] is None or angles[k]>twin.config["suction"]["front_angle_deg"]
                               for k in ("front_surface","approach_travel","approach_30mm")):
                            raise Miss(f"Approach outside straight-in corridor: {angles}")
                    if any(angles[k] is None or angles[k] > 30 for k in ("cup_axis","front_surface","approach_travel")):
                        raise Miss("attachment outside front cone or insufficient measured approach travel")
                for f, initial in supervisor.distractors:
                    drift = float(np.linalg.norm(twin.data.xpos[f["body_id"]]-initial)*1000)
                    max_drift = max(max_drift,drift)
                    if drift > 3 or f["name"] in twin.picked or not twin.data.eq_active[f["stem_id"]]:
                        raise Miss(f"disturbed {f['name']}")
                if info.get("failure") or expired:
                    raise Miss(info.get("failure","episode deadline"))
                release_complete = rearmed_ticks>=30 if single_suction_on else not twin.pump
                if single_suction_on and held_at_release is not None:
                    settled_ticks = settled_ticks + 1 if target in twin.collected and twin.held is None else 0
                if single_native or full_harvest:
                    settled_ticks = settled_ticks + 1 if not twin.pump and target in twin.collected and twin.held is None else 0
                    release_complete = settled_ticks >= 30 and held_at_release is not None
                if full_harvest:
                    if qualify and not single:
                        if any(not twin.in_target_basket(fruits_by_name[name]) for name in prior_deposits):
                            raise Miss("Previous apple left the basket")
                    elif not prior_deposits.issubset(twin.collected):
                        raise Miss("Previous apple left its settled basket position")
                    if not policy.finished(twin.joint_degrees):
                        release_complete=False
                    elif not release_complete:
                        raise Miss("Completed learned route without confirmed basket release")
                    elif qualify and withdrawal_mm < 20:
                        raise Miss("Cup withdrew less than 20 mm after release")
                if release_complete and target in twin.collected and twin.held is None:
                    prior_deposits.add(target)
                    deposits.append({"fruit":target,"mount":mount,"seconds":round(twin.data.time,3),
                                     "release":held_at_release,"settled_s":settled_ticks/30,"basket_positions_mm":basket_positions(),
                                     "withdrawal_mm":withdrawal_mm})
                    break
                if tick % 30 == 0 and len(stationary) == stationary.maxlen and np.ptp(stationary,axis=0).max() < .2:
                    raise Miss("stationary for 15 s")
            else:
                raise Miss("pick deadline")
            if index == 0 and not single and not full_harvest:
                supervisor.phase = "return to observation pose"
                supervisor.joints(supervisor.observation_pose)
        if single_native:
            passed = (len(contacts)==1 and len(deposits)==1 and twin.picked=={target}
                      and twin.collected=={target} and settled_ticks>=30)
        elif single_suction_on:
            passed = (len(contacts)==1 and len(deposits)==1 and twin.picked=={target}
                      and twin.collected=={target} and rearmed_ticks>=30 and twin.pump)
        else:
            passed = twin.info()["is_success"]
        if full_harvest:
            final_scan=detect_apples(policy_image(twin.observation()[CAM]),mount_centers=REFERENCE_MOUNTS)
            scans.append(final_scan)
            required_picks = 1 if single else 2
            passed = passed and not final_scan and len(contacts)==len(deposits)==required_picks and not twin.pump and twin.held is None
            if twin.cup_geom is not None:
                passed = passed and [s["fruit"] for s in twin.seals]==[d["fruit"] for d in deposits]
                passed = passed and all(s["min_force_n"]>0 and s["max_gap_mm"]<=0 and
                                        s["duration_s"]+1e-9>=twin.config["suction"]["seal_delay_s"] for s in twin.seals)
        if qualify and passed:
            if basket_feedback is not None and not basket_feedback.confirmed(prior_deposits, twin.data.time):
                raise Miss("Independent basket observations did not confirm every released apple")
            if any(twin.settle_times[d["fruit"]] < 1 for d in deposits):
                raise Miss("An apple was unsettled at the end of the harvest")
            if (not in_range or max_step > 2+1e-9 or min_spacing is None or min_spacing < .30-1e-9):
                raise Miss("Joint write outside adapter limits")
            if (len(twin.rim_geoms) != 16 or len(twin.seals) != required_picks
                or any(s["min_loaded_segments"] < 2 or s["min_contact_span_mm"] < 3 for s in twin.seals)):
                raise Miss("Seal did not meet the loaded-rim criteria")
            if any(c["cup_axis"] > 18 for c in contacts):
                raise Miss("Wrist tilt exceeded 18 degrees")
        status = "success" if passed else "apple left basket or final scan still detected an apple"
    except Miss as error:
        status = str(error)
    finally:
        frame(twin.observation()[CAM],status)
        writer.stdin.close()
        if writer.wait():
            raise RuntimeError("Rollout video encoding failed")
    final = twin.info()
    np.savez_compressed(folder/"policy-trace.npz", columns=["time_s","pick_index",*[f"measured_J{i}" for i in range(1,7)],
                        "pump_before",*[f"requested_J{i}" for i in range(1,7)],"pump_request","tip_x","tip_y","tip_z"],
                        queries=np.array(traces))
    return {"seed":seed,"status":status,"success":status=="success","layout":layout,"scans":scans,"selected_mounts":targets,
            "initial_joints_deg":twin.config["initial_joints_deg"],
            "contact_angles_deg":contacts,"deposits":deposits,"collected_at_end":final["collected"],"picked":final["picked"],
            "final_basket_positions_mm":basket_positions(),"seal_contacts":twin.seals,"nonapple_picks":[f for f in final["picked"] if not f.startswith("apple")],
            "max_distractor_motion_mm":round(max(max_drift,1000*supervisor.max_disturbance),3),
            "min_tip_to_selected_center_mm":minimums,"seconds":round(twin.data.time,3),
            "pump_on_seconds":round(pump_ticks/30,3),
            "pump_transitions":pump_transitions,"held_at_release":held_at_release,"rearmed_seconds":round(rearmed_ticks/30,3),"settled_seconds_after_release":settled_ticks/30,
            "policy_joint_writes":writes,"max_write_from_measured_deg":max_step,"min_write_interval_s":min_spacing}


def score(path):
    rows = [json.loads((path/str(s)/"result.json").read_text()) for s in VALIDATION]
    # Predeclared tie breakers: completed layouts, settled apples, lawful front attachments,
    # undisturbed layouts, then distance to the first target. Earlier step wins exact ties.
    fronts = sum(all(c[k] is not None and c[k]<=30 for k in ("cup_axis","front_surface","approach_travel"))
                 for r in rows for c in r["contact_angles_deg"])
    return (sum(r["success"] for r in rows), sum(len(r["collected_at_end"]) for r in rows), fronts,
            sum(r["max_distractor_motion_mm"]<=3 and not r["nonapple_picks"] for r in rows),
            -sum((r["min_tip_to_selected_center_mm"] or [1000])[0] for r in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode",choices=["real_only","mixed"],required=True)
    parser.add_argument("--split",choices=["validation","test"],required=True)
    parser.add_argument("--step",type=int,choices=MILESTONES)
    parser.add_argument("--device",default="mps")
    parser.add_argument("--shard",nargs=2,type=int,metavar=("INDEX","COUNT"),default=(0,1),
                        help="Evaluate a disjoint portion of the fixed suite, using a zero-based shard index")
    args = parser.parse_args()
    shard,count = args.shard
    if not 0 <= shard < count:
        parser.error("Choose a shard index between zero and COUNT minus one")
    torch.set_num_threads(2)
    all_seeds = TRAIN_SEEDS + VALIDATION + TEST
    if len({layout_key(harvest_station(s)[1]) for s in all_seeds}) != len(all_seeds):
        raise ValueError("Train/validation/test fruit-type layout overlap")
    root = OUT/"evaluation"
    if args.split=="validation":
        if args.step is None:
            parser.error("Provide the validation checkpoint")
        step, seeds = args.step, VALIDATION
    else:
        step = max(MILESTONES, key=lambda s:score(root/"validation"/args.mode/f"{s:05d}"))
        seeds = TEST
    out = root/args.split/args.mode/f"{step:05d}"
    out.mkdir(parents=True,exist_ok=True)
    assigned = [(i,seed) for i,seed in enumerate(seeds) if i % count == shard]
    if all((out/str(seed)/"result.json").exists() for _,seed in assigned):
        return
    policy = FrontPickPolicy(OUT/"policies"/args.mode/f"{step:05d}",args.device)
    for i,seed in assigned:
        dest = out/str(seed)
        if dest.exists():
            continue
        with tempfile.TemporaryDirectory(dir=out) as tmp, tempfile.TemporaryDirectory() as model:
            folder = Path(tmp)/"run"
            folder.mkdir()
            station,layout = harvest_station(seed,control="adapter")
            if args.split=="test" and i>=4:
                station["initial_joints_deg"] = [-72,61,-137,-78,51,3]
            cfg = folder/"station.json"
            cfg.write_text(json.dumps(station,indent=2))
            twin = MechArmTwin(cfg,output=model,seed=0)
            try:
                result = arm_trial(policy,twin,layout,seed,folder,reverse=bool((i%2) ^ (i//4)))
            finally:
                twin.close()
            result.update(mode=args.mode,step=step,split=args.split)
            (folder/"result.json").write_text(json.dumps(result,indent=2))
            folder.rename(dest)
        print(args.mode,step,seed,result["status"],len(result["deposits"]),result["min_tip_to_selected_center_mm"],flush=True)


if __name__ == "__main__":
    main()
