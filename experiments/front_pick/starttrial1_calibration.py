"""Extract the encoder reset and register the board in the December 4 standing-camera clip."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import cv2
import numpy as np
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "station/mecharm"))
sys.path.insert(0, str(ROOT / "simulation/mecharm"))
from lerobot_robot_mecharm.kinematics import forward_kinematics
from harvest import REFERENCE_OCCUPANTS
from mecharm_twin.model import camera_axes, load_station

DATASET = "jonathanb582/starttrial1_20261204_091602"
REVISION = "a9bbf8dde45f466c0175ab37f563a53bcf37c537"
REFERENCE = ROOT / "data/clean_set_magnet_map_152304/magnet_selection.png"
# Centers of the eight labeled dots in the left (bare-board) panel of this PNG.
DOTS = dict(M1=[455,346], M2=[486,262], M3=[399,182], M4=[335,163],
            M5=[282,272], M6=[260,170], M7=[223,246], M8=[219,353])


def register_board(frames):
    source = cv2.imread(str(REFERENCE), cv2.IMREAD_GRAYSCALE)
    if source is None or source.shape != (565, 1260):
        raise ValueError(f"Expected the original labeled calibration image at {REFERENCE}")
    mask = np.zeros_like(source)
    board = [[196,188],[272,92],[428,92],[559,169],[541,379],[411,446],
             [408,516],[317,516],[297,442],[195,403],[169,329]]
    cv2.fillConvexPoly(mask, np.int32(board), 255)
    sift = cv2.SIFT_create(contrastThreshold=.015)
    key, desc = sift.detectAndCompute(source, mask)
    dots = np.float32(list(DOTS.values())).reshape(-1, 1, 2)
    coords, fits = [], []
    for episode, frame in frames:
        other, target = sift.detectAndCompute(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), None)
        pairs = [m for m,n in cv2.BFMatcher().knnMatch(desc, target, k=2) if m.distance < .72*n.distance]
        a = np.float32([key[m.queryIdx].pt for m in pairs])
        b = np.float32([other[m.trainIdx].pt for m in pairs])
        warp, inliers = cv2.findHomography(a, b, cv2.RANSAC, 2.)
        if warp is None or np.count_nonzero(inliers) < 20:
            raise ValueError(f"Insufficient board artwork matches in episode {episode}")
        error = np.linalg.norm(cv2.perspectiveTransform(a[:, None], warp)[:, 0] - b, axis=1)
        fits.append(dict(episode=episode, inliers=int(inliers.sum()),
                         median_inlier_error_px=round(float(np.median(error[inliers.ravel() > 0])), 2)))
        coords.append(cv2.perspectiveTransform(dots, warp)[:, 0])
    return dict(zip(DOTS, np.median(coords, axis=0).astype(float).round(2).tolist())), fits


def estimate_twin_camera(pixels):
    station = load_station()
    camera = station["camera"]
    centers = {f["name"]: f["position_m"] for f in station["fruits"]}
    xyz = np.float64([centers[REFERENCE_OCCUPANTS[m]] for m in pixels])
    uv = np.float64(list(pixels.values()))
    fx, fy, cx, cy = camera["intrinsics_fx_fy_cx_cy"]
    intrinsics = np.array([[fx, 0, cx], [0, fy, cy], [0, 0, 1.]])
    origin = np.array(camera["position_m"])
    right, up = camera_axes(origin, camera["look_at_m"], camera["up_world"]).reshape(2, 3)
    rotation = np.stack((right, -up, -np.cross(right, up)))
    ok, r, t = cv2.solvePnP(xyz, uv, intrinsics, None, cv2.Rodrigues(rotation)[0],
                            (-rotation @ origin).reshape(3, 1), useExtrinsicGuess=True)
    rotation = cv2.Rodrigues(r)[0]
    if not ok or ((xyz @ rotation.T + t.ravel())[:, 2] <= 0).any():
        raise ValueError("Board-to-camera fit failed")
    origin = -rotation.T @ t.ravel()
    residual = cv2.projectPoints(xyz, r, t, intrinsics, None)[0][:, 0] - uv
    return dict(position_m=origin.tolist(), look_at_m=(origin+.3*rotation[2]).tolist(),
                up_world=(-rotation[1]).tolist()), float(np.sqrt(np.mean(np.sum(residual**2, axis=1))))


def extract(dataset):
    info = json.loads((dataset / "meta/info.json").read_text())
    names = [f"joint{i}.pos" for i in range(1, 7)] + ["pump"]
    if info["features"]["observation.state"]["names"] != names or info["fps"] != 30:
        raise ValueError("Expected the MechArm six-encoder and pump observation at 30 Hz")
    states = pq.read_table(dataset / "data", columns=["episode_index", "frame_index", "observation.state"],
                           filters=[("frame_index", "=", 0)]).to_pylist()
    episodes = {r["episode_index"]: r for r in pq.read_table(dataset / "meta/episodes").to_pylist()}
    if set(episodes) != {r["episode_index"] for r in states} or len(states) != len(episodes):
        raise ValueError("Expected exactly one frame zero from every episode")
    starts, frames = {}, []
    limits = np.array(load_station()["joint_limits_deg"])
    video_key = "videos/observation.images.standing_cam"
    for row in sorted(states, key=lambda x: x["episode_index"]):
        i = row["episode_index"]
        state = np.array(row["observation.state"], dtype=float)
        if (state.shape != (7,) or not np.isfinite(state).all() or state[6] != 0
                or np.any(state[:6] < limits[:, 0]) or np.any(state[:6] > limits[:, 1])):
            raise ValueError(f"Unusable measured reset in episode {i}")
        starts[str(i)] = state[:6].round(2).tolist()
        episode = episodes[i]
        video = dataset / video_key / ("chunk-%03d/file-%03d.mp4" % (
            episode[video_key+"/chunk_index"], episode[video_key+"/file_index"]))
        cap = cv2.VideoCapture(str(video))
        try:
            cap.set(cv2.CAP_PROP_POS_FRAMES, round(episode[video_key+"/from_timestamp"] * info["fps"]))
            ok, frame = cap.read()
            if not ok:
                raise ValueError(f"Missing first standing-camera frame in episode {i}")
            frames.append((i, frame))
        finally:
            cap.release()
    mean = np.mean(list(starts.values()), axis=0).round(5)
    flange = forward_kinematics(mean)
    tool_mm = 93.24
    pixels, fits = register_board(frames)
    camera, rms = estimate_twin_camera(pixels)
    return dict(dataset=DATASET, revision=REVISION, feature="observation.state", joint_order=names[:6],
                frame_index=0, reducer="arithmetic mean, equal weight per episode", pump=False,
                nominal_joints_deg=mean.tolist(), episode_joints_deg=starts,
                fk_at_nominal=dict(frame="arm base", flange_mm=(1000*flange[:3, 3]).round(2).tolist(),
                                   cup_tip_mm=(1000*flange[:3, 3]+tool_mm*flange[:3, 2]).round(2).tolist(),
                                   flange_to_cup_mm=tool_mm, source="URDF forward kinematics"),
                mount_pixels=pixels, registration=dict(reference=str(REFERENCE.relative_to(ROOT)),
                    reference_sha256=hashlib.sha256(REFERENCE.read_bytes()).hexdigest(),
                    reference_dots_px=DOTS, fits=fits, method="median of ten first-frame board homographies"),
                twin_camera=camera, twin_camera_fit_rms_px=round(rms, 2),
                camera_fit_basis="Approximate labeled mount pixels and modeled nominal fruit centers, fixed twin intrinsics")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    args = parser.parse_args()
    print(json.dumps(extract(args.dataset), indent=2, allow_nan=False))
