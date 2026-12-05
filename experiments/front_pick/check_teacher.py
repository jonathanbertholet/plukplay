"""Positive control for the paired benchmark: score exact teacher actions through the same evaluator."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import tempfile

import numpy as np

from evaluate import CAM, OUT, TEST, Harvest, MechArmTwin, REFERENCE_MOUNTS, REPLAN, arm_trial, detect_apples, harvest_station


class Deposited(Exception):
    pass


class TraceHarvest(Harvest):
    def __init__(self,twin):
        super().__init__(twin,lambda *args,**kwargs:None,basket_only_release=False)
        self.trace = []
        self.active_fruit = None

    def tick(self,goal,pump):
        super().tick(goal,pump)
        self.trace.append([*self.t.targets_deg,float(self.t.pump)])
        if self.active_fruit in self.t.collected and self.t.held is None and not self.t.pump:
            raise Deposited


class Playback:
    def __init__(self, chunks):
        self.chunks = chunks
        self.last = None
        self.index = 0

    def chunk(self,rgb,state,target_px):
        target = tuple(target_px)
        if target != self.last:
            self.index,self.last = 0,target
        seq = self.chunks[target]
        ix = np.minimum(self.index+np.arange(REPLAN),len(seq)-1)
        self.index += REPLAN
        return seq[ix]


def run(i):
    seed = TEST[i]
    out = OUT/"expert-control"
    out.mkdir(exist_ok=True)
    dest = out/str(seed)
    if dest.exists():
        return json.loads((dest/"result.json").read_text())
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        folder = Path(tmp)/"trial"
        folder.mkdir()
        station,layout = harvest_station(seed,control="adapter")
        if i>=4:
            station["initial_joints_deg"] = [-72,61,-137,-78,51,3]
        reverse=bool((i%2)^(i//4))
        cfg=folder/"station.json"
        cfg.write_text(json.dumps(station,indent=2))
        chunks={}
        with tempfile.TemporaryDirectory() as model:
            twin=MechArmTwin(cfg,output=model,seed=0)
            try:
                teacher=TraceHarvest(twin)
                for k in range(2):
                    obs=twin.observation()
                    det=sorted((d for d in detect_apples(obs[CAM],mount_centers=REFERENCE_MOUNTS) if d["mount_id"]),
                               key=lambda d:d["mount_id"],reverse=reverse)[0]
                    teacher.trace=[]
                    mount=det["mount_id"]
                    teacher.active_fruit=layout[mount]
                    try:
                        teacher.pick(mount)
                    except Deposited:
                        teacher.deposits.append({"mount_id":mount,"fruit":teacher.active_fruit})
                    teacher.active_fruit=None
                    chunks[tuple(det["center_px"])]=np.array(teacher.trace)
                    if k==0:
                        teacher.phase="return to observation pose"
                        teacher.joints(teacher.observation_pose)
            finally:
                twin.close()
        with tempfile.TemporaryDirectory() as model:
            twin=MechArmTwin(cfg,output=model,seed=0)
            try:
                result=arm_trial(Playback(chunks),twin,layout,seed,folder,reverse)
            finally:
                twin.close()
        (folder/"result.json").write_text(json.dumps(result,indent=2))
        folder.rename(dest)
        print("Teacher control",seed,result["status"],len(result["deposits"]),flush=True)
        return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers",type=int,default=3)
    args=parser.parse_args()
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        rows=list(pool.map(run,range(len(TEST))))
    print(sum(r["success"] for r in rows),"complete out of",len(rows),flush=True)
