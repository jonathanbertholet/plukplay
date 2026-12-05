"""Prepare frozen RGB backbone features and synchronized action chunks for fine-tuning."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import torch

from policy import CAM, DELTA_SCALE, HORIZON, OUT, REPLAN, ROOT, condition, initialize, prepare_rgb, state_stats

# Pixel centers of the red apple visibly removed in the reviewed physical clips.
# The same original target stays selected until release, even under occlusion.
REAL_PIXELS = {
    "00-04": (288, 52), "01-03": (292, 48), "02-01": (380, 208), "02-04": (248, 140),
    "06-02": (332, 72), "10-01": (372, 208), "11-01": (392, 136), "11-03": (332, 68),
    "11-06": (240, 68), "12-01": (400, 132), "12-04": (288, 60), "13-02": (400, 136),
    "14-02": (400, 136), "15-02": (400, 132), "16-01": (400, 136), "17-01": (376, 204),
    "18-02": (404, 140), "19-02": (404, 136),
}


def physical_clips():
    recovery = ROOT / "data/real_apple_approaches"
    for r in json.loads((recovery / "manifest.json").read_text())["clips"]:
        if r["split"] != "train":
            continue
        episode = ROOT / "data/apple_pick_one_v2/staging" / r["tag"]
        labels = np.load(episode / "labels.npz")
        original = json.loads((episode / "episode.json").read_text())
        recovered = np.load(recovery / r["joints"])
        lead = original["from_frame"] - r["first_source_frame"]
        if not np.array_equal(recovered["state"][lead:], labels["state"][:len(recovered["state"])-lead]):
            raise ValueError(f"{r['tag']}: recovered timeline differs from curated source")
        state = np.concatenate([recovered["state"][:lead], labels["state"]])
        pump = np.r_[recovered["source_action"][:lead, 6], labels["source_action"][:, 6]]
        cuts = np.flatnonzero(np.max(np.abs(np.diff(state[:, :6], axis=0)), axis=1) > 4.3) + 1
        starts = np.unique(np.r_[np.arange(0, len(state), 2), len(state)-1])
        phase = np.where(pump > .5, "pump on", "pump off")
        yield dict(tag=r["tag"], domain="real", video=ROOT/"data/background_augmentation_20261203/source"/r["source_video"],
                   offset=r["first_video_frame"], state=state, pump=pump, cuts=cuts, starts=starts,
                   target=REAL_PIXELS[r["tag"][5:]], phase=phase, source_sha256=r["video_sha256"])


def sim_clips(seeds):
    for seed in seeds:
        folder = OUT / "demos" / str(seed)
        info = json.loads((folder / "manifest.json").read_text())
        if info["image_profile"] != "recorded_webcam" or info["control"]["mode"] != "adapter":
            raise ValueError("Wrong simulated camera or control domain")
        for c in info["clips"]:
            d = np.load(folder / c["trajectory"])
            starts = np.flatnonzero(d["joint_write"])
            edges = np.flatnonzero(np.r_[True, d["phase"][1:] != d["phase"][:-1]])
            starts = np.unique(np.r_[starts, edges, len(d["state"])-1])
            yield dict(tag=f"sim_{seed}_{c['mount']}", domain="sim", video=folder/c["video"], offset=0,
                       state=d["state"], action=d["action"], cuts=[], starts=starts,
                       target=c["target_px"], phase=d["phase"], seed=seed)


def targets(clip, t):
    state = clip["state"]
    stop = next((i for i in clip["cuts"] if i > t), len(state))
    ix = np.minimum(t + np.arange(HORIZON), stop - 1)
    if clip["domain"] == "sim":
        actions = clip["action"][ix].copy()
    else:
        # The physical captures have hand-guided angles, not serial commands.
        # Derive a causal command schedule label from future demonstration poses:
        # one bounded joint target every nine ticks; preserve the recorded pump.
        actions = np.empty((HORIZON, 7), dtype="f4")
        pose = state[t, :6].copy()
        for k in range(0, HORIZON, REPLAN):
            goal = state[min(t+k+REPLAN, stop-1), :6]
            pose = pose + np.clip(goal - pose, -2, 2)
            actions[k:k+REPLAN, :6] = pose
        actions[:, 6] = clip["pump"][ix]
    actions[:, :6] = (actions[:, :6] - state[t, :6]) / DELTA_SCALE
    return actions, t + np.arange(HORIZON) < stop


@torch.inference_mode()
def prepare(clip, backbone, device, stats, out):
    dest = out / (clip["tag"] + ".npz")
    if dest.exists():
        return
    starts = clip["starts"]
    cap = cv2.VideoCapture(str(clip["video"]))
    cap.set(cv2.CAP_PROP_POS_FRAMES, clip["offset"])
    features, images = [], []
    selected = 0
    try:
        for i in range(starts[-1]+1):
            if not cap.grab():
                raise RuntimeError(f"{clip['tag']}: failed to read source frame {i}")
            if i != starts[selected]:
                continue
            ok, frame = cap.retrieve()
            if not ok:
                raise RuntimeError(f"Undecodable frame {i}")
            images.append(prepare_rgb(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
            selected += 1
            if len(images) == 12 or selected == len(starts):
                batch = torch.from_numpy(np.stack(images)).to(device)
                features.append(backbone(batch)["feature_map"].to("cpu", torch.float16).numpy())
                images.clear()
    finally:
        cap.release()
    actions, valid = zip(*(targets(clip, t) for t in starts), strict=True)
    q = np.stack([condition(clip["state"][t], clip["target"], stats) for t in starts])
    tmp = dest.with_suffix(".partial.npz")
    np.savez(tmp, visual=np.concatenate(features), state=q, action=actions, valid=valid, frame=starts,
             phase=clip["phase"][starts], target_px=clip["target"], domain=clip["domain"])
    tmp.replace(dest)
    print(f"{clip['tag']} {len(starts)} training windows", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domain", choices=["sim","real"], required=True)
    parser.add_argument("--seeds", nargs="+", type=int)
    parser.add_argument("--device", default="mps")
    args = parser.parse_args()
    torch.set_num_threads(3)
    torch.manual_seed(41)
    out = OUT / "features"
    out.mkdir(parents=True, exist_ok=True)
    backbone = initialize(args.device).model.backbone.eval()
    for c in physical_clips() if args.domain == "real" else sim_clips(args.seeds):
        prepare(c, backbone, args.device, state_stats(), out)


if __name__ == "__main__":
    main()
