"""Compare saved ACT checkpoints on matched, held-out MuJoCo starts."""
import argparse
import json
from pathlib import Path

import av
import numpy as np
import torch
from lerobot.configs import PreTrainedConfig
from lerobot.policies.act.modeling_act import ACTPolicy
from lerobot.policies.factory import make_pre_post_processors
from lerobot.policies.utils import prepare_observation_for_inference

from collect import MechArmTwin
from progress import ROOT, TASK
from scale import vary_scene


CAM = "observation.images.standing_cam"
FPS = 30


def load_policy(folder):
    config = PreTrainedConfig.from_pretrained(folder)
    config.device = "cpu"
    config.pretrained_backbone_weights = None
    policy = ACTPolicy.from_pretrained(folder, config=config).to("cpu").eval()
    pre, post = make_pre_post_processors(
        config, pretrained_path=folder,
        preprocessor_overrides={"device_processor": {"device": "cpu"}},
    )
    return policy, pre, post


def reset_scene(twin, row):
    twin.reset(seed=row["seed"], randomize=True, basket_contents="empty", show_tool_tag=True)
    positions = vary_scene(twin, np.random.default_rng(row["seed"]), row["baskets"] == "prefilled")
    if positions.keys() != row["initial_fruit_positions_m"].keys() or any(
        not np.allclose(p, row["initial_fruit_positions_m"][name], atol=2e-6, rtol=0)
        for name, p in positions.items()
    ):
        raise ValueError(f"Unable to reconstruct held-out scene {row['tag']}")
    twin.pose_recorded(np.r_[np.asarray(row["start_joints_deg"]) - twin.offsets, 0.])


def replay_reference(twin, row, actions):
    """Measure what exact reproduction of either logged signal does in the twin."""
    reset_scene(twin, row)
    target = row["mounted_target"]
    fruit = next(f for f in twin.fruits if f["name"] == target)
    others = [(f["body_id"], twin.data.xpos[f["body_id"]].copy()) for f in twin.fruits
              if f.get("role") != "preload" and f["name"] != target]
    stable = best = 0
    released = wrong = False
    disturbance = 0.
    for action in actions:
        was_held = twin.held is not None and twin.held["name"] == target
        twin.command(action)
        twin.advance()
        released |= was_held and not twin.pump and twin.held is None
        wrong |= twin.held is not None and twin.held["name"] != target
        disturbance = max(disturbance, *(np.linalg.norm(twin.data.xpos[i] - p) for i, p in others))
        inside = twin._inside_target(fruit, twin._supported_fruit())
        stable = stable + 1 if released and inside else 0
        best = max(best, stable)
    return {"picked_target":target in twin.picked, "released_target":bool(released),
            "success":bool(best >= 10 and twin.picked == {target} and not wrong and disturbance <= .003)}


