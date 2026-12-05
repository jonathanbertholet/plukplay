"""Export raw filtered camera frames, pre-action states and accepted actions for each successful pick."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "simulation/mecharm"))
from harvest import Harvest, harvest_station
from mecharm_twin import MechArmTwin

CAM = "observation.images.standing_cam"
STATE = "observation.state"
DATA = Path(os.environ.get("NORTHSTAR_FRONT_PICK_OUTPUT", ROOT / "data/front_pick_act")).resolve()


class RecordingHarvest(Harvest):
    def __init__(self, twin, folder, *, basket_only_release=True):
        super().__init__(twin, lambda *args, **kwargs: None, basket_only_release=basket_only_release)
        self.folder = folder
        self.video = None
        self.clips = []

    def pick(self, mount):
        episode = self.folder / mount
        episode.mkdir()
        target = next(d for d in self.scans[-1]["apples"] if d["mount_id"] == mount)
        self.states, self.actions, self.times, self.phases, self.sent = [], [], [], [], []
        self.video = subprocess.Popen([
            "ffmpeg", "-v", "error", "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", "640x480",
            "-framerate", "30", "-i", "pipe:0", "-an", "-c:v", "libx264", "-threads", "2",
            "-preset", "veryfast", "-crf", "17", "-g", "30", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(episode / "standing_cam.mp4")], stdin=subprocess.PIPE)
        try:
            super().pick(mount)
        finally:
            self.video.stdin.close()
            status = self.video.wait()
            self.video = None
        if status:
            raise RuntimeError(f"ffmpeg exited {status}")
        n = len(self.states)
        count = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                         "stream=nb_frames", "-of", "csv=p=0", str(episode / "standing_cam.mp4")])
        if int(count) != n or not np.allclose(np.diff(self.times), 1 / 30, atol=.002):
            raise ValueError(f"{mount}: camera, state or action frames out of sync")
        np.savez_compressed(episode / "trajectory.npz", state=np.asarray(self.states, dtype="f4"),
                            action=np.asarray(self.actions, dtype="f4"), time_s=self.times,
                            joint_write=self.sent, phase=self.phases)
        clip = {"mount": mount, "target_px": target["center_px"], "frames": n,
                "video": f"{mount}/standing_cam.mp4", "trajectory": f"{mount}/trajectory.npz",
                "front_angles_deg": self.contact_angles[-1], "deposit": self.deposits[-1]}
        self.clips.append(clip)

    def tick(self, goal, pump):
        if self.video is None:
            super().tick(goal, pump)
            return
        obs = self.t.observation()
        time_s, previous = self.t.data.time, self.t.last_command_time
        super().tick(goal, pump)
        self.video.stdin.write(obs[CAM].tobytes())
        self.states.append(obs[STATE])
        self.actions.append([*self.t.targets_deg, float(self.t.pump)])
        self.times.append(time_s)
        self.phases.append(self.phase)
        self.sent.append(self.t.last_command_time != previous)


def generate(out, seed, basket_only_release=True):
    dest = out / str(seed)
    if dest.exists():
        manifest = json.loads((dest / "manifest.json").read_text())
        if manifest.get("basket_only_release", False) != basket_only_release:
            raise ValueError(f"{dest} contains a different pump schedule; use a separate output directory")
        return manifest
    station, layout = harvest_station(seed, control="adapter")
    if station["camera"]["image_profile"] != "recorded_webcam" or station["fps"] != 30:
        raise ValueError("Expected 30 Hz recorded_webcam profile")
    with tempfile.TemporaryDirectory(dir=out) as temp, tempfile.TemporaryDirectory() as model:
        folder = Path(temp) / "episode"
        folder.mkdir()
        config = folder / "station.json"
        config.write_text(json.dumps(station, indent=2))
        twin = MechArmTwin(config, output=model, seed=0)
        try:
            harvest = RecordingHarvest(twin, folder, basket_only_release=basket_only_release)
            harvest.run(folder)
            if not twin.info()["is_success"] or len(harvest.clips) != 2:
                raise RuntimeError("Incomplete harvest")
            result = {"basket_only_release":basket_only_release, "seed": seed, "layout": layout, "fps": 30, "image_profile": twin.camera_profile,
                      "control": station["control"], "clips": harvest.clips,
                      "max_distractor_motion_mm": 1000 * harvest.max_disturbance}
            (folder / "manifest.json").write_text(json.dumps(result, indent=2))
            folder.rename(dest)
        finally:
            twin.close()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--historical-pump", action="store_true", help="Reproduce the original baseline dataset")
    parser.add_argument("--seeds", nargs="+", type=int, required=True)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    args.out = args.out or DATA/("demos" if args.historical_pump else "demos/basket-release")
    args.out.mkdir(parents=True, exist_ok=True)
    seeds = list(dict.fromkeys(args.seeds))
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(generate, args.out, seed, not args.historical_pump) for seed in seeds]
        results = [f.result() for f in futures]
    summary = {"seeds": seeds, "clips": sum(len(r["clips"]) for r in results),
               "frames": sum(c["frames"] for r in results for c in r["clips"])}
    manifest = {**summary, "basket_only_release":not args.historical_pump, "fps": 30, "image_profile": "recorded_webcam", "control": results[0]["control"],
                "alignment": "At each index: camera and measured joints before step, accepted joint setpoint and pump for that step.",
                "target": "First-scan detector pixel for the selected mount, fixed for the duration of its pick.",
                "episodes": [{**c, "seed":r["seed"], "layout":r["layout"],
                              "video":f"{r['seed']}/{c['video']}", "trajectory":f"{r['seed']}/{c['trajectory']}"}
                             for r in results for c in r["clips"]],
                "source_sha256": {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in
                                  (Path(__file__).resolve(), ROOT/"simulation/mecharm/harvest.py",
                                   ROOT/"simulation/mecharm/mecharm_twin/camera.py", ROOT/"simulation/mecharm/mecharm_twin/station.json")}}
    with tempfile.NamedTemporaryFile(mode="w", dir=args.out, delete=False) as file:
        json.dump(manifest,file,indent=2)
    Path(file.name).replace(args.out/"manifest.json")
    print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
