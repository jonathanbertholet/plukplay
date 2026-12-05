"""Show a fresh, real-time M6 pick in the native MuJoCo viewer."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import tempfile
import time

import mujoco
import mujoco.viewer
import torch

from corrective_status import publish
from evaluate import MechArmTwin, OUT, arm_trial
from waypoint_act import WaypointACT


def main(seed):
    name = "m6-native-v1"
    original = OUT/"evaluation/m6"/name/"heldout"/str(seed)
    reference = json.loads((original/"result.json").read_text())
    folder = OUT/"evaluation/m6"/name/"live"/datetime.now().strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True)
    policy = WaypointACT(OUT/"policies"/name, learned_pump=True)
    torch.set_num_threads(2)
    with tempfile.TemporaryDirectory() as model:
        twin = MechArmTwin(original/"station.json", output=model, seed=seed)
        try:
            with mujoco.viewer.launch_passive(twin.model, twin.data, show_left_ui=False, show_right_ui=False) as view:
                view.cam.lookat[:] = [-.025, -.060, .13]
                view.cam.distance, view.cam.azimuth, view.cam.elevation = .62, 103, -25
                def display(label):
                    view.set_texts((mujoco.mjtFontScale.mjFONTSCALE_100,mujoco.mjtGridPos.mjGRID_BOTTOMLEFT,
                                    "M6   |   ACT", label))
                    view.sync()
                display("Starting front pick")
                print("Live MuJoCo viewer open",flush=True)
                time.sleep(3)
                start = time.monotonic() - twin.data.time
                def sync():
                    if not view.is_running():
                        from evaluate import Miss
                        raise Miss("Viewer closed")
                    display(policy.events[-1]["phase"])
                    time.sleep(max(0,start+twin.data.time-time.monotonic()))
                result = arm_trial(policy,twin,reference["layout"],seed,folder,False,selected_mount="M6",on_step=sync)
                (folder/"result.json").write_text(json.dumps(result,indent=2))
                publish(group="trials",key=folder.name,record=dict(run="M6 live",split="live",seed=seed,
                        mount="M6",success=result["success"],status=result["status"],deposits=len(result["deposits"]),
                        video="/media/"+str((folder/"rollout.mp4").relative_to(OUT))))
                print(result["status"],folder,flush=True)
                if view.is_running():
                    display("Apple settled in basket" if result["success"] else result["status"])
                    until=time.monotonic()+8
                    while view.is_running() and time.monotonic()<until:
                        view.sync()
                        time.sleep(.05)
        finally:
            twin.close()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed",type=int,default=910,choices=[910,911,914,918,924])
    main(p.parse_args().seed)
