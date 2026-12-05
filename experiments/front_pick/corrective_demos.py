"""Record teacher interventions on the original learner's live trajectory with suction on until the basket drop."""
import argparse
from collections import deque
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image
import torch

from corrective_status import publish
from policy import CAM, STATE, OUT, ROOT, REPLAN, FrontPickPolicy
sys.path.insert(0, str(ROOT/"simulation/mecharm"))
from harvest import Harvest, harvest_station, harvest_suction
from mecharm_twin import MechArmTwin
from mecharm_twin.apple_detection import detect_apples, REFERENCE_MOUNTS
from mecharm_twin.suction_ik import Miss, unit

SEEDS = (14, 60, 5, 7)


class Intervention(Harvest):
    def __init__(self, twin, folder, layout, policy):
        super().__init__(twin, lambda *args, **kw: None)
        self.folder, self.layout = folder, layout
        self.policy = policy
        self.pairs = []
        self.last_pair_time = -10.
        self.rows, self.labels, self.waypoints, self.angles = [], [], [], []
        self.history = deque(maxlen=150)
        self.in_motion = False
        self.target = None
        self.normal = unit(np.array(twin.config["tree"]["axes_xy"]).reshape(2, 3)[1])
        self.video = subprocess.Popen(["ffmpeg","-v","error","-f","rawvideo","-pix_fmt","rgb24","-s","640x480",
                         "-r","5","-i","pipe:0","-c:v","libx264","-threads","1","-preset","veryfast",
                         "-pix_fmt","yuv420p","-movflags","+faststart",str(folder/"handover.mp4")], stdin=subprocess.PIPE)

    def label(self, goal, on):
        bias = np.degrees(np.clip(self.t.data.qfrc_bias[self.t.vadr]/self.t.model.actuator_gainprm[:,0],-.045,.045))
        self.waypoints.append(dict(phase=self.phase, joint_deg=(np.degrees(goal)-self.t.offsets).tolist(),
                                   bias_deg=bias.tolist(), pump=int(on)))

    def step_record(self, request):
        t = self.t
        before = t.observation(images=len(self.rows)%6 == 0)
        if CAM in before:
            self.video.stdin.write(before[CAM].tobytes())
        xyz = t.data.site_xpos[t.tip_id].copy()
        self.history.append(xyz)
        old, when = t.held, t.data.time
        _, _, _, expired, info = t.step(request, images=False)
        self.rows.append([when, *before[STATE], *request, *t.targets_deg, int(t.pump), *xyz])
        self.labels.append(self.phase)
        if old is None and t.held is not None:
            tip = t.data.site_xpos[t.tip_id]
            anchor = next((p for p in reversed(self.history) if np.linalg.norm(tip-p)>=.015), None)
            face = t.data.xpos[t.held["body_id"]]-tip
            def angle(v):
                return float(np.degrees(np.arccos(np.clip(unit(v)@self.normal,-1,1))))
            hit = dict(cup_axis=angle(t.data.site_xmat[t.tip_id].reshape(3,3)@self.axis_local),
                       front_surface=angle(face), approach_travel=angle(tip-anchor) if anchor is not None else None)
            self.angles.append(hit)
            if t.held["name"]!=self.target or any(v is None or v>30 for v in hit.values()):
                raise Miss(f"Invalid attachment at {self.phase}: {hit}")
        for f, initial in self.distractors:
            drift = np.linalg.norm(t.data.xpos[f["body_id"]]-initial)
            self.max_disturbance = max(self.max_disturbance, drift)
            if drift>.003 or f["name"] in t.picked or not t.data.eq_active[f["stem_id"]]:
                raise Miss("Disturbed "+f["name"])
        if expired or info.get("failure"):
            raise Miss(info.get("failure","deadline"))

    def joints(self, goal, pump=False, seconds=.65):
        self.in_motion = True
        try:
            super().joints(goal,pump,seconds)
        finally:
            self.in_motion = False
        self.label(goal, harvest_suction(self.phase))

    def tick(self, goal, pump):
        t = self.t
        bias = np.clip(t.data.qfrc_bias[t.vadr]/t.model.actuator_gainprm[:,0],-.045,.045)
        pump = harvest_suction(self.phase)
        request = np.r_[np.degrees(goal+bias)-t.offsets, float(pump)]
        # Evaluate both requests through the actual adapter, without advancing physics.
        due = t.data.time - t.last_command_time >= .3 - 1e-9
        if due and (t.data.time - self.last_pair_time >= 4 or not self.pairs or self.pairs[-1]["phase"] != self.phase):
            obs = t.observation()
            act = self.policy.chunk(obs[CAM], obs[STATE], self.pixel)[0]
            prev = (t.targets_deg.copy(), t.last_command_time, t.pump, t.last_requested.copy(), t.data.ctrl.copy())
            accepted = t.command(act)
            t.targets_deg, t.last_command_time, t.pump, t.last_requested, t.data.ctrl[:] = prev
            self.last_pair_time = t.data.time
            self.pairs.append(dict(time=t.data.time, phase=self.phase, measured=obs[STATE].tolist(),
                                   act_request=act.tolist(), act_accepted=accepted.tolist(),
                                   teacher_request=request.tolist()))
            self.step_record(request)
            self.pairs[-1]["teacher_accepted"] = [*t.targets_deg, float(t.pump)]
        else:
            self.step_record(request)
        if not self.in_motion and self.phase in ("seal","release","settle") and self.waypoints[-1]["phase"] != self.phase:
            self.label(goal,pump)


