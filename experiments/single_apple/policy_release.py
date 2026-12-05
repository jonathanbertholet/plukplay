"""Publish a completed LeRobot fine-tune to the designated private model repository."""
import argparse
import json
import os
from pathlib import Path
import tempfile

from huggingface_hub import HfApi
from huggingface_hub.errors import RepositoryNotFoundError


def publish(run):
    source = json.loads((run / "source.json").read_text())
    stop_file = run / "stop.json"
    stop = json.loads(stop_file.read_text()) if stop_file.exists() else None
    step = stop["step"] if stop else source["steps"]
    repo = source["model_repo"]
    if (run / "upload_receipt.json").exists():
        return
    checkpoint = Path(stop["checkpoint"]) if stop else run / "training/checkpoints/last"
    saved = json.loads((checkpoint / "training_state/training_step.json").read_text())
    if saved["step"] != step:
        raise ValueError(f"Latest checkpoint is at {saved['step']} of {step} updates")
    trained = checkpoint / "pretrained_model"
    with tempfile.TemporaryDirectory(prefix="model-release-", dir=run) as staging:
        folder = Path(staging)
        for path in trained.iterdir():
            if path.suffix == ".safetensors":
                os.link(path, folder / path.name)
            elif path.suffix == ".json":
                data = json.loads(path.read_text())
                if path.name == "config.json":
                    data.update(pretrained_path=None, pretrained_revision=None)
                elif path.name == "train_config.json":
                    data["policy"].update(pretrained_path=source["base_model"],
                                          pretrained_revision=source["base_revision"])
                    data["dataset"]["root"] = None
                    data["output_dir"] = f"outputs/train/{repo.split('/')[1]}"
                (folder / path.name).write_text(json.dumps(data, indent=2) + "\n")
        for filename in ("config.json", "model.safetensors", "train_config.json",
                         "policy_preprocessor.json", "policy_postprocessor.json"):
            if not (folder / filename).is_file():
                raise ValueError(f"Missing checkpoint artifact {filename}")
        (folder / "README.md").write_text(f"""---
library_name: lerobot
pipeline_tag: robotics
base_model: {source['base_model']}
datasets:
- {source['dataset']}
tags:
- act
- imitation-learning
- mujoco
---

# MechArm 270 synthetic apple-picking ACT

This policy was fine-tuned locally on Apple MPS for {step:,} updates, starting from the [original ACT checkpoint](https://huggingface.co/{source['base_model']}/tree/{source['base_revision']}). The task is to pick one apple from the tree and place it in the red basket.

Training used the {source['training_episodes']} training episodes from the [simulation-only dataset](https://huggingface.co/datasets/{source['dataset']}/tree/{source['dataset_revision']}). The remaining {source['held_out_episodes']} episodes were held out. The fine-tune used a batch size of 8, AdamW with learning rate 1e-5 and weight decay 1e-4, seed 1000, and a 100-step action chunk. The data reader used the original per-episode camera streams with clip-local timestamps.

Inputs are a 640×480 standing camera image, six joint angles in degrees, and the pump state. Actions are absolute achieved joint-angle targets and a pump command. Training used trajectory imitation. Closed-loop picking success and physical deployment performance are unmeasured.
""")
        api = HfApi()
        try:
            info = api.model_info(repo, files_metadata=False)
        except RepositoryNotFoundError:
            api.create_repo(repo, repo_type="model", private=True, exist_ok=False)
            info = api.model_info(repo)
        if not info.private:
            raise RuntimeError(f"The model destination {repo} is public")
        existing = {s.rfilename for s in info.siblings}
        if existing - {".gitattributes", "README.md"}:
            raise RuntimeError(f"The destination {repo} already contains model files")
        commit = api.upload_folder(repo_id=repo, repo_type="model", folder_path=folder,
                                   parent_commit=info.sha,
                                   commit_message=f"Fine-tune ACT on simulated apple picks for {step:,} updates")
        receipt = {"url": f"https://huggingface.co/{repo}", "revision": commit.oid, "steps": step}
        (run / "upload_receipt.json").write_text(json.dumps(receipt, indent=2))
        print(receipt["url"], commit.oid)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    publish(parser.parse_args().run.resolve())
