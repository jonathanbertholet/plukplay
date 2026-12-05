"""Audit synchronized exports against the physical policy limits and replay the recorded actions."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

import numpy as np

from export_demos import CAM, DATA, STATE, Harvest, MechArmTwin


class Replay(Harvest):
    def __init__(self, twin, folder, export):
        super().__init__(twin, lambda *args, **kwargs: None, basket_only_release=export.get("basket_only_release", False))
        self.folder, self.clips = folder, export["clips"]
        self.checks = []

    def pick(self, mount):
        clip = self.clips[len(self.deposits)]
        if clip["mount"] != mount:
            raise ValueError(f"Target selection differs on replay at {mount}")
        with np.load(self.folder / clip["trajectory"]) as data:
            states, actions, time, sent, phase = (data[k] for k in ("state","action","time_s","joint_write","phase"))
        # Decode the starting observation, the approach just before suction, and the final one.
        times = sorted({0, int(np.flatnonzero(phase=="seal")[0]),len(time)-1})
        expression = "+".join(f"eq(n\\,{n})" for n in times)
        pixels = subprocess.check_output(["ffmpeg","-v","error","-i",str(self.folder/clip["video"]),"-vf",
                                          "select="+expression,"-fps_mode","passthrough","-f","rawvideo","-pix_fmt","rgb24","pipe:1"])
        frames = dict(zip(times,np.frombuffer(pixels,dtype="u1").reshape(len(times),480,640,3),strict=True))
        err = drift = 0.
        rgb_error = []
        fruit = clip["deposit"]["fruit"]
        for i, action in enumerate(actions):
            before = self.t.observation(images=i in frames)
            err = max(err, float(np.max(np.abs(states[i,:6]-before[STATE][:6]))))
            if i in frames:
                rgb_error.append(float(np.abs(frames[i].astype("f4")-before[CAM]).mean()))
            self.t.step(action,images=False)
            for f, initial in self.distractors:
                drift = max(drift,float(np.linalg.norm(self.t.data.xpos[f["body_id"]]-initial)*1000))
        cap = float(np.max(np.abs(actions[sent,:6]-states[sent,:6])))
        spacing = float(np.min(np.diff(time[sent])))
        in_range = np.all(actions[:,:6]>=self.t.limits[:,0]-.00001) and np.all(actions[:,:6]<=self.t.limits[:,1]+.00001)
        settled = fruit in self.t.collected and self.t.held is None
        check = {"mount":mount,"frames":len(time),"writes":int(sent.sum()),"max_write_deg":cap,"min_spacing_s":spacing,
                 "max_pre_state_error_deg":err,"camera_sample_frames":times,"camera_mean_absolute_error_rgb":rgb_error,
                 "settled":settled,"distractor_motion_mm":drift,"within_joint_ranges":bool(in_range)}
        if not (settled and in_range and cap<=2.00005 and spacing>=.3-1e-8 and drift<=3 and err<=.1 and max(rgb_error)<6):
            raise ValueError(f"Replay differs from export: {check}")
        self.checks.append(check)
        self.deposits.append(clip["deposit"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds",type=int,nargs="+",required=True)
    parser.add_argument("--source", type=Path, default=DATA/"demos/basket-release")
    args = parser.parse_args()
    checks = []
    for seed in args.seeds:
        folder = args.source/str(seed)
        info = json.loads((folder/"manifest.json").read_text())
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            twin = MechArmTwin(folder/"station.json",output=path/"model",seed=0)
            try:
                replay = Replay(twin,folder,info)
                replay.run(path)
                checks.extend(dict(seed=seed,**c) for c in replay.checks)
            finally:
                twin.close()
    (args.source/"replay-audit.json").write_text(json.dumps(checks,indent=2))
    print(f"Verified {len(checks)} replayed picks",flush=True)


if __name__=="__main__":
    main()
