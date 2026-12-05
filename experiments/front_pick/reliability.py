"""Preselect and score whole harvests across all four stages using the LeLab policy driver."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
import hashlib
import itertools
import json
from pathlib import Path
import random
import shutil
import tempfile

import numpy as np
import torch

from basket_variation import shift_baskets
from corrective_status import publish
from device_conditions import OUT, ROOT, run_station
from harvest import REFERENCE_OCCUPANTS, fruit_layout
from harvest_batch import batch_seeds, layout_key
from lelab.stage4 import PLUKPLAY_SCENARIOS, plukplay_checkpoint
from lelab.plukplay_releases import STARTTRIAL1_SCENARIOS
from qualify_orchard import known_full_layouts, station_for
from stage1 import fixed_station
from station_registration import shift_camera_height
from starttrial1_station import configure_station


def reserved_pairs(rng, mounts, blocked):
    """Reserve four new full scenes per pair, exhausting unseen species patterns first."""
    pairs = list(itertools.combinations(mounts, 2))
    available = {}
    for pair in pairs:
        others = [m for m in mounts if m not in pair]
        options = [tuple("apple" if m in pair else "pear" if m in pears else "orange" for m in mounts)
                   for pears in itertools.combinations(others, 3)]
        fresh = [types for types in options if types not in blocked]
        if not fresh:
            raise ValueError(f"No unseen fruit-type arrangement remains for {pair}")
        rng.shuffle(fresh)
        available[pair] = fresh
    for rep in range(4):
        order = pairs.copy()
        rng.shuffle(order)
        for pair in order:
            k = pairs.index(pair)
            species = available[pair][rep % len(available[pair])]
            appearance = ("apple_1", "apple_2")[(rep//2+rep+k) % 2]
            while True:
                seed = rng.getrandbits(32)
                layout = fruit_layout(seed)
                if layout_key(layout) == species and layout[pair[0]] == appearance:
                    yield seed
                    break


def plan(seed, confirmation, selected_stage=None):
    rng = random.Random(seed)
    rows = []
    profiles = (None, "A", "B")
    mounts = sorted(REFERENCE_OCCUPANTS)

    def add(stage, mount, scenario_seed, play, profile, offset, reverse=False, edge=0, closeup=False):
        if selected_stage is not None and selected_stage != stage:
            return
        rows.append(dict(id=f"{len(rows)+1:03}", stage=stage, targets=mount, seed=scenario_seed,
                         play=play, profile=profile, offset=offset, reverse=reverse, edge=edge, closeup=closeup))

    for group in range(6 if confirmation else 1):
        for repeat in range(5):
            add(1, ["M6"], rng.getrandbits(32), (1.5, 1.)[group % 2], profiles[group // 2], 0,
                closeup=confirmation and group == 0 and repeat == 0)
    def single_layout_key(layout):
        return tuple(v.split("_")[0] if v and v != "apple_2" else None for _, v in sorted(layout.items()))

    used = set()
    if confirmation and selected_stage in (None, 3):
        for directory in ("stage3", "reliability"):
            for path in (OUT/"evaluation"/directory).rglob("result.json"):
                layout = json.loads(path.read_text()).get("layout", {})
                if len(layout) == 8 and list(layout.values()).count(None) == 1:
                    used.add(single_layout_key(layout))
    for stage in (2, 3):
        if selected_stage is not None and selected_stage != stage:
            continue
        for rep in range(8 if confirmation else 1):
            for idx, mount in enumerate(mounts):
                s = rng.getrandbits(32)
                if stage == 3:
                    while True:
                        layout = fruit_layout(s)
                        key = single_layout_key(layout)
                        if layout[mount] == "apple_1" and key not in used:
                            used.add(key)
                            break
                        s = rng.getrandbits(32)
                profile = None if rep == 0 else profiles[(rep + idx) % 3]
                add(stage, [mount], s, (1.5, 1.)[(rep+idx) % 2], profile, 0 if rep < 2 else 2,
                    edge={2:-1, 3:1}.get(rep, 0), closeup=confirmation and rep == 3 and mount == "M2")

    if selected_stage not in (None, 4):
        return rows
    blocked = known_full_layouts(PLUKPLAY_SCENARIOS[4])
    seeds = reserved_pairs(rng, mounts, blocked) if confirmation else batch_seeds(28, rng.getrandbits(32), blocked)
    pairs = list(itertools.combinations(mounts, 2))
    for index, s in enumerate(seeds):
        pair = tuple(sorted(m for m, f in fruit_layout(s).items() if f.startswith("apple")))
        rep, k = index // 28, pairs.index(pair)
        add(4, list(pair), s, (1.5, 1.)[(rep//2+k) % 2], profiles[(rep+k) % 3], 4, bool((rep+k) % 2),
            closeup=confirmation and pair == ("M2","M6") and rep == 0)
    return rows


def case_checkpoint(case):
    stage = case["stage"]
    ref = f"plukplay/{STARTTRIAL1_SCENARIOS[stage]}@root" if case.get("starttrial1") else None
    return plukplay_checkpoint(stage, ref)


def simulate(folder, case):
    torch.set_num_threads(1)
    stage, seed, profile = case["stage"], case["seed"], case["profile"]
    if stage <= 2:
        station, layout = fixed_station(case["targets"][0])
    else:
        station, layout = station_for(stage, seed)
    checkpoint = case_checkpoint(case)
    if case.get("starttrial1"):
        configure_station(station, checkpoint, case.get("reset_episode"))
    if (stage != 4 or case.get("starttrial1")) and case["offset"]:
        q = np.array(station["initial_joints_deg"])
        low, high = np.array(station["joint_limits_deg"]).T
        if case.get("edge"):
            reset = np.clip(q + case["edge"] * case["offset"], low, high)
        else:
            reset = np.random.default_rng(seed).uniform(np.maximum(low, q-case["offset"]),
                                                       np.minimum(high, q+case["offset"]))
        station["initial_joints_deg"] = reset.tolist()
        if case.get("starttrial1"):
            station["observation_joints_deg"] = reset.tolist()
    if profile:
        shift_baskets(station, profile)
        shift_camera_height(station, profile)
    result = run_station(folder, seed, station, layout, checkpoint, case["play"],
                         case["play"], "instrumented", reverse=case["reverse"],
                         single=stage < 4, registered=bool(profile or case.get("starttrial1")), closeup=case.get("closeup", False),
                         contact_trim=case.get("contact_trim"))
    (folder / "result.json").write_text(json.dumps(result, indent=2))
    return dict(status=result["status"], success=result["success"], layout=layout, selected=result["selected_mounts"],
                deposits=len(result["deposits"]), angles=result["contact_angles_deg"], phase=result["last_phase"],
                rim_ms=[1000*s["duration_s"] for s in result["seal_contacts"]],
                settled_s=[d["settled_s"] for d in result["deposits"]],
                reset=station["initial_joints_deg"], replay="/media/"+str((folder/"rollout.mp4").relative_to(OUT)))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def campaign(cases, workers, label):
    base = OUT / "evaluation/reliability"
    base.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=base))
    (folder/"manifest.json").write_text(json.dumps(cases, indent=2))
    sources = [Path(__file__).with_name(name) for name in (
        "reliability.py", "waypoint_act.py", "evaluate.py", "device_conditions.py", "station_registration.py",
        "qualify_orchard.py", "basket_variation.py", "stage1.py", "orchard_trials.py")]
    if any(c.get("starttrial1") for c in cases):
        sources.extend([Path(__file__).with_name("starttrial1_station.py"), ROOT/"simulation/mecharm/harvest.py"])
    sources.extend([ROOT/"station/lelab/lelab/stage4.py", ROOT/"station/lelab/lelab/plukplay_releases.py",
                    ROOT/"simulation/mecharm/harvest_batch.py"])
    driver = ROOT/"station/mecharm/lerobot_robot_mecharm"
    sources.extend(driver/name for name in ("waypoint.py", "config.py", "pick_feedback.py", "mecharm270.py"))
    (folder/"runtime").mkdir()
    for path in sources:
        shutil.copy2(path, folder/"runtime"/path.name)
    models = {}
    for stage in sorted({c["stage"] for c in cases}):
        releases = {case_checkpoint(c) for c in cases if c["stage"] == stage}
        if len(releases) != 1:
            raise ValueError(f"Choose one Stage {stage} release per campaign")
        ck = releases.pop()
        receipt = json.loads((ck/"release_receipt.json").read_text())
        sha = digest(ck/"model.safetensors")
        if sha != receipt["checkpoint_sha256"]:
            raise ValueError(f"{ck.name} weights differ from release receipt")
        models[stage] = dict(repo="plukplay/"+ck.name, revision=receipt.get("revision"), weights=sha,
                             waypoints=digest(ck/"waypoints.json"))
    rows = [dict(case, status="queued", success=False) for case in cases]
    summary = dict(batch=folder.name, label=label, models=models, attempts=rows)

    def update():
        tmp = folder/"summary.tmp"
        tmp.write_text(json.dumps(summary, indent=2, allow_nan=False))
        tmp.replace(folder/"summary.json")
        publish(group="reliability", key=folder.name, record=summary)

    update()
    print(f"{folder}  {len(rows)} attempts", flush=True)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        pending = {}
        for row in rows:
            dest = folder/row["id"]
            dest.mkdir()
            pending[pool.submit(simulate, dest, dict(row))] = row
        for job in as_completed(pending):
            row = pending[job]
            try:
                row.update(job.result())
            except Exception as error:
                row.update(status="execution error: "+str(error))
            print(row["id"], row["stage"], row["targets"], row["status"], flush=True)
            update()
    return all(r["success"] for r in rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=["development","confirmation"], default="development")
    parser.add_argument("--seed", type=int, default=20261204)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--repeat", type=Path, help="Summary with the exact settings to repeat")
    parser.add_argument("--failed-only", action="store_true")
    parser.add_argument("--starttrial1", action="store_true", help="Use the December 4 calibrated releases")
    parser.add_argument("--stage", type=int, choices=range(1, 5), help="Select one stage")
    parser.add_argument("--reset-episode", type=int, choices=range(10),
                        help="Base the calibrated reset on one measured episode (default: frame-zero mean)")
    args = parser.parse_args()
    if args.repeat:
        rows = json.loads(args.repeat.read_text())["attempts"]
        keys = ("id","stage","targets","seed","play","profile","offset","reverse")
        cases = [{**{k:r[k] for k in keys}, "edge":r.get("edge",0), "closeup":r.get("closeup",False),
                  **{k:r[k] for k in ("starttrial1","reset_episode") if k in r},
                  **({"contact_trim":r["contact_trim"]} if "contact_trim" in r else {})}
                 for r in rows if not args.failed_only or not r["success"]]
        label = "Paired rerun of "+args.repeat.parent.name
    else:
        cases = plan(args.seed, args.suite=="confirmation", args.stage)
        label = f"{args.suite.capitalize()} · seed {args.seed}"
    if args.stage:
        cases = [c for c in cases if c["stage"] == args.stage]
    if args.starttrial1:
        for case in cases:
            case["starttrial1"] = True
            if not args.repeat and args.suite == "development":
                case["offset"] = 0
    if args.reset_episode is not None:
        if not all(c.get("starttrial1") for c in cases):
            parser.error("--reset-episode requires a starttrial1 release")
        for case in cases:
            case["reset_episode"] = args.reset_episode
    if any(c.get("starttrial1") for c in cases):
        label = "Recorded start · " + label
    if not cases:
        parser.error("No attempts selected")
    raise SystemExit(0 if campaign(cases, args.workers, label) else 1)
