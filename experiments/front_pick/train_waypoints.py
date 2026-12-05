"""Fit ACT's waypoint head to successful on-policy teacher interventions."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import numpy as np
from safetensors.torch import load_file
import torch
from lerobot.configs import PreTrainedConfig
from lerobot.configs.types import FeatureType, PolicyFeature
from lerobot.policies.act.modeling_act import ACTPolicy
from lerobot.utils.constants import OBS_ENV_STATE, OBS_STATE

from corrective_status import publish
from policy import OUT
from waypoint_act import mount_input, slot_input, appearance_feature
from PIL import Image


def train(name, mount=None, seeds=None, historical_pump=False, orchard=False, verified_contact=False):
    torch.manual_seed(2026)
    torch.set_num_threads(3)
    records=[]
    source_demos = "native_pump" if historical_pump else "corrective"
    paths = (OUT/"demos"/("rim_feedback" if verified_contact else "orchard")).glob("*/M*.json") if orchard else (OUT/"demos"/source_demos).glob("s*/result.json")
    for p in sorted(paths):
        row=json.loads(p.read_text())
        if row["success"] and (mount is None or row["mount"] == mount) and (seeds is None or row["seed"] in seeds):
            records.append((p,row))
    if not records:
        raise ValueError("No successful teacher recoveries")
    phases=[w["phase"] for w in records[0][1]["waypoints"]]
    if orchard and (len(records)!=(32 if verified_contact else 16) or len({(r["mount"],r["slot"]) for _,r in records})!=16):
        raise ValueError("Both deposit positions are required for every mount")
    end = phases[:-1] if orchard and phases[-1]=="observe" else phases
    if end[-3:]!=["release","withdraw","settle"] or phases.count("release")!=1:
        raise ValueError(f"Incomplete release labels: {phases}")
    xs,ys=[],[]
    for _,r in records:
        if [w["phase"] for w in r["waypoints"]]!=phases:
            raise ValueError(f"Inconsistent labels in {r['mount']}")
        if not historical_pump and any(bool(w["pump"])!=(w["phase"] not in ("release","withdraw")) for w in r["waypoints"]):
            raise ValueError("Teacher pump window inconsistent")
        mount_feature=mount_input(r["target_px"])
        xs.append(slot_input(mount_feature,r["slot"]) if orchard else mount_feature)
        labels = [np.r_[np.array(w["joint_deg"])/90,np.array(w["bias_deg"])/2] for w in r["waypoints"]]
        if historical_pump:
            labels = [np.r_[v, w["pump"]] for v, w in zip(labels,r["waypoints"],strict=True)]
        ys.append(labels)
    templates={}
    appearances=["apple_1","apple_2"]
    if verified_contact:
        grouped={}
        for (path,r),input_row,labels in zip(records,xs,ys,strict=True):
            key=(r["mount"],r["slot"])
            grouped.setdefault(key,{})[r["appearance"]]=(input_row,labels)
            rgb=np.asarray(Image.open(path.with_name(r["mount"]+"-scan.png")).convert("RGB"))
            templates.setdefault(r["mount"],{}).setdefault(r["appearance"],[]).append(
                appearance_feature(rgb,r["mount"]).round(4).tolist())
        xs,ys=[],[]
        for key,d in sorted(grouped.items()):
            xs.append(d[appearances[0]][0])
            ys.append(np.concatenate([d[a][1] for a in appearances],axis=-1))
    x,y=torch.tensor(np.array(xs)),torch.tensor(np.array(ys),dtype=torch.float32)
    # LeRobot uses OBS_STATE to allocate its zero latent even for an env-only encoder.
    batch = {OBS_ENV_STATE:x, OBS_STATE:x.new_empty(len(x),0)}
    source=OUT/"policies/mixed/05000"
    cfg=PreTrainedConfig.from_pretrained(source)
    cfg.input_features={OBS_ENV_STATE:PolicyFeature(FeatureType.ENV,(x.shape[-1],))}
    cfg.output_features["action"].shape=(y.shape[-1],)
    cfg.device="cpu"
    cfg.chunk_size=cfg.n_action_steps=len(phases)
    cfg.dropout=0.
    net=ACTPolicy(cfg).eval()
    shared=load_file(str(source/"model.safetensors"))
    shared["model.decoder_pos_embed.weight"]=shared["model.decoder_pos_embed.weight"][:len(phases)]
    loaded={k:v for k,v in shared.items() if k in net.state_dict() and v.shape==net.state_dict()[k].shape}
    net.load_state_dict(loaded,strict=False)
    # Fit the new visual-target projection and query embeddings through the transformer.
    # A final linear least-squares fit uses the same training labels at full resolution.
    net.requires_grad_(False)
    for layer in (net.model.encoder_env_state_input_proj,net.model.decoder_pos_embed,net.model.action_head):
        layer.requires_grad_(True)
    optim=torch.optim.AdamW([p for p in net.parameters() if p.requires_grad],lr=4e-4)
    for _ in range(80):
        pred=net.model(batch)[0]
        loss=(pred-y).square().mean()
        optim.zero_grad()
        loss.backward()
        optim.step()
    hidden=[]
    hook=net.model.action_head.register_forward_pre_hook(lambda module,args:hidden.append(args[0].detach()))
    with torch.no_grad():
        net.model(batch)
        hook.remove()
        h=hidden[0].reshape(-1,cfg.dim_model).double()
        design=torch.column_stack((h,torch.ones(len(h),dtype=h.dtype)))
        coeff=torch.linalg.lstsq(design,y.reshape(-1,y.shape[-1]).double(),rcond=1e-8,driver="gelsd").solution.float()
        net.model.action_head.weight.copy_(coeff[:-1].T)
        net.model.action_head.bias.copy_(coeff[-1])
        err=(net.model(batch)[0]-y).abs()
    dest=OUT/"policies"/name
    if dest.exists():
        raise FileExistsError(dest)
    spec=dict(version=2 if historical_pump else 1,phases=phases,release_stage=phases.index("release"),source_checkpoint="mixed/05000",
              retained_tensors=len(loaded),gradient_updates=80,head_fit="least squares on training decoder features",
              examples=[str(p.relative_to(OUT)) for p,_ in records],mounts=sorted({r["mount"] for _,r in records}),
              max_train_joint_error_deg=float(err[:,:,:6].max()*90),max_train_bias_error_deg=float(err[:,:,6:12].max()*2),
              inputs="one-hot mount from filtered camera detection; servo reads encoders at 0.3 s",
              output="absolute joint goal and expected joint holding bias per waypoint; deterministic basket release",
              use="single apple, calibrated fixed board, empty target basket")
    if historical_pump:
        spec.update(output="six absolute angle goals, six hold offsets and pump probability per waypoint",
                    max_train_pump_error=float(err[:,:,12].max()))
    if verified_contact:
        spec.update(seal_model="100 ms of loaded annular rim contact",require_seal_feedback=True,appearances=appearances,
                    appearance_templates=templates)
        shaped=err.reshape(len(x),len(phases),2,13)
        spec.update(max_train_joint_error_deg=float(shaped[:,:,:,:6].max()*90),
                    max_train_bias_error_deg=float(shaped[:,:,:,6:12].max()*2),
                    max_train_pump_error=float(shaped[:,:,:,12].max()))
    if orchard:
        spec.update(version=3, inputs="detected mount and deposit ordinal; encoder feedback",
                    use="two consecutive front picks on the eight-mount board; initially empty red basket")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        path=Path(tmp)/"checkpoint"
        net.save_pretrained(path)
        spec["sha256"]=hashlib.sha256((path/"model.safetensors").read_bytes()).hexdigest()
        (path/"waypoints.json").write_text(json.dumps(spec,indent=2))
        path.rename(dest)
    print(json.dumps({k:v for k,v in spec.items() if k!="appearance_templates"}),flush=True)
    publish(f"Trained waypoint ACT on {len(records)} verified teacher handovers. Ready for independent twin trials.",
            "training",name,{k:v for k,v in spec.items() if k!="appearance_templates"})


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--name",required=True)
    p.add_argument("--mount")
    p.add_argument("--seeds",type=int,nargs="+",help="Include only these demonstration layouts")
    p.add_argument("--historical-pump",action="store_true",help="Rebuild an archived checkpoint with learned pump labels")
    p.add_argument("--orchard",action="store_true",help="Train learned pump and both sequential basket slots")
    p.add_argument("--verified-contact",action="store_true")
    args=p.parse_args()
    train(args.name,args.mount,args.seeds,args.historical_pump or args.orchard or args.verified_contact,args.orchard or args.verified_contact,args.verified_contact)