@torch.inference_mode()
def trial(model, twin, row, folder, horizon):
    folder.mkdir(parents=True, exist_ok=True)
    policy, pre, post = model
    policy.reset()
    pre.reset()
    post.reset()
    reset_scene(twin, row)
    target = row["mounted_target"]
    fruit = next(f for f in twin.fruits if f["name"] == target)
    distractors = [(f["body_id"], twin.data.xpos[f["body_id"]].copy()) for f in twin.fruits
                   if f.get("role") != "preload" and f["name"] != target]
    query_interval = 1 if policy.config.temporal_ensemble_coeff is not None else policy.config.n_action_steps
    held = released = ever_pumped = inside = False
    wrong = set()
    stable = best = 0
    nearest = float("inf")
    disturbance = 0.
    peak_lift = 0.
    start_z = twin.data.xpos[fruit["body_id"], 2]
    with av.open(str(folder / "replay.mp4"), "w") as video:
        stream = video.add_stream("libx264", rate=10)
        stream.width, stream.height, stream.pix_fmt = 640, 480, "yuv420p"
        stream.options = {"crf":"22", "preset":"veryfast", "threads":"2"}
        for tick in range(horizon * FPS):
            query = tick % query_interval == 0
            if query or tick % 3 == 0:
                observation = twin.observation()
                if tick % 3 == 0:
                    frame = av.VideoFrame.from_ndarray(observation[CAM], format="rgb24")
                    for packet in stream.encode(frame):
                        video.mux(packet)
                if query:
                    batch = pre(prepare_observation_for_inference(
                        observation, torch.device("cpu"), TASK, "mecharm270"))
            # ACT consumes the current camera and joints whenever its action queue refills.
            action = post(policy.select_action(batch)).squeeze(0).numpy()
            was_held = twin.held is not None and twin.held["name"] == target
            twin.command(action)
            twin.advance()
            pos = twin.data.xpos[fruit["body_id"]]
            nearest = min(nearest, np.linalg.norm(twin.data.site_xpos[twin.tip_id] - pos))
            ever_pumped |= twin.pump
            if twin.held is not None:
                if twin.held["name"] != target:
                    wrong.add(twin.held["name"])
                else:
                    held = True
            released |= was_held and not twin.pump and twin.held is None
            if held:
                peak_lift = max(peak_lift, float(pos[2] - start_z))
            disturbance = max(disturbance, *(np.linalg.norm(twin.data.xpos[idx] - home) for idx, home in distractors))
            inside = bool(twin._inside_target(fruit, twin._supported_fruit()))
            stable = stable + 1 if inside and released else 0
            best = max(best, stable)
            if stable >= 10 or wrong:
                break
        for packet in stream.encode():
            video.mux(packet)
    success = bool(held and released and stable >= 10 and twin.picked == {target} and not wrong and disturbance <= .003)
    result = dict(cell=row["cell"], validation_episode=row["episode_index"], seed=row["seed"],
                  target=target, pump_activated=bool(ever_pumped), picked_target=target in twin.picked,
                  released_target=bool(released), settled_frames=best, success=success,
                  other_grasps=sorted(wrong), minimum_tip_to_center_mm=round(nearest*1000,1),
                  max_distractor_motion_mm=round(disturbance*1000,2), peak_lift_mm=round(peak_lift*1000,1),
                  seconds=round(twin.steps/FPS,2))
    (folder/"result.json").write_text(json.dumps(result, indent=2))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--checkpoints", type=int, nargs="+")
    parser.add_argument("--reference-replays", action="store_true")
    parser.add_argument("--start-number", type=int, default=1,
                        help="One-based index of the held-out start to use in each layout")
    parser.add_argument("--seconds", type=int, default=30)
    args = parser.parse_args()
    torch.set_num_threads(2)
    source = ROOT/"data/apple_pick_one_synthetic_v1/dataset/provenance"
    manifest = json.loads((source/"manifest.json").read_text())
    starts = {}
    for row in manifest["episodes"]:
        if row["split"] == "validation" and "initial_fruit_positions_m" in row:
            starts.setdefault(row["cell"], []).append(row)
    if len(starts) != 8 or not 1 <= args.start_number <= min(map(len, starts.values())):
        parser.error("Choose a start number available in all eight layouts")
    scenes = {cell: rows[args.start_number - 1] for cell, rows in starts.items()}
    output = args.run/"evaluation"
    output.mkdir(exist_ok=True)
    if args.reference_replays:
        controls = []
        for cell, row in scenes.items():
            station = source/f"station_{row['mount']}_{row['layout']}.json"
            twin = MechArmTwin(station, output=output/"reference-models"/cell)
            try:
                recorded = ROOT/"data/apple_pick_one_v2/staging"/row["tag"]/"labels.npz"
                with np.load(recorded, allow_pickle=False) as data:
                    for signal in ("command","action"):
                        result = replay_reference(twin, row, data[signal])
                        controls.append(dict(cell=cell, validation_episode=row["episode_index"],
                                             signal=signal, **result))
            finally:
                twin.close()
        name = "reference_results.json" if args.start_number == 1 else f"reference_results_start_{args.start_number}.json"
        (output/name).write_text(json.dumps(controls, indent=2))
        return
    if not args.checkpoints:
        parser.error("Choose --checkpoints or --reference-replays")
    results = []
    summary_path = output/"summary.json"
    if summary_path.exists():
        prior = json.loads(summary_path.read_text())
        if prior["horizon_seconds"] != args.seconds or prior["controller"] != "direct":
            raise ValueError("The existing results use a different evaluation protocol")
        results = prior["results"]
    done = {(r["checkpoint"],r["validation_episode"]) for r in results}
    planned = {(step,row["episode_index"]) for step in args.checkpoints for row in scenes.values()}
    policies = {step: load_policy(args.run/f"training/checkpoints/{step:06}/pretrained_model")
                for step in args.checkpoints if any((step,row["episode_index"]) not in done for row in scenes.values())}
    if not policies:
        return
    for cell, row in scenes.items():
        station = source/f"station_{row['mount']}_{row['layout']}.json"
        twin = MechArmTwin(station, output=output/"models"/cell)
        try:
            for step, policy in policies.items():
                if (step,row["episode_index"]) in done:
                    continue
                folder = output/f"{step:06}"/cell
                if args.start_number > 1:
                    folder = folder/f"episode-{row['episode_index']}"
                result = trial(policy, twin, row, folder, args.seconds)
                result.update(checkpoint=step, start_number=args.start_number, video=str(folder.relative_to(output)/"replay.mp4"))
                results.append(result)
                summary = {"horizon_seconds":args.seconds, "controller":twin.config["control"]["mode"],
                           "expected":len(done | planned), "results":results}
                tmp = output/"summary.tmp"
                tmp.write_text(json.dumps(summary, indent=2))
                tmp.replace(summary_path)
                print(step, cell, result["picked_target"], result["success"], flush=True)
        finally:
            twin.close()


if __name__ == "__main__":
    main()
