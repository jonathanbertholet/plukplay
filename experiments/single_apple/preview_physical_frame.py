"""Print the step-2000 ACT prediction for one saved camera frame and measured pose."""
import argparse
from pathlib import Path

import numpy as np
from PIL import Image
import torch
from lerobot.configs import PreTrainedConfig
from lerobot.policies.act.modeling_act import ACTPolicy
from lerobot.policies.factory import make_pre_post_processors
from lerobot.policies.utils import prepare_observation_for_inference


def main():
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", nargs="?", type=Path, help="640×480 standing camera frame")
    parser.add_argument("--joints", nargs=6, type=float, metavar="DEG")
    parser.add_argument("--pump", type=int, choices=(0, 1))
    args = parser.parse_args()
    image_path = args.image or Path(input("Standing camera frame file: ").strip())
    with Image.open(image_path.expanduser()) as image:
        if image.size != (640, 480):
            parser.error("Use a native 640×480 frame from standing_cam.")
        rgb = np.array(image.convert("RGB"))
    joints = args.joints
    if joints is None:
        joints = [float(v) for v in input("Measured J1 through J6 in degrees: ").replace(",", " ").split()]
    if len(joints) != 6 or not np.isfinite(joints).all():
        parser.error("Enter six finite measured angles.")
    pump = args.pump if args.pump is not None else int(input("Known pump command at capture (0 off, 1 on): "))
    if pump not in (0, 1):
        parser.error("Enter 0 or 1 for the pump command.")

    folder = root / "data/act_apple_pick_synthetic_v1/release-step002000"
    cfg = PreTrainedConfig.from_pretrained(folder)
    cfg.device = "cpu"
    cfg.pretrained_backbone_weights = None
    policy = ACTPolicy.from_pretrained(folder, config=cfg).eval()
    pre, post = make_pre_post_processors(cfg, pretrained_path=str(folder),
        preprocessor_overrides={"device_processor": {"device": "cpu"}})
    obs = {"observation.state": np.array([*joints, pump], dtype=np.float32),
           "observation.images.standing_cam": rgb}
    batch = prepare_observation_for_inference(obs, torch.device("cpu"),
        "Pick one apple from the tree and place it in the red basket.", "mecharm270")
    with torch.inference_mode():
        chunk = policy.predict_action_chunk(pre(batch))[:, :cfg.n_action_steps]
        actions = np.stack([post(step).squeeze(0).numpy() for step in chunk.unbind(dim=1)])
    print("First predicted joint targets (degrees):", actions[0, :6].round(2).tolist())
    print("Change from measured joints (degrees):", (actions[0, :6] - joints).round(2).tolist())
    print("First predicted pump channel:", round(float(actions[0, 6]), 3))
    on = np.flatnonzero(actions[:, 6] >= .6)
    print("First update requesting suction:", int(on[0]) + 1 if on.size else "none in this chunk")


if __name__ == "__main__":
    main()
