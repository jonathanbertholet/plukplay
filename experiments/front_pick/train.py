"""Fine-tune matched ACT arms on synchronized real or real-plus-simulated demonstrations."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import tempfile
import time

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from lerobot.utils.constants import OBS_IMAGES

from policy import BASE, OUT, STATE, contract, initialize, state_stats

TRAIN_SEEDS = (14, 60, 5, 7, 2, 33, 4, 75)
MILESTONES = (1000, 2000, 5000)


class CachedBackbone(nn.Module):
    def forward(self, cached):
        return {"feature_map": cached}


class Samples:
    def __init__(self, mode):
        files = sorted((OUT / "features").glob("real_*.npz"))
        if len(files) != 16:
            raise ValueError(f"Expected 16 physical training clips; found {len(files)}")
        if mode == "mixed":
            for seed in TRAIN_SEEDS:
                demos = sorted((OUT / "features").glob(f"sim_{seed}_*.npz"))
                if len(demos) != 2:
                    raise ValueError(f"Expected two accepted picks for seed {seed}")
                files.extend(demos)
        self.domains = defaultdict(list)
        self.tensors = defaultdict(list)
        offset = 0
        self.counts = {}
        for file in files:
            with np.load(file) as data:
                n = len(data["frame"])
                for key in ("visual","state","action","valid"):
                    self.tensors[key].append(torch.from_numpy(data[key]))
                phases = data["phase"]
                groups = [offset + np.flatnonzero(phases == p) for p in np.unique(phases)]
                self.domains[str(data["domain"])].append((offset, n, groups))
            self.counts[file.stem] = n
            offset += n
        self.tensors = {k:torch.cat(v) for k,v in self.tensors.items()}

    def batch(self, rng, mode, size, device):
        indices = []
        for i in range(size):
            group = self.domains["sim" if mode == "mixed" and i >= size // 2 else "real"]
            offset, n, phases = group[rng.integers(len(group))]
            if rng.random() < .5:
                ix = rng.choice(phases[rng.integers(len(phases))])
            else:
                ix = offset + rng.integers(n)
            indices.append(ix)
        return {k:v[indices].to(device).float() for k,v in self.tensors.items()}


def save(policy, backbone, parent, step, settings):
    dest = parent / f"{step:05d}"
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        folder = Path(tmp) / "checkpoint"
        cached = policy.model.backbone
        try:
            policy.model.backbone = backbone
            policy.save_pretrained(folder)
        finally:
            policy.model.backbone = cached
        (folder / "front_pick.json").write_text(json.dumps(contract(state_stats()), indent=2))
        (folder / "training.json").write_text(json.dumps({**settings, "step": step}, indent=2))
        folder.rename(dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["mixed","real_only"], required=True)
    parser.add_argument("--device", default="mps")
    args = parser.parse_args()
    parent = OUT / "policies" / args.mode
    parent.mkdir(parents=True, exist_ok=True)
    if any((parent / f"{s:05d}").exists() for s in MILESTONES):
        raise SystemExit(f"Checkpoint already exists in {parent}; use a fresh output directory for another run")
    torch.set_num_threads(3)
    seed = 41
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    data = Samples(args.mode)
    policy = initialize(args.device)
    backbone = policy.model.backbone
    policy.model.backbone = CachedBackbone()
    policy.train()
    optimizer = torch.optim.AdamW(policy.parameters(), lr=5e-5, weight_decay=1e-4)
    settings = {"mode":args.mode, "seed":seed, "batch_size":8, "lr":5e-5, "checkpoints":MILESTONES,
                "optimizer":"AdamW", "weight_decay":1e-4, "clip_grad_norm":1, "windows_by_clip":data.counts,
                "objective":"masked smooth L1 joint deltas + pump binary cross entropy (logits)",
                "base_sha256":hashlib.file_digest((BASE/"model.safetensors").open("rb"), "sha256").hexdigest(),
                "trainable_parameters":sum(p.numel() for p in policy.parameters() if p.requires_grad),
                "frozen_backbone_parameters":sum(p.numel() for p in backbone.parameters()),
                "source_mix":"4 real + 4 simulated per batch" if args.mode=="mixed" else "8 real per batch"}
    (parent/"recipe.json").write_text(json.dumps(settings, indent=2))
    start = time.monotonic()
    with (parent / "loss.jsonl").open("w", buffering=1) as log:
        for step in range(1, MILESTONES[-1]+1):
            b = data.batch(rng,args.mode,8,args.device)
            pred, _ = policy.model({OBS_IMAGES:[b["visual"]],STATE:b["state"]})
            mask = b["valid"]
            joint = F.smooth_l1_loss(pred[:,:,:6], b["action"][:,:,:6], reduction="none", beta=.25).mean(-1)
            pump = F.binary_cross_entropy_with_logits(pred[:,:,6],b["action"][:,:,6],reduction="none")
            loss = ((joint + .35*pump) * mask).sum() / mask.sum()
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(policy.parameters(), 1.)
            optimizer.step()
            if step == 1 or step % 100 == 0:
                value = loss.item()
                if not np.isfinite(value):
                    raise RuntimeError(f"Nonfinite loss at step {step}")
                row = {"step":step,"loss":value,"seconds":round(time.monotonic()-start,1)}
                print(args.mode,row, flush=True)
                log.write(json.dumps(row)+"\n")
            if step in MILESTONES:
                save(policy,backbone,parent,step,settings)


if __name__ == "__main__":
    main()
