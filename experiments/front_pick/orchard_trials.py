"""Evaluate consecutive ACT picks on shuffled apple, pear and orange mounts."""
import argparse
from contextlib import ExitStack
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
import itertools
import json
from pathlib import Path
import secrets
import subprocess
import cv2
import tempfile
import time

import numpy as np
import torch

from corrective_status import publish
from evaluate import OUT, MechArmTwin, Miss, arm_trial, harvest_station, layout_key, TRAIN_SEEDS
from harvest import fruit_layout
from orchard_demos import MOUNTS, training_cases
from waypoint_act import WaypointACT


def suites(contact=False,rim=False):
    blocked={layout_key(fruit_layout(s)) for s in [*TRAIN_SEEDS,*(s for s,_ in training_cases())]}
    paired=list(itertools.combinations(MOUNTS,2))
    dev=paired[0],("M3","M4"),("M5","M6"),("M7","M8")
    result={}
    if contact:
        old,_=suites(False)
        blocked.update(layout_key(fruit_layout(s)) for cases in old.values() for s,_ in cases)
    if rim:
        earlier,_=suites(True,False)
        blocked.update(layout_key(fruit_layout(s)) for s,_ in earlier["heldout"])
    for split,start,required in (("development",6000 if contact else 2000,dev),("heldout",10000 if rim else (8000 if contact else 4000),paired)):
        missing=set(required)
        rows=[]
        for seed in range(start,start+20000):
            layout=fruit_layout(seed)
            pair=tuple(k for k,v in layout.items() if v.startswith("apple"))
            if pair not in missing or layout_key(layout) in blocked:
                continue
            blocked.add(layout_key(layout))
            missing.remove(pair)
            i,j=[MOUNTS.index(m) for m in pair]
            reverse=(j-i)>4 or ((j-i)==4 and i%2==1)
            rows.append((seed,reverse))
            if not missing:
                break
        if missing:
            raise ValueError(f"Missing pairs {missing}")
        result[split]=rows
    return result,blocked


class ContactFootage:
    """Two independent inspection cameras follow the fruit, both driven by live physics."""
    def __init__(self,twin,folder):
        import mujoco
        self.t=twin
        self.renderer=mujoco.Renderer(twin.model,height=320,width=420)
        self.writer=subprocess.Popen(["ffmpeg","-v","error","-f","rawvideo","-pix_fmt","rgb24","-s","840x320","-r","8","-i","pipe:0","-c:v","libx264","-threads","1","-pix_fmt","yuv420p","-movflags","+faststart",str(folder/"cup-contact.mp4")],stdin=subprocess.PIPE)
        self.camera=mujoco.MjvCamera()
        self.seals=0

    def close(self):
        if self.writer.stdin.closed:
            return
        self.writer.stdin.close()
        status=self.writer.wait()
        self.renderer.close()
        if status:
            raise RuntimeError("Contact footage encoding failed")

    def frame(self,policy,layout):
        from waypoint_act import REFERENCE_MOUNTS,mount_input
        mount=list(REFERENCE_MOUNTS)[int(mount_input(policy.target).argmax())]
        self.capture(policy.events[-1]["phase"], mount, layout)

    def capture(self, phase, mount, layout):
        t=self.t
        new=len(t.seals)>self.seals
        if not new and (t.steps%6 or phase not in {"align","contact","seal","retreat"}):
            return
        fruit=next(f for f in t.fruits if f["name"]==layout[mount])
        normal=t.data.xmat[t.model.body("tree").id].reshape(3,3)[:,1]
        az=np.degrees(np.arctan2(normal[1],normal[0]))
        self.camera.lookat[:]=t.data.xpos[fruit["body_id"]]
        self.camera.distance,self.camera.elevation=.145,-14
        images=[]
        for delta,title in ((0,"Tree front"),(65,"Oblique profile")):
            self.camera.elevation=np.degrees(np.arcsin(normal[2])) if not delta else -14
            self.camera.azimuth=az+delta
            self.renderer.update_scene(t.data,camera=self.camera)
            if new:
                import mujoco
                scene=self.renderer.scene
                marker=scene.geoms[scene.ngeom]
                mujoco.mjv_initGeom(marker,mujoco.mjtGeom.mjGEOM_SPHERE,np.full(3,.0009),
                                    np.array(t.seals[-1]["contact"]["position_m"]),np.eye(3).ravel(),
                                    np.array([.05,1.,.55,1.],dtype=np.float32))
                scene.ngeom+=1
            image=self.renderer.render().copy()
            cv2.rectangle(image,(0,0),(420,28),(22,28,30),-1)
            cv2.putText(image,title+"   "+mount+"   "+phase,(6,19),cv2.FONT_HERSHEY_SIMPLEX,.5,(245,245,245),1,cv2.LINE_AA)
            if new:
                seal=t.seals[-1]
                cv2.rectangle(image,(0,288),(420,320),(13,58,43),-1)
                label=f"Rim contact {seal['duration_s']*1000:.0f} ms   {seal['min_force_n']:.2f} N   {seal.get('min_loaded_segments',1)} segments"
                cv2.putText(image,label,(6,310),cv2.FONT_HERSHEY_SIMPLEX,.52,(250,250,250),1,cv2.LINE_AA)
            images.append(image)
        buf=np.hstack(images).tobytes()
        for _ in range(12 if new else 1):
            self.writer.stdin.write(buf)
        self.seals=len(t.seals)


