"""Generate two-pick teacher routes with first and second basket slots for every mount."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import tempfile
import numpy as np
import mujoco
from PIL import Image
from export_demos import DATA, Harvest, MechArmTwin, harvest_station, CAM
from mecharm_twin.apple_detection import detect_apples, REFERENCE_MOUNTS
from mecharm_twin.suction_ik import Miss
from corrective_status import publish
from harvest import fruit_layout, unit

MOUNTS = list(REFERENCE_MOUNTS)

def training_cases():
    # Each mount occurs once in each ordinal position, with both apples in the same scene.
    cases=[]
    for i, first in enumerate(MOUNTS):
        second=MOUNTS[(i+3)%8]
        for identity in ("apple_1","apple_2"):
            for seed in range(1200,10000):
                layout=fruit_layout(seed)
                if layout[first]==identity and layout[second].startswith("apple"):
                    cases.append((seed,[first,second]))
                    break
    return cases


class Labels(Harvest):
    def basket_drop_xy(self, basket):
        return basket[:2]+(np.array([-.006,-.0155]) if self.deposits else np.array([.006,.0155]))

    def endpoint(self, goal, pump):
        t=self.t
        bias=np.degrees(np.clip(t.data.qfrc_bias[t.vadr]/t.model.actuator_gainprm[:,0],-.045,.045))
        if self.phase in ("contact","seal") and t.rim_geoms and t.held:
            # Include the observed pressing setpoint, which also supplies contact load.
            bias=t.targets_deg-(np.degrees(goal)-t.offsets)
        self.waypoints.append(dict(phase=self.phase,joint_deg=(np.degrees(goal)-t.offsets).tolist(),
                                   bias_deg=bias.tolist(),pump=int(pump)))

    def joints(self, goal, pump=False, seconds=.65):
        super().joints(goal,pump,seconds)
        actual=self.t.data.qpos[self.t.qadr] if self.phase=="contact" and self.t.rim_geoms and self.t.held else goal
        self.endpoint(actual,pump)

    def tick(self, goal, pump):
        super().tick(goal,pump)
        if self.phase in ("seal","release","settle") and self.waypoints[-1]["phase"] != self.phase:
            self.endpoint(goal,pump)


def generate(case):
    seed,order=case
    root=DATA/"demos/rim_feedback"/str(seed)
    root.mkdir(exist_ok=True,parents=True)
    station,layout=harvest_station(seed,control="adapter")
    cfg=root/"station.json"
    cfg.write_text(json.dumps(station,indent=2))
    with tempfile.TemporaryDirectory() as model:
        twin=MechArmTwin(cfg,output=model,seed=seed)
        try:
            h=Labels(twin,lambda *a,**k:None,basket_only_release=False)
            for slot,mount in enumerate(order):
                h.waypoints=[]
                rgb=twin.observation()[CAM]
                Image.fromarray(rgb).save(root/(mount+"-scan.png"))
                det=next(d for d in detect_apples(rgb,mount_centers=REFERENCE_MOUNTS) if d["mount_id"]==mount)
                h.pick(mount)
                h.phase="observe"
                h.joints(h.observation_pose)
                if twin.collected!={layout[m] for m in order[:slot+1]}:
                    raise Miss("Deposit lost during return")
                rec=dict(seed=seed,mount=mount,slot=slot,appearance=layout[mount],success=True,target_px=det["center_px"],waypoints=h.waypoints,
                         front=h.contact_angles[-1],seal=twin.seals[-1],settled=sorted(twin.collected),max_neighbor_motion_mm=1000*h.max_disturbance)
                (root/(mount+".json")).write_text(json.dumps(rec,indent=2))
                print(seed,mount,slot,"settled",flush=True)
        except Miss as err:
            t=twin
            f=next(f for f in t.fruits if f["name"]==layout[mount])
            tip=t.data.site_xpos[t.tip_id]
            axis=t.data.site_xmat[t.tip_id].reshape(3,3)@h.axis_local
            n=t.data.xmat[t.model.body("tree").id].reshape(3,3)[:,1]
            def angle(a,b):
                return np.degrees(np.arccos(np.clip(unit(a)@unit(b),-1,1)))
            print("Failure geometry",mount,err,"cup angle",angle(axis,n),"center angle",angle(t.data.xpos[f["body_id"]]-tip,n),flush=True)
            for i,c in enumerate(t.data.contact):
                if f["surface_id"] in (c.geom1,c.geom2) and (c.geom1 in t.contact_geoms or c.geom2 in t.contact_geoms):
                    w=np.zeros(6)
                    mujoco.mj_contactForce(t.model,t.data,i,w)
                    cn=c.frame[:3] if c.geom1 in t.contact_geoms else -c.frame[:3]
                    print("cup/fruit collision",c.dist*1000,"mm",w[0],"N; depth",1000*((tip-c.pos)@axis),"incidence",angle(axis,cn),"patch angle",angle(t.data.xpos[f["body_id"]]-c.pos,n),flush=True)
            Image.fromarray(t.observation()[CAM]).save(root/(mount+"-failure.jpg"))
            raise
        finally:
            twin.close()

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers",type=int,default=3)
    p.add_argument("--seeds",type=int,nargs="+")
    args=p.parse_args()
    publish("Collecting consecutive front picks in randomized training layouts. Every mount is demonstrated as both the first and second basket deposit.")
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        cases=[c for c in training_cases() if args.seeds is None or c[0] in args.seeds]
        jobs=[(c,pool.submit(generate,c)) for c in cases]
        failures=[]
        for c,job in jobs:
            try:
                job.result()
            except Exception as exc:
                failures.append((c[0],str(exc)))
        if failures:
            raise SystemExit(f"Unfinished teacher layouts: {failures}")
