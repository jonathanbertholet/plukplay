"""Export visually reviewed approaches with the original camera and joint timeline."""
import argparse
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import subprocess

import numpy as np
import pyarrow.parquet as pq


ROOT = Path(__file__).resolve().parents[2]
CAM = "videos/observation.images.standing_cam"
ORIGINAL = "jonathanb582/set_clean_20261203_131039"
EXTRA = "jonathanb582/apple1_20261203_151325"
# Inclusive frame where the apple can already be seen away from its mount.
# These are visual upper bounds on detachment, not synchronized contact labels.
DETACHED_BY = {
    "00-04": 707, "01-03": 729, "02-01": 313, "02-04": 668, "06-02": 511,
    "10-01": 215, "11-01": 203, "11-03": 355, "11-06": 605, "12-01": 242,
    "12-04": 503, "13-02": 265, "14-02": 253, "15-02": 255, "16-01": 216,
    "17-01": 140, "18-02": 257, "19-02": 239,
}
# The first frame puts the cup at or very close to the eventual red target.
# Single-camera footage cannot resolve the initial clearance in these cases.
NEAR_TARGET = {"02-04", "11-03", "11-06", "19-02"}


@lru_cache(None)
def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@lru_cache(None)
def metadata(root):
    return {row["episode_index"]: row for file in (root / "meta/episodes").rglob("*.parquet")
            for row in pq.read_table(file).to_pylist()}


def export(root, dataset, dest, tag, ep, start, end, split, **details):
    meta = metadata(root)[ep]
    fps = json.loads((root / "meta/info.json").read_text())["fps"]
    def file_for(key, ext):
        return root / key / f"chunk-{meta[key + '/chunk_index']:03d}" / f"file-{meta[key + '/file_index']:03d}.{ext}"

    video = file_for(CAM, "mp4")
    parquet = file_for("data", "parquet")
    rows = pq.read_table(parquet, filters=[("episode_index", "=", ep), ("frame_index", ">=", start),
                                           ("frame_index", "<=", end)]).sort_by("frame_index")
    frames = rows["frame_index"].to_numpy()
    if not np.array_equal(frames, np.arange(start, end + 1)):
        raise ValueError(f"{tag}: missing original joint frames")
    state = np.array(rows["observation.state"].to_pylist(), dtype="f4")
    actions = np.array(rows["action"].to_pylist(), dtype="f4")
    times = rows["timestamp"].to_numpy()
    if not np.allclose(times, frames / fps, rtol=0, atol=1e-4):
        raise ValueError(f"{tag}: original timestamps disagree with frame numbers")
    offset = round(meta[CAM + "/from_timestamp"] * fps)
    folder = dest / split / tag
    folder.mkdir(parents=True, exist_ok=True)
    clip = folder / "approach.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vf",
                    f"trim=start_frame={offset+start}:end_frame={offset+end+1},setpts=PTS-STARTPTS",
                    "-an", "-c:v", "libx264", "-threads", "2", "-crf", "16", "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", str(clip)], check=True)
    count = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                     "stream=nb_frames", "-of", "csv=p=0", str(clip)], text=True)
    if int(count.strip()) != len(frames):
        raise ValueError(f"{tag}: video length disagrees with states")
    np.savez_compressed(folder / "joints.npz", source_frame=frames, source_timestamp_s=times,
                        state=state, source_action=actions)
    pump = frames[state[:, 6] > .5]
    increments = np.max(np.abs(np.diff(state[:, :6], axis=0)), axis=1)
    # Match the existing real-clip curation threshold. Preserve unusual samples
    # in the physical timeline and identify them for downstream action training.
    jump_frames = frames[1:][increments > 4.3]
    return dict(tag=tag, dataset=dataset, episode=ep, split=split, frames=len(frames), fps=fps,
                first_source_frame=start, last_source_frame=end, first_video_frame=offset+start,
                first_pump_on_state_frame=int(pump[0]) if len(pump) else None,
                max_measured_joint_increment_deg=float(np.max(increments)),
                source_frames_with_joint_increment_over_4_3_deg=jump_frames.tolist(),
                clip=str(clip.relative_to(dest)), joints=str((folder / "joints.npz").relative_to(dest)),
                source_video=str(video.relative_to(root)), video_sha256=digest(video),
                source_parquet=str(parquet.relative_to(root)), parquet_sha256=digest(parquet), **details)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "data/background_augmentation_20261203/source")
    parser.add_argument("--supplement", type=Path, default=Path.home() / ".cache/huggingface/lerobot" / EXTRA)
    parser.add_argument("--output", type=Path, default=ROOT / "data/real_apple_approaches")
    args = parser.parse_args()
    review = json.loads((ROOT / "data/apple_pick_one_v2/dataset/provenance/real_review.json").read_text())
    clips = []
    for r in review:
        if not r["accepted"] or r["split"] not in {"train", "validation"}:
            continue
        key = r["tag"].removeprefix("real_")
        start = 0 if key.endswith("-01") else r["from_frame"]
        clips.append(export(args.source, ORIGINAL, args.output, r["tag"], r["original_episode"], start,
                            DETACHED_BY[key], r["split"], source_revision=r["revision"],
                            restored_lead_frames=r["from_frame"] - start,
                            near_target_at_start=key in NEAR_TARGET))
    for ep, end in [(0, 283), (1, 201)]:
        clips.append(export(args.supplement, EXTRA, args.output, f"apple1_ep{ep}", ep, 0, end,
                            "supplementary", source_revision=None, near_target_at_start=False))
    manifest = {"notes": [
        "Frame bounds are inclusive and local to the original episode. Each video frame has one unshifted state and one original action row.",
        "Each clip ends at a reviewed frame showing the red apple clear of its mount. Exact seal time and 3D approach angle are unmeasured.",
        "The operator guided the arm. Pump activation can precede approach by seconds.",
        "Large measured increments are flagged using the original 4.3 degree curation threshold. These hand-guided states are not rate-limited policy commands.",
        "Later intervals start at the existing source edit. Earlier transit across that cut is unavailable.",
        "Supplementary recordings have no assigned model split. The existing held-out test video files were excluded.",
    ], "clips": clips}
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Recovered {len(clips)} clips in {args.output}")


if __name__ == "__main__":
    main()
