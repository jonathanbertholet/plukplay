"""Derive the supervised M6 station poses from reviewed physical demonstrations."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "station/mecharm"))
from lerobot_robot_mecharm.kinematics import forward_kinematics, solve_cartesian_step
from lerobot_robot_mecharm.mecharm270 import JOINT_KEYS, JOINT_LIMITS
from lerobot_robot_mecharm.tree_boundary import require_tree_clearance

START = "jonathanb582/starttrial1_20261204_091602"
PAIRS = "jonathanb582/set_clean_20261203_131039"


def episode(path, number):
    info = json.loads((path / "meta/info.json").read_text())
    if info["fps"] != 30 or info["features"]["observation.state"]["names"] != [*JOINT_KEYS, "pump"]:
        raise ValueError(f"Unexpected recording format at {path}")
    table = pq.read_table(path / "data", filters=[("episode_index", "=", number)],
                          columns=["frame_index", "observation.state"]).sort_by("frame_index")
    if table["frame_index"].to_pylist() != list(range(len(table))):
        raise ValueError(f"Missing or duplicated frames in episode {number}")
    return np.array(table["observation.state"].to_pylist(), dtype=float)


def cup_mm(joints, length):
    transform = forward_kinematics(joints)
    return 1000 * transform[:3, 3] + length * transform[:3, 2]


def held_pose(states, first, last):
    samples = states[first:last + 1]
    if len(samples) != last - first + 1 or not np.all(samples[:, 6] == 1):
        raise ValueError("Reviewed contact interval is missing or the pump was off")
    joints = samples[:, :6]
    index = np.argmin(np.linalg.norm(joints - np.median(joints, axis=0), axis=1))
    return joints[index], int(first + index)


def derive(start, pairs):
    board = json.loads((ROOT / "simulation/mecharm/reference/physical_tree_registration.json").read_text())
    length = board["flange_to_cup_mm"]
    points = np.array([m["recorded_cup_mean_base_mm"] for m in board["mounts"].values()])
    outward = np.linalg.svd(points - points.mean(axis=0))[2][-1]
    if outward @ points.mean(axis=0) > 0:
        outward = -outward

    observations = []
    offsets = []
    for number, at_m3, at_m6 in [(8, (352, 358), (531, 537)), (11, (326, 330), (564, 569))]:
        states = episode(pairs, number)
        m3, f3 = held_pose(states, *at_m3)
        m6, f6 = held_pose(states, *at_m6)
        offset = cup_mm(m6, length) - cup_mm(m3, length)
        offsets.append(offset)
        observations.append(dict(episode=number, m3_frame=f3, m6_frame=f6,
                                 displacement_mm=offset.round(3).tolist()))
    offset = np.mean(offsets, axis=0)

    # This episode shows the apple still at M3 during the steady hold, then
    # on the cup during transfer and inside the red basket after pump-off.
    states = episode(start, 7)
    m3, reference = held_pose(states, 442, 480)
    falling = np.flatnonzero(np.diff(states[:, 6]) == -1) + 1
    if falling.tolist() != [723] or not np.all(states[[605, 660, 722], 6] == 1):
        raise ValueError("The reviewed transfer or red-basket release has changed")
    contact = solve_cartesian_step(m3, offset)
    if contact is None:
        raise ValueError("The M6 target is outside the inverse kinematics solution")
    poses = {}
    for label, distance in [("M6.approach", 30), ("M6.align_far", 20), ("M6.align_near", 10)]:
        pose = solve_cartesian_step(contact, distance * outward)
        if pose is None:
            raise ValueError(f"{label} is outside the inverse kinematics solution")
        poses[label] = pose
    poses.update({"M6.contact": contact, "carry.clear": states[605, :6],
                  "carry.above_basket": states[660, :6], "drop.1": states[722, :6]})
    limits = np.array(JOINT_LIMITS)
    for label, angles in poses.items():
        q = np.round(angles, 4)
        if not np.isfinite(q).all() or np.any(q < limits[:, 0]) or np.any(q > limits[:, 1]):
            raise ValueError(f"{label} is outside the physical joint limits")
        require_tree_clearance(q)
        poses[label] = q.tolist()
    return dict(
        profile="starttrial1-m6", joint_order=list(JOINT_KEYS), units="degrees", poses=poses,
        start_recording=dict(dataset=START, revision="a9bbf8dde45f466c0175ab37f563a53bcf37c537",
                             episode=7, source_mount="M3", source_contact_frame=reference,
                             carry_frames=[605, 660], release_pose_frame=722, pump_off_frame=723),
        mount_transfer=dict(dataset=PAIRS, revision="84fb01f73d81f5b30b9c0b4b5b0a14fbc5fcaeb5",
                            measured_pairs=observations, mean_displacement_mm=offset.round(3).tolist(),
                            difference_between_pairs_mm=round(float(np.linalg.norm(offsets[0]-offsets[1])), 3)),
        source_feature="observation.state", tool_length_mm=length, front_standoff_mm=30,
        board_outward_unit_vector=outward.round(7).tolist(),
        method="Transfer the mean within-episode M3-to-M6 cup displacement to the recorded M3 hold, "
               "retaining the cup pointing direction. Retract along the measured board normal for standoff.",
        assumptions="Board orientation relative to the arm matches the paired recordings. "
                    "The red basket and arm base match starttrial1. Loaded M6 contact is estimated.",
        source_parquet_sha256={
            p.name: {str(f.relative_to(p)): hashlib.sha256(f.read_bytes()).hexdigest()
                     for f in sorted((p / "data").glob("*/*.parquet"))}
            for p in (start, pairs)},
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("starttrial1", type=Path)
    parser.add_argument("set_clean", type=Path)
    args = parser.parse_args()
    print(json.dumps(derive(args.starttrial1, args.set_clean), indent=2, allow_nan=False))