def generate(seed, mount, policy, horizon):
    root = OUT/"demos/corrective"
    root.mkdir(exist_ok=True,parents=True)
    tag = f"s{seed}-{mount}-t{horizon}"
    dest = root/tag
    if (dest/"result.json").exists():
        return
    station,layout = harvest_station(seed,control="adapter")
    if station["camera"]["image_profile"]!="recorded_webcam":
        raise ValueError("Expected the filtered challenge webcam")
    with tempfile.TemporaryDirectory(dir=root) as tmp, tempfile.TemporaryDirectory() as model:
        folder=Path(tmp)/"run"
        folder.mkdir()
        cfg=folder/"station.json"
        cfg.write_text(json.dumps(station,indent=2))
        t=MechArmTwin(cfg,output=model,seed=0)
        h=Intervention(t,folder,layout,policy)
        h.target=layout[mount]
        result=dict(seed=seed,mount=mount,handover_s=horizon,success=False)
        try:
            obs=t.observation()
            candidates=detect_apples(obs[CAM],mount_centers=REFERENCE_MOUNTS)
            target=next((d for d in candidates if d["mount_id"]==mount),None)
            if target is None:
                raise Miss(f"Target {mount} absent from webcam scan")
            result["target_px"]=h.pixel=target["center_px"]
            h.phase="previous ACT"
            for tick in range(horizon*30):
                if tick%REPLAN==0:
                    obs=t.observation()
                    cmds=policy.chunk(obs[CAM],obs[STATE],target["center_px"])
                h.step_record(np.r_[cmds[tick%REPLAN,:6],1.])
            if t.picked:
                raise Miss("Old learner already picked before handover")
            Image.fromarray(t.observation()[CAM]).save(folder/"handover.jpg")
            fruit=next(f for f in t.fruits if f["name"]==h.target)
            result.update(handover_joint_deg=t.joint_degrees.tolist(),
                          handover_distance_mm=float(np.linalg.norm(t.data.site_xpos[t.tip_id]-t.data.xpos[fruit["body_id"]])*1000))
            h.pick(mount)
            if len(h.angles)!=1 or t.picked!={h.target} or t.collected!={h.target} or not t.pump or t.held:
                raise Miss("Deposit, release clearance or pump rearm unconfirmed")
            result.update(success=True,status="settled",contact=h.angles[0])
        except Miss as error:
            result["status"]=str(error)
        finally:
            h.video.stdin.close()
            if h.video.wait():
                raise RuntimeError("Handover video encode failed")
            t.close()
        (folder/"same_pose.json").write_text(json.dumps(h.pairs,indent=2))
        result.update(waypoints=h.waypoints,frames=len(h.rows),max_distractor_motion_mm=h.max_disturbance*1000)
        np.savez_compressed(folder/"trajectory.npz",samples=np.array(h.rows,dtype="f4"),phase=h.labels,
                            columns=["time_s",*[f"measured_J{i}" for i in range(1,7)],"measured_pump",
                                     *[f"request_J{i}" for i in range(1,7)],"request_pump",
                                     *[f"accepted_J{i}" for i in range(1,7)],"accepted_pump","tip_x","tip_y","tip_z"])
        (folder/"result.json").write_text(json.dumps(result,indent=2))
        # Another collector can finish the same deterministic seed during this run.
        try:
            folder.rename(dest)
        except OSError:
            if (dest/"result.json").is_file():
                return
            raise
        publish(group="demos",key="always-on-"+tag,record={k:result[k] for k in ("seed","mount","success","status","frames")})
        print(tag,result["status"],flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seeds",type=int,nargs="+",default=SEEDS)
    p.add_argument("--handover",type=int,default=30)
    p.add_argument("--mount",default=None)
    p.add_argument("--device",default="mps")
    args=p.parse_args()
    torch.set_num_threads(2)
    old=FrontPickPolicy(OUT/"policies/mixed/05000",args.device)
    for seed in args.seeds:
        for mount,name in harvest_station(seed)[1].items():
            if name.startswith("apple") and (args.mount is None or mount==args.mount):
                generate(seed,mount,old,args.handover)
