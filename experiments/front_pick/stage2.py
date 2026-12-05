"""Measure camera-guided single-apple picks across the eight calibrated mounts."""
import argparse
from datetime import datetime
import json
import math

import numpy as np
import torch

from basket_variation import BASKET_SHIFTS_MM, shift_baskets
from corrective_status import publish
from evaluate import REFERENCE_MOUNTS
from stage1 import CHECKPOINT, OUT, fixed_station, run_attempt
from station_registration import shift_camera_height


def run(live, *, max_reset_offset_deg=0., seed=20261203, basket_variation=False, station_tolerance=False):
    torch.set_num_threads(1)
    # Interleave lower and upper mounts in a fixed order for repeatable comparisons.
    mounts = ("M3", "M7", "M1", "M5", "M8", "M2", "M6", "M4")
    batch = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    root = OUT/"evaluation/stage2"/CHECKPOINT/batch
    root.mkdir(parents=True)
    rng = np.random.default_rng(seed)
    summary = dict(batch=batch, checkpoint=CHECKPOINT, mounts=mounts, apple="apple_1",
                   reset_deg=fixed_station()[0]["initial_joints_deg"], attempts=[],
                   max_reset_offset_deg=max_reset_offset_deg, reset_seed=seed, resets={},
                   basket_variation=basket_variation, station_tolerance=station_tolerance)
    print(f"Stage 2 session {batch}", flush=True)

    profiles = tuple(BASKET_SHIFTS_MM)
    for index, mount in enumerate(mounts):
        station, layout = fixed_station(mount)
        profile = profiles[index % len(profiles)] if basket_variation else None
        offsets = shift_baskets(station, profile) if profile else {}
        camera_offset = shift_camera_height(station, profile) if station_tolerance else 0
        nominal = np.asarray(station["initial_joints_deg"])
        lower, upper = np.asarray(station["joint_limits_deg"]).T
        reset = rng.uniform(np.maximum(lower, nominal-max_reset_offset_deg),
                            np.minimum(upper, nominal+max_reset_offset_deg))
        station["initial_joints_deg"] = reset.tolist()
        summary["resets"][mount] = dict(joints_deg=reset.tolist(), offset_deg=(reset-nominal).tolist())
        cfg = root/mount/"station.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps(station, indent=2))
        for actor in ("Teacher", "ACT"):
            folder = cfg.parent/actor.lower()
            folder.mkdir()
            row = dict(actor=actor, mount=mount, success=False)
            if profile:
                row.update(basket_profile=profile, basket_offsets_mm=offsets)
            if station_tolerance:
                row["camera_height_offset_mm"] = camera_offset
            summary["attempts"].append(row)

            def progress(status):
                row["status"] = status
                publish(group="stage2", key=batch, record=summary)
                (root/"summary.json").write_text(json.dumps(summary, indent=2))

            progress("starting")
            try:
                result = run_attempt(cfg, layout, folder, actor, progress,
                                     live and mount == live and actor == "ACT", camera_select=True,
                                     station_tolerance=station_tolerance)
            except Exception as error:
                progress(f"execution error: {error}")
                raise
            (folder/"result.json").write_text(json.dumps(result, indent=2))
            row.update(success=result["success"], checks=result["checks"], angles_deg=result["angles_deg"],
                       release_offset_mm=result["release_offset_mm"], settled_seconds=result["settled_seconds"],
                       seals=[{k: v for k, v in seal.items() if k not in ("contact", "load_trace")}
                              for seal in result["seals"]])
            policy_result = folder/"policy-result.json"
            if policy_result.is_file():
                policy = json.loads(policy_result.read_text())
                row["camera_mounts"] = policy["selected_mounts"]
                summary["checkpoint_sha256"] = policy["checkpoint"]
            for filename in ("cup-contact.mp4", "rollout.mp4"):
                path = folder/filename
                if path.is_file() and path.stat().st_size > 48:
                    row[filename] = "/media/" + str(path.relative_to(OUT))
            progress(result["status"])
            print(mount, actor, row["status"], row.get("camera_mounts", ""), flush=True)

    return all(a["success"] for a in summary["attempts"] if a["actor"] == "ACT")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", choices=REFERENCE_MOUNTS, help="Show ACT at this mount in native MuJoCo")
    parser.add_argument("--max-reset-offset-deg", type=float, default=0.,
                        help="Sample one paired starting pose per mount within this offset of the nominal pose")
    parser.add_argument("--seed", type=int, default=20261203, help="Seed for sampling starting joint angles")
    parser.add_argument("--basket-variation", action="store_true", help="Alternate two shifted basket placements")
    parser.add_argument("--station-tolerance", action="store_true", help="Shift camera height and apply camera and basket calibration")
    args = parser.parse_args()
    if not math.isfinite(args.max_reset_offset_deg) or args.max_reset_offset_deg < 0:
        parser.error("--max-reset-offset-deg must be finite and nonnegative")
    if args.seed < 0:
        parser.error("--seed must be nonnegative")
    if args.station_tolerance and not args.basket_variation:
        parser.error("--station-tolerance requires --basket-variation")
    raise SystemExit(0 if run(args.live, max_reset_offset_deg=args.max_reset_offset_deg, seed=args.seed,
                              basket_variation=args.basket_variation, station_tolerance=args.station_tolerance) else 1)