def trial(params):
    name,split,seed,reverse,live,speed=params
    torch.set_num_threads(1)
    run=OUT/"evaluation/orchard"/name/split
    run.mkdir(parents=True,exist_ok=True)
    tag=f"s{seed}"
    dest=run/tag
    if (dest/"result.json").is_file() and not live:
        return json.loads((dest/"result.json").read_text())
    if live:
        dest=run/(tag+"-"+datetime.now().strftime("%H%M%S"))
    with tempfile.TemporaryDirectory(dir=run) as tmp, tempfile.TemporaryDirectory() as model, ExitStack() as stack:
        folder=Path(tmp)/"trial"
        folder.mkdir()
        station,layout=harvest_station(seed,control="adapter")
        rng=np.random.default_rng(seed)
        station["initial_joints_deg"]=(np.array(station["initial_joints_deg"])+rng.uniform(-4,4,6)).tolist()
        cfg=folder/"station.json"
        cfg.write_text(json.dumps(station,indent=2))
        policy=WaypointACT(OUT/"policies"/name,learned_pump=True)
        twin=MechArmTwin(cfg,output=model,seed=seed)
        stack.callback(twin.close)
        callback=None
        if live:
            import mujoco
            import mujoco.viewer
            view=stack.enter_context(mujoco.viewer.launch_passive(twin.model,twin.data,show_left_ui=False,show_right_ui=False))
            view.cam.lookat[:]=[-.025,-.060,.13]
            view.cam.distance,view.cam.azimuth,view.cam.elevation=.62,103,-25
            def display(label):
                view.set_texts((mujoco.mjtFontScale.mjFONTSCALE_100,mujoco.mjtGridPos.mjGRID_BOTTOMLEFT,
                                "ACT   |   Apple harvest",label))
                view.sync()
            display("Scanning the tree")
            print("Live MuJoCo viewer open",seed,flush=True)
            time.sleep(3)
            contact_video=ContactFootage(twin,folder)
            stack.callback(contact_video.close)
            start=time.monotonic()
            last=-1
            def callback():
                nonlocal last
                contact_video.frame(policy,layout)
                if not view.is_running():
                    raise Miss("Viewer closed")
                if twin.data.time-last >= .065:
                    phase=policy.events[-1]["phase"]
                    if phase in ("align","contact","seal","retreat"):
                        view.cam.lookat[:]=twin.data.site_xpos[twin.tip_id]
                        view.cam.distance,view.cam.azimuth,view.cam.elevation=.19,115,-17
                    else:
                        view.cam.lookat[:]=[-.025,-.060,.13]
                        view.cam.distance,view.cam.azimuth,view.cam.elevation=.62,103,-25
                    label=f"Pick {policy.pick_count}/2    {phase}   |   {len(twin.collected)} in basket"
                    if twin.seals and twin.data.time-twin.seals[-1]["time_s"]<3.:
                        label+=f"    |   Cup contact {twin.seals[-1]['min_force_n']:.2f} N"
                    display(label)
                    last=twin.data.time
                time.sleep(max(0,start+twin.data.time/speed-time.monotonic()))
        r=arm_trial(policy,twin,layout,seed,folder,reverse,full_harvest=True,on_step=callback)
        r.update(checkpoint=policy.spec["sha256"],mode=name,split=split,phases=policy.events,reverse=reverse)
        if live:
            contact_video.close()
        (folder/"result.json").write_text(json.dumps(r,indent=2))
        folder.rename(dest)
        rec=dict(run=name,split=split,seed=seed,mount=", ".join(r["selected_mounts"]),status=r["status"],success=r["success"],
                 deposits=len(r["deposits"]),settled=r["collected_at_end"],front=r["contact_angles_deg"],drift=r["max_distractor_motion_mm"],
                 video="/media/"+str((dest/"rollout.mp4").relative_to(OUT)))
        if live:
            rec["contact_video"]="/media/"+str((dest/"cup-contact.mp4").relative_to(OUT))
        rec["seal_contacts"]=[{k:v for k,v in s.items() if k!="load_trace"} for s in r.get("seal_contacts",[])]
        publish(group="orchard_trials",key=f"{name}-{split}-{dest.name}",record=rec)
        print(split,seed,r["status"],r["selected_mounts"],r["collected_at_end"],flush=True)
        if live and view.is_running():
            display("Both apples settled" if r["success"] else r["status"])
            time.sleep(6)
    return r


