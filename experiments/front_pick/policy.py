"""ACT front-pick inference contract. Inputs are RGB, encoders, pump and the selected camera pixel."""
from pathlib import Path
import json
import os

import cv2
import numpy as np
from safetensors.torch import load_file
import torch
from lerobot.configs import PreTrainedConfig
from lerobot.policies.act.modeling_act import ACTPolicy

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "data/models/act_set_clean_20261203"
OUT = Path(os.environ.get("NORTHSTAR_FRONT_PICK_OUTPUT", ROOT / "data/front_pick_act")).resolve()
CAM = "observation.images.standing_cam"
STATE = "observation.state"
HORIZON = 36
REPLAN = 9
IMAGE_SIZE = (256, 192)
# Joint deltas are degrees relative to the measured pose at the beginning of a chunk.
DELTA_SCALE = 2.
IMAGE_MEAN = np.array([.485, .456, .406], dtype="f4")[:, None, None]
IMAGE_STD = np.array([.229, .224, .225], dtype="f4")[:, None, None]


def prepare_rgb(frame):
    image = cv2.resize(frame, IMAGE_SIZE, interpolation=cv2.INTER_AREA)
    return (image.transpose(2, 0, 1).astype("f4") / 255. - IMAGE_MEAN) / IMAGE_STD


def state_stats():
    stats = load_file(str(next(BASE.glob("*_normalizer_processor.safetensors"))))
    return {k: stats[f"{STATE}.{k}"].reshape(-1).tolist() for k in ("mean", "std")}


def condition(state, target_px, stats):
    joints = (np.asarray(state, dtype="f4") - np.asarray(stats["mean"], dtype="f4")) / np.asarray(stats["std"], dtype="f4")
    xy = (np.asarray(target_px, dtype="f4") - [320, 240]) / [160, 120]
    return np.concatenate([joints, xy]).astype("f4")


def contract(stats):
    return {"fps": 30, "chunk": HORIZON, "replan_frames": REPLAN, "state_stats": stats,
            "image_size_wh": list(IMAGE_SIZE), "delta_scale_deg": DELTA_SCALE,
            "state_input": "normalized J1..J6 and pump, then (target pixel - [320,240]) / [160,120]",
            "action_output": "J1..J6 deltas divided by 2 from the chunk's measured anchor, then pump logit",
            "image_input": "standing_cam RGB 640x480, area resize, ImageNet normalization; twin uses recorded_webcam",
            "base": "plukplay/act_set_clean_20261203@d53e52115a0d40a6d3f9faa6f29046b9b9d9af19"}


def initialize(device):
    cfg = PreTrainedConfig.from_pretrained(BASE)
    cfg.pretrained_backbone_weights = None
    cfg.device, cfg.use_vae = device, False
    cfg.chunk_size, cfg.n_action_steps = HORIZON, REPLAN
    cfg.input_features[CAM].shape = (3, IMAGE_SIZE[1], IMAGE_SIZE[0])
    cfg.input_features[STATE].shape = (9,)
    policy = ACTPolicy(cfg)
    weights = load_file(str(BASE / "model.safetensors"))
    # Retain all shared encoder/decoder weights. Extend state conditioning and
    # shorten the original learned query bank. Both experimental arms use the same seed.
    state_key = "model.encoder_robot_state_input_proj.weight"
    extended = policy.state_dict()[state_key].clone()
    extended[:, :7] = weights[state_key]
    weights[state_key] = extended
    weights["model.decoder_pos_embed.weight"] = weights["model.decoder_pos_embed.weight"][:HORIZON]
    weights = {k: v for k, v in weights.items() if not k.startswith("model.vae_encoder")}
    policy.load_state_dict(weights, strict=True)
    policy.model.backbone.requires_grad_(False)
    return policy.to(device)


class FrontPickPolicy:
    def __init__(self, path, device):
        path = Path(path)
        spec = json.loads((path / "front_pick.json").read_text())
        self.stats = spec["state_stats"]
        if spec != contract(self.stats):
            raise ValueError(f"Incompatible inference contract in {path}")
        cfg = PreTrainedConfig.from_pretrained(path)
        cfg.device, cfg.pretrained_backbone_weights = device, None
        self.policy = ACTPolicy.from_pretrained(path, config=cfg).to(device).eval()
        self.device = device

    @torch.inference_mode()
    def chunk(self, rgb, state, target_px):
        inputs = {CAM: torch.from_numpy(prepare_rgb(rgb)[None]).to(self.device),
                  STATE: torch.from_numpy(condition(state, target_px, self.stats)[None]).to(self.device)}
        actions = self.policy.predict_action_chunk(inputs)[0, :REPLAN].cpu().numpy().copy()
        actions[:, :6] = state[:6] + DELTA_SCALE * actions[:, :6]
        actions[:, 6] = 1 / (1 + np.exp(-actions[:, 6].clip(-50, 50)))
        return actions
