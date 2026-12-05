"""Independent first-apple trials with pump-on approach and audited basket release."""
import argparse
import json
from pathlib import Path
import tempfile
import torch
from evaluate import OUT, TEST, VALIDATION, TRAIN_SEEDS, MechArmTwin, arm_trial, harvest_station, layout_key
from corrective_status import publish
from waypoint_act import WaypointACT

# Fixed before fitting. Select targets by ascending or descending camera mount ID.
# Each suite covers all eight mounts in order. Alternate nominal and perturbed starts.
SUITES={"development":[(501,False),(502,False),(522,False),(504,True),(508,False),(511,True),(514,False),(512,True)],
        "heldout":[(702,False),(717,False),(706,False),(703,False),(701,False),(707,False),(705,True),(704,True)]}


def run(name,split,indices,controller):
    torch.set_num_threads(2)
    legacy=controller.startswith("old")
    if legacy:
        from policy import FrontPickPolicy
        old=FrontPickPolicy(OUT/"policies/mixed/05000","mps")
        class OldApproach:
            def chunk(self,rgb,state,pixel):
                commands=old.chunk(rgb,state,pixel)
                if controller=="old-pump-on":
                    commands[:,6]=1
                return commands
        policy_factory=OldApproach
    else:
        policy_factory=lambda:WaypointACT(OUT/"policies"/name)
    label = split+"-native-pump" if controller=="old" else split
    root=OUT/"evaluation/corrective"/name/label
    root.mkdir(exist_ok=True,parents=True)
    seeds=list(TRAIN_SEEDS+TEST+VALIDATION)+[s for suite in SUITES.values() for s,_ in suite]
    if len(set(layout_key(harvest_station(s)[1]) for s in seeds))!=len(seeds):
        raise ValueError("Layout overlap between experiments")
    for idx in indices:
        seed,reverse=SUITES[split][idx]
        dest=root/f"s{seed}"
        if (dest/"result.json").exists():
            continue
        with tempfile.TemporaryDirectory(dir=root) as tmp,tempfile.TemporaryDirectory() as model:
            folder=Path(tmp)/"trial"
            folder.mkdir()
            station,layout=harvest_station(seed,control="adapter")
            if idx%2:
                station["initial_joints_deg"]=[-72,61,-137,-78,51,3]
            cfg=folder/"station.json"
            cfg.write_text(json.dumps(station,indent=2))
            t=MechArmTwin(cfg,output=model,seed=0)
            policy=policy_factory()
            try:
                result=arm_trial(policy,t,layout,seed,folder,reverse,
                                 single_native=controller=="old",single_suction_on=controller!="old")
            finally:
                t.close()
            result.update(mode=name,split=split,phases=getattr(policy,"events",[]),
                          pump_mode="learned" if controller=="old" else ("forced_on_approach" if legacy else "basket_only_release"),
                          checkpoint=policy.spec["sha256"] if not legacy else "mixed/05000")
            (folder/"result.json").write_text(json.dumps(result,indent=2))
            folder.rename(dest)
        key=f"{name}-{split}-{seed}"
        publish(group="trials" if not legacy else ("pump_controls" if controller=="old-pump-on" else "native_pump_controls"),key=key,
                record=dict(run=name,pump_mode=result["pump_mode"],seed=seed,mount=", ".join(result["selected_mounts"]),status=result["status"],
                            success=result["success"],split=split,deposits=len(result["deposits"]),transitions=result["pump_transitions"],
                            video="/media/"+str((dest/"rollout.mp4").relative_to(OUT))))
        print(name,seed,result["status"],result["contact_angles_deg"],result["held_at_release"],flush=True)


def summarize(name,split):
    root=OUT/"evaluation/corrective"/name/split
    paths=[root/f"s{seed}"/"result.json" for seed,_ in SUITES[split]]
    if any(not p.is_file() for p in paths):
        return
    rows=[json.loads(p.read_text()) for p in paths]
    heights=[r["held_at_release"]["basket_offset_mm"][2] for r in rows if r.get("held_at_release")]
    angles=[a for r in rows for a in r["contact_angles_deg"]]
    report=dict(checkpoint=name,split=split,checkpoint_sha256=rows[0].get("checkpoint"),
                passed=sum(r["success"] for r in rows),layouts=len(rows),seeds=[r["seed"] for r in rows],
                mounts=[r["selected_mounts"] for r in rows],
                basket_deposits=sum(len(r["deposits"]) for r in rows),wrong_picks=sum(len(r["nonapple_picks"]) for r in rows),
                max_angle_deg={k:round(max((a[k] for a in angles if a[k] is not None),default=0),2)
                               for k in ("cup_axis","front_surface","approach_travel")},
                max_neighbor_motion_mm=max(r["max_distractor_motion_mm"] for r in rows),
                max_joint_write_deg=max(r["max_write_from_measured_deg"] for r in rows),
                min_joint_write_interval_s=min((r["min_write_interval_s"] for r in rows if r["min_write_interval_s"] is not None),default=None),
                on_off_on=sum([v["on"] for v in r["pump_transitions"]]==[True,False,True] for r in rows),
                release_height_above_basket_origin_mm=[min(heights),max(heights)] if heights else None,
                min_confirmed_seconds_after_rearm=min(r["rearmed_seconds"] for r in rows))
    message=(f"{name} passed {report['passed']} of {len(rows)} {split} single-apple layouts. "
             f"{report['basket_deposits']} apples settled in the red basket. "
             f"{report['on_off_on']} trials recorded suction on, basket release and suction on again.")
    publish(message,"results",name+"-"+split,report)
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--name",required=True)
    p.add_argument("--split",choices=SUITES,required=True)
    p.add_argument("--indices",type=int,nargs="+",default=list(range(8)))
    p.add_argument("--controller",choices=["waypoints","old","old-pump-on"],default="waypoints")
    args=p.parse_args()
    run(args.name,args.split,args.indices,args.controller)
    if args.controller=="waypoints":
        summarize(args.name,args.split)
