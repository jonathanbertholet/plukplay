"""Qualify camera-guided Stage 3 and Stage 4 ACT harvests in MuJoCo."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import ExitStack
from datetime import datetime
import json
from pathlib import Path
import tempfile

import numpy as np
import torch

from basket_variation import BASKET_SHIFTS_MM, shift_baskets
from corrective_status import publish
from evaluate import MechArmTwin, OUT, REFERENCE_MOUNTS, arm_trial, harvest_station
from harvest import fruit_layout
from harvest_batch import batch_seeds, layout_key
from orchard_trials import ContactFootage, suites
from stage1 import CHECKPOINT, fixed_station
from station_registration import CAMERA_HEIGHT_MM, register_station, shift_camera_height
from waypoint_act import WaypointACT


def stage_three_cases():
    pending = set(REFERENCE_MOUNTS)
    cases = []
    for seed in range(20_000, 30_000):
        mount = next(slot for slot, fruit in fruit_layout(seed).items() if fruit == "apple_1")
        if mount in pending:
            cases.append((seed, False))
            pending.remove(mount)
        if not pending:
            return cases
    raise RuntimeError(f"No layout for {sorted(pending)}")


def known_full_layouts(checkpoint):
    _, blocked = suites(contact=True, rim=True)
    mount_names = set(REFERENCE_MOUNTS)

    def collect_layouts(record):
        if isinstance(record, dict):
            layout = record.get("layout")
            if (isinstance(layout, dict) and layout.keys() == mount_names
                and all(isinstance(fruit, str) for fruit in layout.values())):
                blocked.add(layout_key(layout))
            for value in record.values():
                collect_layouts(value)
        elif isinstance(record, list):
            for value in record:
                collect_layouts(value)

    for directory in (OUT/"demos", OUT/"evaluation"):
        for path in directory.rglob("*.json"):
            if path.name in ("result.json", "summary.json", "manifest.json"):
                collect_layouts(json.loads(path.read_text()))
    spec = json.loads((OUT/"policies"/checkpoint/"waypoints.json").read_text())
    for example in spec["examples"]:
        blocked.add(layout_key(fruit_layout(int(Path(example).parent.name))))

    return blocked


def fresh_stage_four_cases(checkpoint, seed):
    """Keep the original mount-pair coverage with unseen fruit-type arrangements."""
    blocked = known_full_layouts(checkpoint)
    cases = []
    for case_seed in batch_seeds(28, seed, blocked):
        i, j = [index for index, fruit in enumerate(fruit_layout(case_seed).values()) if fruit.startswith("apple")]
        reverse = j-i > 4 or (j-i == 4 and i % 2 == 1)
        cases.append((case_seed, reverse))
    return cases, len(blocked)


def station_for(stage, seed, basket_profile=None, station_tolerance=False):
    station, layout = harvest_station(seed, control="adapter")
    baseline, _ = fixed_station()
    station["tree"]["mounts"] = baseline["tree"]["mounts"]
    station.pop("basket_contents", None)
    station["randomization"]["enabled"] = False
    if stage == 3:
        # Keep the Stage 2 apple orientation and add six mounted distractors.
        station["fruits"] = [f for f in station["fruits"] if f["name"] != "apple_2"]
        layout = {mount: fruit if fruit != "apple_2" else None for mount, fruit in layout.items()}
    else:
        rng = np.random.default_rng(seed)
        station["initial_joints_deg"] = (np.array(station["initial_joints_deg"]) + rng.uniform(-4, 4, 6)).tolist()
    if basket_profile:
        shift_baskets(station, basket_profile)
    if station_tolerance:
        shift_camera_height(station, basket_profile)
    return station, layout


def attempt(stage, checkpoint, seed, reverse, folder, contact_recovery, basket_profile, station_tolerance):
    torch.set_num_threads(1)
    cfg = folder/"station.json"
    station, layout = station_for(stage, seed, basket_profile, station_tolerance)
    cfg.write_text(json.dumps(station, indent=2))
    with tempfile.TemporaryDirectory() as model, ExitStack() as stack:
        twin = MechArmTwin(cfg, output=model, seed=seed)
        stack.callback(twin.close)
        camera, plan = register_station(twin) if station_tolerance else (None, None)
        policy = WaypointACT(OUT/"policies"/checkpoint, learned_pump=True, contact_recovery=contact_recovery,
                             plan_transform=plan)
        footage = ContactFootage(twin, folder)
        stack.callback(footage.close)
        result = arm_trial(policy, twin, layout, seed, folder, reverse, single_native=stage == 3,
                           full_harvest=True, camera_mount_input=True, qualify=True,
                           register_image=camera,
                           on_step=lambda: footage.capture(policy.events[-1]["phase"], policy.target_mount, layout))
    result.update(checkpoint_sha256=policy.spec["sha256"], stage=stage, phases=policy.events, reverse=reverse)
    if basket_profile:
        result.update(basket_profile=basket_profile, basket_offsets_mm=BASKET_SHIFTS_MM[basket_profile])
    (folder/"result.json").write_text(json.dumps(result, indent=2))
    return result


def run(stage, checkpoint, workers, seeds, contact_recovery, fresh_seed=None, *, basket_variation=False, repeat_from=None,
        station_tolerance=False):
    metadata = {}
    if fresh_seed is not None:
        cases, excluded = fresh_stage_four_cases(checkpoint, fresh_seed)
        receipt = json.loads((OUT/"policies"/checkpoint/"release_receipt.json").read_text())
        metadata = dict(fresh=True, fresh_seed=fresh_seed, excluded_layouts=excluded, model_revision=receipt["revision"],
                        model_url=receipt["url"])
    elif repeat_from:
        reference = json.loads(repeat_from.read_text())
        spec = json.loads((OUT/"policies"/checkpoint/"waypoints.json").read_text())
        if (reference["stage"] != stage or not reference["fresh"]
            or reference["checkpoint_sha256"] != spec["sha256"] or contact_recovery != reference["contact_recovery"]
            or len(reference["attempts"]) != reference["planned"] or not all(a["success"] for a in reference["attempts"])):
            raise ValueError("Reference must be a complete passing sweep of the same controller")
        cases = []
        for row in reference["attempts"]:
            seed = row["seed"]
            result = json.loads((repeat_from.parent/f"s{seed}"/"result.json").read_text())
            cases.append((seed, result["reverse"]))
        metadata["paired_batch"] = reference["batch"]
        metadata["model_revision"] = reference["model_revision"]
    else:
        cases = stage_three_cases() if stage == 3 else suites(contact=True, rim=True)[0]["heldout"]
    if seeds:
        order = dict(cases)
        cases = [(seed, order.get(seed, False)) for seed in seeds]
    batch = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    group = f"stage{stage}"
    root = OUT/"evaluation"/group/checkpoint/batch
    root.mkdir(parents=True)
    summary = dict(stage=stage, checkpoint=checkpoint, batch=batch, diagnostic=bool(seeds),
                   planned=len(cases), attempts=[], contact_recovery=contact_recovery,
                   basket_variation=basket_variation, station_tolerance=station_tolerance, **metadata)
    print(f"{group} {batch}: {len(cases)} layouts", flush=True)

    def publish_progress():
        publish(group=group, key=batch, record=summary)
        (root/"summary.json").write_text(json.dumps(summary, indent=2))

    with ProcessPoolExecutor(max_workers=workers) as pool:
        jobs = {}
        profiles = tuple(BASKET_SHIFTS_MM)
        for index, (seed, reverse) in enumerate(cases):
            profile = profiles[index % len(profiles)] if basket_variation else None
            folder = root/f"s{seed}"
            folder.mkdir()
            station, layout = station_for(stage, seed, profile, station_tolerance)
            targets = [m for m, f in layout.items() if f and f.startswith("apple")]
            row = dict(actor="ACT", mount=", ".join(targets), seed=seed, status="queued", success=False,
                       layout=layout, reset_deg=station["initial_joints_deg"])
            if profile:
                row.update(basket_profile=profile, basket_offsets_mm=BASKET_SHIFTS_MM[profile])
            if station_tolerance:
                row["camera_height_offset_mm"] = CAMERA_HEIGHT_MM[profile]
            summary["attempts"].append(row)
            jobs[pool.submit(attempt, stage, checkpoint, seed, reverse, folder,
                             contact_recovery, profile, station_tolerance)] = (row, folder)
        publish_progress()
        for job in as_completed(jobs):
            row, folder = jobs[job]
            try:
                result = job.result()
            except Exception as error:
                row["status"] = f"execution error: {error}"
            else:
                summary["checkpoint_sha256"] = result["checkpoint_sha256"]
                row.update(status=result["status"], success=result["success"], selected_mounts=result["selected_mounts"],
                           deposits=result["deposits"], settled_seconds=min((d["settled_s"] for d in result["deposits"]), default=0.),
                           max_write_deg=result["max_write_from_measured_deg"],
                           min_write_interval_s=result["min_write_interval_s"],
                           distractor_motion_mm=result["max_distractor_motion_mm"],
                           contact_recoveries=sum(p.get("contact_recovery", False) for p in result["phases"]),
                           nonapple_picks=result["nonapple_picks"], collected=result["collected_at_end"],
                           angles_deg=[dict(approach_30mm=c.get("approach_30mm"), approach_15mm=c["approach_travel"],
                                            centering=c["front_surface"], wrist=c["cup_axis"])
                                       for c in result["contact_angles_deg"]],
                           seals=[{k: v for k, v in seal.items() if k not in ("contact", "load_trace")}
                                  for seal in result["seal_contacts"]])
                for name in ("rollout.mp4", "cup-contact.mp4"):
                    path = folder/name
                    if path.is_file() and path.stat().st_size > 48:
                        row[name] = "/media/" + str(path.relative_to(OUT))
            publish_progress()
            print(row["seed"], row["mount"], row["status"], row.get("selected_mounts"), flush=True)
    passed = sum(row["success"] for row in summary["attempts"])
    print(f"{group} {batch}: {passed}/{len(cases)}", flush=True)
    return passed == len(cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", type=int, choices=(3, 4))
    parser.add_argument("--checkpoint", default=CHECKPOINT)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--contact-recovery", action=argparse.BooleanOptionalAction,
                        help="Allow one bounded advance along the learned contact approach (default for Stage 4)")
    parser.add_argument("--seeds", type=int, nargs="+", help="Run diagnostic cases from explicit seeds")
    parser.add_argument("--fresh-seed", type=int, help="Preselect one unseen Stage 4 layout for every mount pair")
    parser.add_argument("--basket-variation", action="store_true", help="Alternate two shifted basket placements")
    parser.add_argument("--station-tolerance", action="store_true", help="Shift camera height and apply camera and basket calibration")
    parser.add_argument("--repeat-from", type=Path, help="Repeat the Stage 4 layouts and pick orders from this fresh sweep summary")
    args = parser.parse_args()
    if args.fresh_seed is not None and (args.stage != 4 or args.seeds):
        parser.error("--fresh-seed requires Stage 4 without explicit diagnostic seeds")
    if args.repeat_from and (args.stage != 4 or args.seeds or args.fresh_seed is not None):
        parser.error("--repeat-from requires Stage 4 without explicit or newly sampled seeds")
    if args.station_tolerance and not args.basket_variation:
        parser.error("--station-tolerance requires --basket-variation")
    recovery = args.stage == 4 if args.contact_recovery is None else args.contact_recovery
    raise SystemExit(0 if run(args.stage, args.checkpoint, args.workers, args.seeds, recovery, args.fresh_seed,
                              basket_variation=args.basket_variation, repeat_from=args.repeat_from,
                              station_tolerance=args.station_tolerance) else 1)
