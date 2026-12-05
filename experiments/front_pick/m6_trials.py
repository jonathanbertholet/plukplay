"""Frozen one-mount ACT trials with basket-only release and unseen layouts."""
import argparse
import json
from pathlib import Path
import tempfile

import numpy as np
import torch

from corrective_status import publish
from evaluate import MechArmTwin, OUT, arm_trial, harvest_station
from waypoint_act import WaypointACT

SUITES = {"development":[900], "heldout":[910,911,914,918,924]}


def run(name, split, seeds, repeat=1, learned_pump=False):
    if repeat < 1:
        raise ValueError("Repeat must be positive")
    label = split if repeat == 1 else f"{split}-repeat-{repeat}"
    root = OUT/"evaluation"/("m6" if learned_pump else "m6-suction-on")/name/label
    root.mkdir(exist_ok=True, parents=True)
    for seed in seeds:
        if seed not in SUITES[split]:
            raise ValueError("Seed belongs to a different suite")
        dest = root/str(seed)
        if dest.exists():
            continue
        station, layout = harvest_station(seed, control="adapter")
        rng = np.random.default_rng(seed)
        station["initial_joints_deg"] = (np.array(station["initial_joints_deg"])+rng.uniform(-4,4,6)).tolist()
        with tempfile.TemporaryDirectory(dir=root) as tmp, tempfile.TemporaryDirectory() as model:
            folder = Path(tmp)/"trial"
            folder.mkdir()
            cfg = folder/"station.json"
            cfg.write_text(json.dumps(station,indent=2))
            twin = MechArmTwin(cfg,output=model,seed=seed)
            policy = WaypointACT(OUT/"policies"/name, learned_pump=learned_pump)
            try:
                result = arm_trial(policy,twin,layout,seed,folder,False,selected_mount="M6",single_suction_on=not learned_pump)
            finally:
                twin.close()
            result.update(mode=name,split=split,repeat=repeat,phases=policy.events,checkpoint=policy.spec["sha256"])
            (folder/"result.json").write_text(json.dumps(result,indent=2))
            folder.rename(dest)
        mode = "learned-pump" if learned_pump else "always-on"
        publish(group="trials",key=f"{mode}-{name}-{label}-{seed}",record=dict(run=name+" · "+mode,pump_mode=mode,seed=seed,mount="M6",
                status=result["status"],success=result["success"],split=label,deposits=len(result["deposits"]),transitions=result["pump_transitions"],
                video="/media/"+str((dest/"rollout.mp4").relative_to(OUT))))
        print(seed,result["status"],result["contact_angles_deg"],result["held_at_release"],flush=True)


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--name",required=True)
    p.add_argument("--split",choices=SUITES,required=True)
    p.add_argument("--seeds",type=int,nargs="+")
    p.add_argument("--repeat",type=int,default=1,help="Store a fresh execution of the same suite separately")
    p.add_argument("--learned-pump",action="store_true",help="Pass the native checkpoint pump predictions through")
    args=p.parse_args()
    torch.set_num_threads(2)
    run(args.name,args.split,args.seeds or SUITES[args.split],args.repeat,args.learned_pump)
