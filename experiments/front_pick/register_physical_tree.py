"""Fit the recorded bare-magnet locations to a qualified Stage 4 tree in arm-base coordinates."""
import argparse
import csv
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "simulation/mecharm"))
sys.path.insert(0, str(ROOT / "station/mecharm"))
from lerobot_robot_mecharm.kinematics import forward_kinematics
from mecharm_twin.photo_station import mount_endpoints_local


def register(station, rows, flange_to_cup_mm):
    tree = station["tree"]
    ex, ey = np.reshape(tree["axes_xy"], (2, 3))
    panel_axes = np.stack((ex, ey, np.cross(ex, ey)))
    base = station["robot_base"]
    yaw = np.deg2rad(base["yaw_deg"])
    c, s = np.cos(yaw), np.sin(yaw)
    world_from_base = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
    modeled = {}
    for mount in tree["mounts"]:
        _, end = mount_endpoints_local(tree, mount)
        world = np.asarray(tree["position_m"]) + panel_axes.T @ end
        modeled[mount["name"]] = (world - base["position_m"]) @ world_from_base * 1000

    samples = {name: [] for name in modeled}
    for row in rows:
        joints = [float(row[f"joint{i}_deg"]) for i in range(1, 7)]
        flange = forward_kinematics(joints)
        tip = flange[:3, 3] * 1000 + flange[:3, 2] * flange_to_cup_mm
        samples[row["mount_id"]].append(tip)
    if set(modeled) != {f"M{i}" for i in range(1, 9)} or not all(samples.values()):
        raise ValueError("Supply the eight named Stage 4 posts and at least one hold for each")

    source = np.stack(list(modeled.values()))
    target = np.stack([np.mean(points, axis=0) for points in samples.values()])
    if not np.isfinite(target).all() or not np.isfinite(source).all():
        raise ValueError("Mount coordinates and measured joints must be finite")
    # Equal weight per mount, even when a mount has extra recorded holds.
    cross = (source - source.mean(axis=0)).T @ (target - target.mean(axis=0))
    u, singular, vt = np.linalg.svd(cross)
    if singular[1] <= np.finfo(float).eps * singular[0]:
        raise ValueError("The matched mounts must span a plane")
    rotation = vt.T @ np.diag([1., 1., np.linalg.det(vt.T @ u.T)]) @ u.T
    translation = target.mean(axis=0) - rotation @ source.mean(axis=0)
    residual = np.linalg.norm(source @ rotation.T + translation - target, axis=1)
    before = np.linalg.norm(source - target, axis=1)
    return {
        "convention": "recorded_base_mm = rotation @ twin_base_mm + translation_mm (board points only)",
        "flange_to_cup_mm": flange_to_cup_mm,
        "rotation": rotation.tolist(),
        "translation_mm": translation.tolist(),
        "rms_before_mm": float(np.sqrt(np.mean(before**2))),
        "rms_fit_mm": float(np.sqrt(np.mean(residual**2))),
        "mounts": {
            name: {
                "holds": len(samples[name]),
                "modeled_post_tip_base_mm": source[i].tolist(),
                "recorded_cup_mean_base_mm": target[i].tolist(),
                "max_hold_distance_to_mean_mm": float(np.linalg.norm(samples[name] - target[i], axis=1).max()),
                "before_mm": float(before[i]),
                "fit_residual_mm": float(residual[i]),
            }
            for i, name in enumerate(modeled)
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("station", type=Path, help="Saved qualification station.json with eight named mounts")
    parser.add_argument("--holds", type=Path, default=ROOT / "data/clean_set_magnet_map_152304/magnet_contact_poses.csv")
    parser.add_argument("--flange-to-cup-mm", type=float, default=93.24,
                        help="Cup tip along flange +Z, using the station tool model by default")
    args = parser.parse_args()
    if not np.isfinite(args.flange_to_cup_mm) or args.flange_to_cup_mm <= 0:
        parser.error("The flange-to-cup distance must be finite and positive")
    with args.holds.open(newline="") as stream:
        report = register(json.loads(args.station.read_text()), csv.DictReader(stream), args.flange_to_cup_mm)
    for name in ("station", "holds"):
        path = getattr(args, name).resolve()
        report[name] = str(path.relative_to(ROOT) if path.is_relative_to(ROOT) else path)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