def summarize(name, split, rows):
    pairs={tuple(sorted(r["selected_mounts"])) for r in rows if r["success"]}
    contacts=[c for r in rows for c in r["contact_angles_deg"]]
    report=dict(checkpoint=name,sha256=rows[0]["checkpoint"],split=split,layouts=len(rows),
                complete_harvests=sum(r["success"] for r in rows),successful_pairs=sorted(pairs),
                settled_apples_at_end=sum(len(r["collected_at_end"]) for r in rows),
                nonapple_picks=sum(len(r["nonapple_picks"]) for r in rows),
                max_neighbor_motion_mm=max(r["max_distractor_motion_mm"] for r in rows),
                max_front_angles_deg={k:max((c[k] for c in contacts if c[k] is not None),default=None)
                                      for k in ("cup_axis","front_surface","approach_travel")},
                max_joint_write_deg=max(r["max_write_from_measured_deg"] for r in rows),
                min_write_interval_s=min((r["min_write_interval_s"] for r in rows
                                          if r["min_write_interval_s"] is not None),default=None),
                seeds=[r["seed"] for r in rows])
    seals=[s for r in rows for s in r.get("seal_contacts",[])]
    if seals:
        report.update(measured_seals=len(seals),minimum_seal_force_n=min(s["min_force_n"] for s in seals),
                      minimum_continuous_contact_ms=1000*min(s["duration_s"] for s in seals),
                      min_loaded_segments=min(s.get("min_loaded_segments",1) for s in seals),
                      min_contact_span_mm=min(s.get("min_contact_span_mm",0.) for s in seals),
                      max_cup_surface_gap_mm=max(s["max_gap_mm"] for s in seals),
                      max_30mm_travel_deg=max(c["approach_30mm"] for c in contacts),
                      max_contact_patch_to_panel_deg=max(s["max_patch_to_panel_deg"] for s in seals))
    dest=OUT/"evaluation/orchard"/name/split/"summary.json"
    dest.write_text(json.dumps(report,indent=2))
    publish(group="orchard_summaries",key=f"{name}-{split}",record=report)
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--name",required=True)
    p.add_argument("--split",choices=("development","heldout","live"),required=True)
    p.add_argument("--workers",type=int,default=3)
    p.add_argument("--speed",type=float,default=2)
    p.add_argument("--include-mount",choices=MOUNTS,help="Require an apple on this mount in a fresh live layout")
    a=p.parse_args()
    spec=json.loads((OUT/"policies"/a.name/"waypoints.json").read_text())
    groups,blocked=suites("seal_model" in spec,spec.get("require_seal_feedback",False))
    if a.split=="live":
        seed=secrets.randbits(32)
        while layout_key(fruit_layout(seed)) in blocked or (a.include_mount and not fruit_layout(seed)[a.include_mount].startswith("apple")):
            seed=secrets.randbits(32)
        result=trial((a.name,"live",seed,bool(seed%2),True,a.speed))
        raise SystemExit(0 if result["success"] else 1)
    cases=[(a.name,a.split,s,rev,False,1.) for s,rev in groups[a.split]]
    with ProcessPoolExecutor(max_workers=a.workers) as pool:
        rows=list(pool.map(trial,cases))
    summarize(a.name,a.split,rows)
    print(sum(r["success"] for r in rows),"/",len(rows),"complete",flush=True)
