"""Identify the four published waypoint releases without importing the ACT runtime."""
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

WORKSPACE = Path(__file__).resolve().parents[3]
PLUKPLAY_SCENARIOS = {
    1: "scenario-1-m6-sim-v1",
    2: "scenario-2-eight-mount-sim-v1",
    3: "scenario-3-fruit-selection-sim-v1",
    4: "scenario-4-sequential-harvest-sim-v1",
}
STARTTRIAL1_SCENARIOS = {
    stage: slug.removesuffix("sim-v1") + "starttrial1-20261204-v1"
    for stage, slug in PLUKPLAY_SCENARIOS.items()
}
RELEASE_STAGES = {slug: stage for family in (PLUKPLAY_SCENARIOS, STARTTRIAL1_SCENARIOS)
                  for stage, slug in family.items()}
ReleaseProfile = Literal["sim", "starttrial1"]


def release_ref(stage, profile: ReleaseProfile):
    family = STARTTRIAL1_SCENARIOS if profile == "starttrial1" else PLUKPLAY_SCENARIOS
    return f"plukplay/{family[stage]}@root"


def plukplay_checkpoint(scenario, path=None):
    if path and str(path).startswith("plukplay/") and str(path).endswith("@root"):
        slug = str(path)[len("plukplay/"):-len("@root")]
        if RELEASE_STAGES.get(slug) != scenario:
            raise ValueError(f"{path} does not identify a Stage {scenario} release")
        path = WORKSPACE / "data/front_pick_act/policies" / slug
    checkpoint = Path(path) if path else WORKSPACE / "data/front_pick_act/policies" / PLUKPLAY_SCENARIOS[scenario]
    missing = [name for name in ("config.json", "model.safetensors", "waypoints.json")
               if not (checkpoint / name).is_file()]
    if missing:
        raise FileNotFoundError(f"Restore {', '.join(missing)} in {checkpoint} to load this release")
    return checkpoint


def plukplay_scenario(ref: str):
    for name, number in RELEASE_STAGES.items():
        if ref == f"plukplay/{name}@root":
            return number
    path = Path(ref)
    if not path.is_absolute() or not path.is_dir():
        return None
    path = path.resolve()
    for name, number in RELEASE_STAGES.items():
        if path == WORKSPACE / "data/front_pick_act/policies" / name:
            return number
        if path.parent.name == "snapshots" and path.parent.parent.name == f"models--plukplay--{name}":
            return number
    try:
        receipt = json.loads((path / "release_receipt.json").read_text())
    except (OSError, ValueError):
        return None
    if isinstance(receipt, dict):
        for name, number in RELEASE_STAGES.items():
            if receipt.get("url") == f"https://huggingface.co/plukplay/{name}":
                return number
    return None


def training_pose_profile(scenario, checkpoint):
    profile_file = WORKSPACE / "IMECHackathon2026/configs/starttrial1-m6.json"
    station_file = checkpoint / "recorded-station.json"
    if scenario != 1 or not profile_file.is_file() or not station_file.is_file():
        return None
    profile = json.loads(profile_file.read_text())
    station = json.loads(station_file.read_text())
    source = profile["start_recording"]
    if (station.get("dataset"), station.get("revision")) != (source["dataset"], source["revision"]):
        return None
    return profile


class PlukPlayOptions(BaseModel):
    mode: Literal["step", "approach", "run", "supervised"]
    registered_tree_confirmed: bool = False
    mount_pixels: dict[str, tuple[float, float]] | None = None
    same_camera_setup: bool = False
    use_training_poses: bool = False
    poses: dict[str, list[float]] = Field(default_factory=dict)
    feedback: str | None = None
    j1_deadband_deg: float = Field(default=0., ge=0., le=1.5)
