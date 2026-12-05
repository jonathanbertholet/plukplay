"""Build a separate, conservative background-augmented LeRobot dataset.

This mask is deliberately specific to the fixed standing_cam recording supplied
for this run. It preserves the left operator/tool-entry region and the bottom
work surface, expands the colourful tree/fruit and bright tool silhouettes, and
feathers replacement only outside those protected pixels. It is not a general
foreground segmenter and does not promise to remove every person.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import queue
import shutil
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]
JOB = ROOT / 'data/background_augmentation_20261203'
SOURCE_REPO = 'jonathanb582/set_clean_20261203_131039'
OUTPUT_REPO = SOURCE_REPO + '_bgaug_v1'
CAMERA = 'observation.images.standing_cam'

# Keep all processing caches inside this job and prohibit incidental Hub reads.
os.environ.setdefault('HF_DATASETS_CACHE', str(JOB / 'cache/datasets'))
os.environ.setdefault('HF_LEROBOT_HOME', str(JOB / 'cache/lerobot'))
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['HF_DATASETS_OFFLINE'] = '1'
os.environ['TOKENIZERS_PARALLELISM'] = 'false'

import av
import cv2
import numpy as np
import pyarrow.parquet as pq
from PIL import Image, ImageEnhance, ImageFilter, ImageOps


def now():
    return datetime.now(timezone.utc).isoformat()


class Progress:
    def __init__(self):
        self.state = json.loads((JOB / 'progress.json').read_text())
        self.last_save = 0.0

    def save(self, force=False):
        if not force and time.monotonic() - self.last_save < 1:
            return
        self.state['updated_at'] = now()
        path = JOB / 'progress.json.tmp'
        path.write_text(json.dumps(self.state, indent=2))
        path.replace(JOB / 'progress.json')
        self.last_save = time.monotonic()

    def event(self, message):
        print(message, flush=True)
        self.state['message'] = message
        self.state.setdefault('events', []).append({'time': time.strftime('%H:%M:%S'), 'message': message})
        self.state['events'] = self.state['events'][-120:]
        self.save(force=True)


def source_episodes():
    episodes = []
    for path in sorted((JOB / 'source/meta/episodes').rglob('*.parquet')):
        episodes.extend(pq.read_table(path).to_pylist())
    return sorted(episodes, key=lambda row: row['episode_index'])


def source_rows(episode):
    path = JOB / 'source/data' / f"chunk-{episode['data/chunk_index']:03d}" / f"file-{episode['data/file_index']:03d}.parquet"
    table = pq.read_table(path, filters=[('episode_index', '=', episode['episode_index'])])
    rows = sorted(table.to_pylist(), key=lambda row: row['frame_index'])
    if len(rows) != episode['length']:
        raise ValueError(f"Source episode {episode['episode_index']} has inconsistent frame metadata")
    return rows


def source_frames(episode, rows, fps):
    prefix = f'videos/{CAMERA}/'
    path = JOB / 'source/videos' / CAMERA / f"chunk-{episode[prefix + 'chunk_index']:03d}" / f"file-{episode[prefix + 'file_index']:03d}.mp4"
    start = float(episode[prefix + 'from_timestamp'])
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        stream.thread_type = 'AUTO'
        container.seek(int(start / float(stream.time_base)), stream=stream)
        row_index = 0
        for video_frame in container.decode(stream):
            timestamp = float(video_frame.pts * stream.time_base)
            if timestamp < start - .25 / fps:
                continue
            if row_index == len(rows):
                break
            expected = start + float(rows[row_index]['timestamp'])
            if abs(timestamp - expected) > .51 / fps:
                raise ValueError(f"Source video/sensor timing mismatch in episode {episode['episode_index']}, frame {row_index}")
            yield rows[row_index], video_frame.to_ndarray(format='rgb24')
            row_index += 1
        if row_index != len(rows):
            raise ValueError(f"Source video ended at {row_index}/{len(rows)} frames")


class SceneMask:
    """Conservative protection for this particular 640x480 fixed-camera scene."""
    def __init__(self):
        self.history = []
        self.small_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
        self.safety_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (19, 19))

    def __call__(self, rgb):
        if rgb.shape != (480, 640, 3):
            raise ValueError('This scene-specific mask requires 640x480 RGB frames')
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        hue, saturation, value = cv2.split(hsv)
        # Retain the entire left tool-entry/hand region and the lower work area.
        fixed = np.zeros((480, 640), np.uint8)
        fixed[:, :185] = 255
        fixed[330:, :] = 255

        # The board's connected yellow/green silhouette encloses the fruit and
        # hands that overlap it. Its convex hull intentionally keeps extra pixels.
        board = (((hue >= 20) & (hue <= 95) & (saturation >= 80) & (value >= 65))).astype(np.uint8) * 255
        board[:, :165] = 0
        board[:, 500:] = 0
        board[375:, :] = 0
        board = cv2.morphologyEx(board, cv2.MORPH_CLOSE, self.small_kernel)
        contours, _ = cv2.findContours(board, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        candidates = [c for c in contours if cv2.contourArea(c) > 4000]
        if not candidates:
            # A large occluding hand or missing board is kept completely real.
            self.history.clear()
            return np.ones((480, 640), np.float32), True
        silhouette = np.zeros_like(fixed)
        cv2.fillConvexPoly(silhouette, cv2.convexHull(max(candidates, key=cv2.contourArea)), 255)

        # Preserve colourful fruit even while carried away from the board.
        fruit = ((saturation > 115) & (value > 75) & ((hue < 95) | (hue > 170))).astype(np.uint8) * 255
        fruit[360:, :] = 0
        # White tool body, cup and thin tubing, including dark marker holes.
        bright = ((saturation < 75) & (value > 165)).astype(np.uint8) * 255
        bright[:, 495:] = 0
        bright[355:, :] = 0
        contours, _ = cv2.findContours(bright, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        tool = np.zeros_like(fixed)
        for contour in contours:
            if cv2.contourArea(contour) >= 55:
                cv2.drawContours(tool, [contour], -1, 255, cv2.FILLED)

        dynamic = cv2.bitwise_or(silhouette, cv2.bitwise_or(fruit, tool))
        self.history.append(dynamic)
        self.history = self.history[-4:]
        protected = fixed.copy()
        for previous in self.history:
            protected = cv2.bitwise_or(protected, previous)
        protected = cv2.dilate(protected, self.safety_kernel)
        # Full protection is 1. Feathering extends OUTSIDE that protection.
        outside_distance = cv2.distanceTransform(255 - protected, cv2.DIST_L2, 3)
        alpha = np.clip(1.0 - outside_distance / 7.0, 0.0, 1.0)
        return alpha.astype(np.float32), False


def background_image(path, episode_index):
    image = Image.open(path).convert('RGB')
    # Background-only variation is fixed for the entire episode.
    rng = np.random.default_rng(20261203 + episode_index)
    if episode_index % 2:
        image = ImageOps.mirror(image)
    image = ImageOps.fit(image, (640, 480), method=Image.Resampling.LANCZOS,
                         centering=(float(rng.uniform(.35, .65)), .5))
    image = ImageEnhance.Brightness(image).enhance(float(rng.uniform(.9, 1.10)))
    image = ImageEnhance.Color(image).enhance(float(rng.uniform(.8, 1.05)))
    return np.asarray(image.filter(ImageFilter.GaussianBlur(radius=1.2))).copy()


def preview(progress, rgb, output, mask, episode_index, frame_index, replaced):
    folder = JOB / 'previews'
    folder.mkdir(exist_ok=True)
    suffix = f'episode-{episode_index:03d}'
    files = {'original': f'previews/{suffix}-original.jpg', 'augmented': f'previews/{suffix}-augmented.jpg',
             'mask': f'previews/{suffix}-mask.jpg'}
    Image.fromarray(rgb).save(JOB / files['original'], quality=90)
    Image.fromarray(output).save(JOB / files['augmented'], quality=90)
    overlay = rgb.copy()
    replace_region = mask < .1
    overlay[replace_region] = (overlay[replace_region].astype(np.float32) * .3 + np.array([45, 205, 155]) * .7).astype(np.uint8)
    Image.fromarray(overlay).save(JOB / files['mask'], quality=90)
    progress.state['preview'] = {**files, 'updated_at': now(), 'caption':
        f'Episode {episode_index}, frame {frame_index}. Green overlay marks replaceable background. Changed area: {replaced:.1%}.'}


def dataset_card(state, source_info, provenance):
    fraction = np.mean([p['mean_replaced_fraction'] for p in provenance])
    return f'''---
license: apache-2.0
task_categories:
- robotics
tags:
- LeRobot
- robotics
- lerobot
- background-augmentation
configs:
- config_name: default
  data_files: data/*/*.parquet
---

# MechArm270 demonstrations with conservative background augmentation

Derived from [{SOURCE_REPO}](https://huggingface.co/datasets/{SOURCE_REPO}),
revision `{state['source_revision']}`. Original task text: `apple. pick 1`.

This separate LeRobot v3 dataset contains 40 episodes: original episodes 0–19,
followed by one background-augmented copy of each original in episodes 20–39.
It contains {source_info['total_frames'] * 2:,} frames at 30 fps with the same
640×480 standing camera, six joint position channels, and pump channel.
There are still only 20 distinct recorded movement demonstrations.

## Processing

The original video files are copied without re-encoding. Augmented episodes are
decoded using the source episode video offsets. State vectors, actions, pump
commands, task labels and episode-relative timestamps are copied from source
rows. A stable background plate and deterministic background-only variation are
chosen per episode. Output video uses H.264, yuv420p, CRF 18 and GOP 2.
Image statistics are recalculated by the LeRobot writer; merge tools rebuild
episode indexing and shard offsets. Sensor features retain their original names.

Masking is **conservative and specific to this fixed camera**, not a general
instance-segmentation result. It protects the left tool-entry/hand region, the
lower work surface, an expanded convex hull of the yellow/green fruit board,
colourful fruit and bright tool/tube silhouettes. Four-frame mask history and
outward feathering retain extra original pixels around moving objects. Frames
where the board cannot be located are retained completely unchanged. Some
people, clothing, ceiling and background remain deliberately visible. Mean
replacement area across augmented episodes: {fraction:.1%}. Protected source
pixels are unchanged before lossy video encoding; re-encoding can affect pixels.
This is appearance variation, not new object positions, movements or successes.

Background plates were generated with the built-in OpenAI image generation tool.
Their prompts and file hashes are stored under `augmentation/backgrounds.json`.
Full processing source and parameters are included under `augmentation/`.

## Provenance and splitting

`augmentation/provenance.json` maps every augmented episode back to its original
episode, source revision, background and processing parameters. Keep every
original and all derived siblings in the same split to prevent data leakage.
Original and augmented halves contain equal numbers of frames.

## Review status

No automated tests, separate functional checks, training runs or robot evaluation
were run. The local dashboard supplies example frames for the owner's review.
Mask quality and downstream policy performance have not been independently
validated. Do not interpret additional episodes as additional successful trials.
'''


def run():
    progress = Progress()
    progress.state.update(status='Processing', phase='Preparing scene masks', percent=12)
    progress.state['method'] = ('Conservative scene-specific masks preserve the left tool-entry/hand region, '
        'lower work area, fruit board and bright tool/tube silhouettes. Some people and background remain. '
        'One stable background per episode; original movement and sensor values are retained.')
    progress.event('Preparing conservative scene-specific masks and a separate augmented dataset.')
    episodes = source_episodes()
    source_info = json.loads((JOB / 'source/meta/info.json').read_text())
    tasks = {r['task_index']: r['task'] for r in pq.read_table(JOB / 'source/meta/tasks.parquet').to_pylist()}
    backgrounds = sorted((JOB / 'backgrounds').glob('*.png'))
    if not backgrounds:
        raise RuntimeError('No background plates have been supplied')
    progress.state['episodes'] = [{'index': e['episode_index'], 'frames': e['length'], 'done_frames': 0,
        'status': 'Queued', 'background': backgrounds[i % len(backgrounds)].stem} for i, e in enumerate(episodes)]
    progress.save(force=True)

    from lerobot.configs import RGBEncoderConfig
    from lerobot.datasets.lerobot_dataset import LeRobotDataset
    from lerobot.datasets.video_utils import StreamingVideoEncoder
    from lerobot.datasets.dataset_tools import merge_datasets

    class OfflineEncoder(StreamingVideoEncoder):
        def feed_frame(self, video_key, image):
            # Offline conversion must apply backpressure, never drop frames.
            if not self._episode_active:
                raise RuntimeError('No encoder episode is active')
            copied = image.copy()
            while True:
                if not self._threads[video_key].is_alive():
                    raise RuntimeError(f'Video encoder stopped for {video_key}')
                try:
                    self._frame_queues[video_key].put(copied, timeout=1)
                    return
                except queue.Full:
                    continue

    reserved = {'timestamp', 'frame_index', 'episode_index', 'index', 'task_index'}
    features = {k: copy.deepcopy(v) for k, v in source_info['features'].items() if k not in reserved}
    for feature in features.values():
        if feature['dtype'] == 'video':
            feature.pop('info', None)
    augmented_root = JOB / 'augmented_only'
    if augmented_root.exists():
        raise RuntimeError('Augmented output already exists; choose a fresh job instead of overwriting')
    codec = RGBEncoderConfig(vcodec='h264', crf=18, preset='veryfast', g=2, fast_decode=0)
    augmented = LeRobotDataset.create(repo_id=OUTPUT_REPO + '_synthetic', fps=source_info['fps'],
        features=features, root=augmented_root, robot_type=source_info['robot_type'],
        video_backend='pyav', rgb_encoder=codec, metadata_buffer_size=1, encoder_threads=2,
        streaming_encoding=False)
    augmented.writer._streaming_encoder = OfflineEncoder(fps=source_info['fps'], rgb_encoder=codec,
        queue_maxsize=8, encoder_threads=2)
    provenance = []
    processed = 0
    started = time.monotonic()
    try:
        for episode_index, episode in enumerate(episodes):
            entry = progress.state['episodes'][episode_index]
            entry['status'] = 'Processing'
            progress.state['phase'] = f'Augmenting episode {episode_index + 1} of {len(episodes)}'
            progress.event(f"Processing source episode {episode['episode_index']}: {episode['length']} frames.")
            background_path = backgrounds[episode_index % len(backgrounds)]
            background = background_image(background_path, episode_index)
            masker = SceneMask()
            replaced_area = 0.0
            unchanged_frames = 0
            rows = source_rows(episode)
            for frame_index, (row, rgb) in enumerate(source_frames(episode, rows, source_info['fps'])):
                mask, unchanged = masker(rgb)
                alpha = mask[..., None]
                output = np.rint(rgb.astype(np.float32) * alpha + background.astype(np.float32) * (1 - alpha)).astype(np.uint8)
                fraction = float((1 - mask).mean())
                replaced_area += fraction
                unchanged_frames += int(unchanged)
                data = {k: (output if k == CAMERA else np.asarray(row[k], dtype=features[k]['dtype'])) for k in features}
                data['task'] = tasks[int(row['task_index'])]
                augmented.add_frame(data)
                # The writer generates timestamps from FPS; retain the exact
                # recorded float32 values, including their rounding.
                augmented.writer.episode_buffer['timestamp'][-1] = float(row['timestamp'])
                processed += 1
                entry['done_frames'] = frame_index + 1
                progress.state['processed_frames'] = processed
                progress.state['fps'] = processed / max(.001, time.monotonic() - started)
                progress.state['eta_seconds'] = (source_info['total_frames'] - processed) / progress.state['fps']
                progress.state['percent'] = 15 + 75 * processed / source_info['total_frames']
                if frame_index == 0 or frame_index == len(rows) // 2 or frame_index == len(rows) - 1:
                    preview(progress, rgb, output, mask, episode_index, frame_index, fraction)
                progress.save()
            entry['status'] = 'Saving video'
            progress.save(force=True)
            augmented.save_episode(parallel_encoding=False)
            entry['status'] = 'Complete'
            progress.state['completed_episodes'] = episode_index + 1
            provenance.append({'source_episode': int(episode['episode_index']), 'output_original_episode': episode_index,
                'output_augmented_episode': len(episodes) + episode_index, 'frames': episode['length'],
                'source_repo': SOURCE_REPO, 'source_revision': progress.state['source_revision'],
                'background': background_path.name, 'background_seed': 20261203 + episode_index,
                'mask_method': 'conservative_scene_mask_v1', 'mean_replaced_fraction': replaced_area / len(rows),
                'fully_preserved_frames': unchanged_frames})
            (JOB / 'provenance.json').write_text(json.dumps(provenance, indent=2))
            progress.event(f"Saved episode {episode_index}: mean background replacement {replaced_area / len(rows):.1%}.")
        augmented.finalize()
    except BaseException:
        augmented.finalize()
        raise

    progress.state.update(phase='Combining originals and augmented episodes', percent=92, eta_seconds=None)
    progress.event('Augmented recordings complete. Combining 20 originals and 20 augmented copies.')
    original = LeRobotDataset(repo_id=SOURCE_REPO, root=JOB / 'source', video_backend='pyav')
    augmented_read = LeRobotDataset(repo_id=OUTPUT_REPO + '_synthetic', root=augmented_root, video_backend='pyav')
    output = merge_datasets([original, augmented_read], output_repo_id=OUTPUT_REPO, output_dir=JOB / 'dataset',
                            concatenate_videos=False, concatenate_data=False)
    folder = JOB / 'dataset/augmentation'
    folder.mkdir(exist_ok=True)
    (folder / 'provenance.json').write_text(json.dumps(provenance, indent=2))
    for name in ('augment_backgrounds.py', 'dashboard.html', 'setup_job.py'):
        shutil.copyfile(Path(__file__).with_name(name), folder / name)
    for path in (JOB / 'backgrounds').glob('*'):
        shutil.copyfile(path, folder / path.name)
    parameters = {'mask_method': 'conservative_scene_mask_v1', 'preserve_left_x': 185, 'preserve_bottom_y': 330,
        'tree_roi': [165, 0, 500, 375], 'safety_dilation_px': 9, 'outward_feather_px': 7,
        'mask_history_frames': 4, 'encoder': {'codec': 'h264', 'crf': 18, 'preset': 'veryfast', 'gop': 2},
        'source_revision': progress.state['source_revision'], 'source_episodes': len(episodes),
        'output_episode_order': 'all originals, then corresponding augmented copies',
        'separate_tests_run': False}
    (folder / 'parameters.json').write_text(json.dumps(parameters, indent=2))
    (JOB / 'dataset/README.md').write_text(dataset_card(progress.state, source_info, provenance))
    # Supply a completed clip directly from the newly written augmented dataset.
    first = augmented_read.meta.episodes[0]
    prefix = f'videos/{CAMERA}/'
    path = augmented_root / 'videos' / CAMERA / f"chunk-{first[prefix + 'chunk_index']:03d}" / f"file-{first[prefix + 'file_index']:03d}.mp4"
    progress.state['video'] = str(path.relative_to(JOB))
    progress.state.update(status='Local dataset ready', phase='Dataset created; preparing Hub upload', percent=97,
        output_episodes=len(episodes) * 2, output_frames=source_info['total_frames'] * 2, eta_seconds=None)
    progress.event(f'Created separate dataset: {len(episodes) * 2} episodes, {source_info["total_frames"] * 2:,} frames.')
    (JOB / 'local_dataset_ready.json').write_text(json.dumps({'repo_id': OUTPUT_REPO,
        'root': str(JOB / 'dataset'), 'episodes': len(episodes) * 2,
        'frames': source_info['total_frames'] * 2, 'created_at': now()}, indent=2))


if __name__ == '__main__':
    try:
        run()
    except BaseException as exc:
        traceback.print_exc()
        if (JOB / 'progress.json').exists():
            progress = Progress()
            progress.state.update(status='Failed', phase='Processing stopped', finished_at=now())
            progress.event(f'{type(exc).__name__}: {exc}')
        raise
