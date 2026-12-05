"""Write a source-traceable LeRobot v3 collection with grouped splits and training-only stats."""
import argparse
import collections
import copy
import csv
import hashlib
import json
import os
from pathlib import Path
import queue
import shutil
import tempfile
import time
import zipfile

from progress import CELLS, JOB, RELEASE, REPO, REV, ROOT, SOURCE, TARGET, TASK, update
os.environ['HF_HUB_OFFLINE']='1'
os.environ['HF_DATASETS_OFFLINE']='1'
os.environ['HF_DATASETS_CACHE']=str(JOB/'cache/datasets')
os.environ['HF_LEROBOT_HOME']=str(JOB/'cache/lerobot')

import av
import numpy as np
from lerobot.configs import RGBEncoderConfig
from lerobot.datasets.io_utils import write_stats
from lerobot.datasets.lerobot_dataset import LeRobotDataset
from lerobot.datasets.video_utils import StreamingVideoEncoder

CAM='observation.images.standing_cam'
SOURCE_ROOT=Path('~/.cache/huggingface/lerobot').expanduser()/SOURCE

class FileEncoder(StreamingVideoEncoder):
    """Use blocking backpressure when producing an offline video."""
    def feed_frame(self, video_key, image):
        frame=image.copy()
        while self._threads[video_key].is_alive():
            try:
                self._frame_queues[video_key].put(frame,timeout=1)
                return
            except queue.Full:
                continue
        raise RuntimeError(f"Encoder stopped for {video_key}")

def frames_for(path,start,count):
    with av.open(str(path)) as video:
        stream=video.streams.video[0]
        if start: video.seek(int((start/30)/float(stream.time_base)),stream=stream)
        produced=0
        for frame in video.decode(stream):
            n=round(float(frame.pts*stream.time_base)*30)
            if n<start:continue
            if n!=start+produced:raise ValueError(f'Unexpected video timestamp at frame {n}')
            yield frame.to_ndarray(format='rgb24')
            produced+=1
            if produced==count:return
        raise EOFError(f'Video ended after {produced} of {count} frames')

def package(*, live=False):
    synthetic = RELEASE == 'synthetic_v1'
    bulk = RELEASE in ('v2', 'synthetic_v1')
    source_job = ROOT/'data/apple_pick_one_v2' if synthetic else JOB
    stage = source_job/'staging'
    JOB.mkdir(parents=True, exist_ok=True)
    ready=JOB/'dataset'
    if (ready/'provenance/manifest.json').exists():return
    if synthetic:
        prior = json.loads((source_job/'dataset/provenance/manifest.json').read_text())
        rows = [dict(r, parent_episode_index=r['episode_index']) for r in prior['episodes']
                if r['source']=='simulation' and r['accepted']]
    else:
        rows=[json.loads(f.read_text()) for f in stage.glob('*/episode.json')]
    if live:
        if RELEASE!='v2':raise ValueError('Live assembly is supported for the v2 collection')
        known={r['tag'] for r in rows}
        for level,layout,basket in CELLS:
            cell='_'.join((level,layout,basket))
            for rep in range(5,TARGET//len(CELLS)):
                tag=f'sim_{cell}_{rep:03d}'
                if tag not in known:
                    rows.append({'tag':tag,'cell':cell,'source':'simulation'})
    real=[r for r in rows if r['source']=='real']
    sim=[r for r in rows if r['source']=='simulation']
    cell_counts=collections.Counter(r['cell'] for r in sim)
    if len(cell_counts)!=8 or set(cell_counts.values())!={TARGET//8} or len(real)!=(0 if synthetic else 24):
        raise RuntimeError(f"Collection incomplete: {cell_counts}, {len(real)} real clips.")
    parent = None
    if synthetic:
        receipt = json.loads((source_job/'upload_receipt.json').read_text())
        parent = {'repo':receipt['repo_id'], 'revision':receipt['commit']}
    elif RELEASE=='v2':
        original = ROOT/'data/apple_pick_one_v1'
        receipt = json.loads((original/'upload_receipt.json').read_text())
        parent = {'repo':receipt['repo_id'],'revision':receipt['commit']}
        prior = json.loads((original/'dataset/provenance/manifest.json').read_text())
        by_tag = {ep['tag']:ep for ep in prior['episodes']}
        for row in rows:
            if row['tag'] in by_tag:
                row['parent_episode_index']=by_tag[row['tag']]['episode_index']
    if not synthetic:
        for row in sim:
            rep=int(row['tag'].rsplit('_',1)[1])
            row['split']='validation' if rep%10==4 else 'train'
    order=('train','validation') if synthetic else ('train','validation','test')
    def row_order(r):
        if synthetic:
            return (order.index(r['split']),r['parent_episode_index'])
        if RELEASE=='v2' and r['source']=='simulation':
            return (order.index(r['split']),r['source'],int(r['cell'].startswith('lower')),
                    int(r['tag'].rsplit('_',1)[1]),r['cell'])
        return (order.index(r['split']),r['source'],0,0,r['tag'])
    rows.sort(key=row_order)
    out=Path(tempfile.mkdtemp(prefix='assembly-',dir=JOB))/'dataset'
    schema_root = source_job/'dataset' if synthetic else SOURCE_ROOT
    src=json.loads((schema_root/'meta/info.json').read_text())
    features={key:copy.deepcopy(src['features'][key]) for key in ('observation.state','action',CAM)}
    features[CAM].pop('info',None)
    codec=RGBEncoderConfig(vcodec='h264',crf=18 if bulk else 17,preset='veryfast',g=30 if bulk else 15,fast_decode=0)
    ds=LeRobotDataset.create(repo_id=REPO,fps=30,features=features,root=out,robot_type='mecharm270',
        video_backend='pyav',rgb_encoder=codec,metadata_buffer_size=32 if bulk else 1,encoder_threads=2,
        video_files_size_in_mb=12 if bulk else None)
    if bulk:
        from bulk_media import PreparedVideo, save_prepared
        encoder=PreparedVideo(out)
    else:
        encoder=FileEncoder(fps=30,rgb_encoder=codec,queue_maxsize=8,encoder_threads=2)
    ds.writer._streaming_encoder=encoder
    source_counts=collections.Counter();split_counts=collections.Counter();train_stats=None
    (out/'provenance').mkdir();(out/'provenance/commands').mkdir()
    try:
        for i,row in enumerate(rows):
            tag=row['tag'];folder=stage/tag
            if live:
                # The collector publishes episode.json atomically after the video and labels.
                completed=folder/'episode.json'
                while not completed.exists():time.sleep(2)
                actual=json.loads(completed.read_text())
                if actual['tag']!=tag or not actual['accepted']:raise ValueError(f'Unexpected episode at {folder}')
                row.update(actual)
            with np.load(folder/'labels.npz',allow_pickle=False) as arrays:
                states=arrays['state'];actions=arrays['action'];count=row['frames']
                if len(states)!=count or len(actions)!=count:raise ValueError(f'Label count mismatch for {tag}')
                if row['source']=='real':
                    path=SOURCE_ROOT/row['source_video'];start=row['source_video_start']
                    auxiliary={'source_action':arrays['source_action']}
                else:
                    path=folder/'standing_cam.mp4';start=0
                    auxiliary={'servo_command':arrays['command'],'phase':arrays['phase']}
                if bulk:
                    if live:
                        while not (folder/'pixel_stats.npz').exists():time.sleep(2)
                    save_prepared(ds,encoder,folder,row,states,actions,TASK)
                else:
                    for rgb,state,action in zip(frames_for(path,start,count),states,actions,strict=True):
                        ds.add_frame({CAM:rgb,'observation.state':state,'action':action,'task':TASK})
                    ds.save_episode(parallel_encoding=False)
                np.savez_compressed(out/'provenance/commands'/f'{i:03d}.npz',**auxiliary)
            row['episode_index']=i
            source_counts[row['source']]+=count;split_counts[row['split']]+=1
            if row['split']=='train' and (i+1==len(rows) or rows[i+1]['split']!='train'):
                train_stats=copy.deepcopy(ds.meta.stats)
            if i%(16 if bulk else 4)==0 or i+1==len(rows):
                update('Packaging',f'Packaged {i+1} of {len(rows)} episodes with aligned RGB, state and action.',
                       packed=i+1,headline='Collecting and packaging the v2 dataset.' if live else f'Packaging the LeRobot dataset · {i+1} / {len(rows)} episodes')
    finally:
        ds.finalize()
    if train_stats is None:raise ValueError("Missing training statistics")
    write_stats(train_stats,out)
    if bulk:
        commands=out/'provenance/commands'
        for chunk,start in enumerate(range(0,len(rows),100)):
            with zipfile.ZipFile(commands/f'episodes-{chunk:03d}.zip','w') as archive:
                files=[commands/f'{idx:03d}.npz' for idx in range(start,min(start+100,len(rows)))]
                for path in files:archive.write(path,path.name)
            for path in files:path.unlink()

    info_file=out/'meta/info.json';info=json.loads(info_file.read_text())
    spans={};left=0
    for name in order:
        right=left+split_counts[name];spans[name]=f'{left}:{right}';left=right
    info['splits']=spans;info_file.write_text(json.dumps(info,indent=2)+'\n')
    parents={name:sorted({r['original_episode'] for r in real if r['split']==name}) for name in order}
    ids={name:[r['episode_index'] for r in rows if r['split']==name] for name in order}
    split_manifest = {'episode_ids':ids}
    if not synthetic:
        split_manifest['real_source_episodes'] = parents
        shutil.copyfile(JOB/'real_review.json',out/'provenance/real_review.json')
    (out/'provenance/splits.json').write_text(json.dumps(split_manifest,indent=2))
    shutil.copyfile(source_job/'attempts.jsonl', out/'provenance/sim_attempts.jsonl')
    for path in source_job.glob('station_*.json'):shutil.copy2(path,out/'provenance'/path.name)
    fingerprints={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [*sorted((ROOT/'experiments/single_apple').glob('*.py')),*sorted((ROOT/'simulation/mecharm/mecharm_twin').glob('*.py')),*sorted((ROOT/'simulation/mecharm/mecharm_twin/harvest_assets').glob('*'))]}
    manifest={'dataset':REPO,'features':list(features),'fps':30,'task':TASK,
        'frames_by_source':dict(source_counts),'episodes_by_split':dict(split_counts),'episodes':rows,
        'generator_sha256':prior['generator_sha256'] if synthetic else fingerprints}
    if not synthetic:
        manifest.update(real_source=SOURCE, source_revision=REV)
    if bulk:
        manifest['parent_dataset']=parent
    if RELEASE=='v2':
        train_pools={src:[r['episode_index'] for r in rows if r['split']=='train' and r['source']==src]
                     for src in ('real','simulation')}
        (out/'provenance/train_source_pools.json').write_text(json.dumps(train_pools,indent=2))
    (out/'provenance/manifest.json').write_text(json.dumps(manifest,indent=2))
    if synthetic:
        write_synthetic_card(out, parent, split_counts, source_counts['simulation'])
    else:
        write_mixed_card(out, real, sim, rows, order, split_counts, source_counts, bulk, parent)
    out.rename(ready)
    (JOB/'ready.json').write_text(json.dumps({'repo_id':REPO,'episodes':len(rows),'real':len(real),'simulation':len(sim),
                                            'frames':sum(source_counts.values()),'splits':dict(split_counts)},indent=2))
    update("Packaging",f"Local dataset complete · {len(rows)} episodes, {sum(source_counts.values()):,} frames.",headline='Local dataset complete. Preparing private publication.')

def write_synthetic_card(out, parent, split_counts, frames):
    (out/'README.md').write_text(f"""---
tags:
- lerobot
- robotics
- mujoco
- synthetic
task_categories:
- robotics
---

# MechArm 270 synthetic apple picks

The dataset contains {sum(split_counts.values()):,} successful MuJoCo demonstrations. The task is **{TASK}** The standing camera, joint positions and suction commands are simulated throughout. There are {frames:,} synchronized frames in LeRobot v3 format.

| Split | Episodes |
|---|---:|
| Train | {split_counts['train']} |
| Validation | {split_counts['validation']} |

Use the episode IDs in the [split manifest](provenance/splits.json) when training. Split assignments match the [parent release](https://huggingface.co/datasets/{parent['repo']}/tree/{parent['revision']}). Combining both datasets would count these same demonstrations twice.

## Training signals

`observation.images.standing_cam` is 640×480 RGB at 30 Hz. `observation.state` contains six joint angles in degrees and the pump state. `action` contains the six achieved joint angles one frame ahead and the pump command for the transition. Normalization uses the synthetic training split. RGB statistics sample every fourth decoded frame at 80×60.

## Scene and selection

Each of the eight layouts has {TARGET//8} episodes. Layouts combine an upper or lower target, original or swapped apple and pear mounts, and an empty or prefilled red basket. A pick succeeds when the arm releases the mounted apple into the red basket and the basket supports it for ten consecutive frames while the mounted distractors stay within 3 mm of their starting positions.

The [episode manifest](provenance/manifest.json) maps each local episode index to its parent index, seed and scene settings. The command archives in `provenance/commands/` contain the simulated servo commands and phases by local episode index. Contact, suction and camera calibration are approximations. The validation split measures performance in the simulated station.
""")

def write_mixed_card(out, real, sim, rows, order, split_counts, source_counts, bulk, parent):
    by_split=[]
    for name in order:
        real_n=sum(r['source']=='real' and r['split']==name for r in rows)
        by_split.append(f'| {name} | {real_n} | {split_counts[name]-real_n} | {split_counts[name]} |')
    table='\n'.join(by_split)
    expansion=''
    if bulk:
        expansion=f"""This release carries forward all 24 reviewed physical clips and all 40 simulated picks from [v1](https://huggingface.co/datasets/{parent['repo']}/tree/{parent['revision']}). The 960 new successes vary the approach angle, approach distance, transfer waypoint, motion speed, non-target fruit placement and occupancy of the side crates. A prefilled red crate can start with an apple toward either end. New clips also pass the joint-limit and 4.3°/frame movement filters.

For mixed-source training, [the training pools](provenance/train_source_pools.json) let the trainer choose real and simulated episodes independently. Per-frame uniform sampling gives much more weight to simulation. The six real test clips remain reserved for evaluation. The 24 physical clips come from the same 18 original episodes as v1. RGB statistics sample every fourth decoded frame at 80×60. The training videos retain their 640×480 resolution.

""" 
    (out/'README.md').write_text(f"""---
tags:
- lerobot
- robotics
- mujoco
- imitation-learning
- mecharm270
task_categories:
- robotics
---

# MechArm 270 single-apple picking

{len(real)} reviewed real clips and {len(sim)} physically simulated picks in LeRobot v3 format. The task is **{TASK}** The robot has six rotational joints and a suction pump. The standing camera supplies 640×480 RGB at 30 Hz. There are {sum(source_counts.values()):,} aligned frames.

| Split | Real | Simulated | Total |
|---|---:|---:|---:|
{table}

## Training inputs and actions

Use `observation.images.standing_cam` and `observation.state`. State contains J1 through J6 in degrees and the observed pump command. Action contains the six absolute achieved joint positions one 30 Hz frame ahead and the pump command for the transition. Values are in degrees and 0/1. This is a trajectory-imitation target. Deployment through the physical adapter has separate command pacing. In the last real frame, the target holds the final measured joints and switches off the pump. The recording cuts to a different position immediately afterwards. This terminal hold avoids an artificial jump across the edit.

Train using the explicit episode IDs under `train` in [the split manifest](provenance/splits.json). Some LeRobot consumers load every episode by default. Normalization statistics in `meta/stats.json` are calculated from the training episodes. Real holdouts group whole original video files and their source episodes. All sessions show a similar physical station. Simulated validation uses a distinct start and randomization seed in each of the eight layout cells.

## Physical recordings

The selected clips come from [the original recordings](https://huggingface.co/datasets/{SOURCE}/tree/{REV}). All 151 pump intervals were indexed. Selections were made using webcam review strips, enlarged views of the basket before and after the edit, joint limits and a maximum within-clip joint increment of 4.3° per 30 Hz frame. Accepted clips show a red apple transported to the red crate and a deposited apple after the edit. The original task included other fruit. Operators are visible guiding the arm and sometimes steadying the apparatus. Continuous physical release, settling time and contact forces are unavailable across the source edit. Original action joint channels duplicate the measured joints. The original seven-channel action is preserved separately in the provenance folder.

## Simulated demonstrations

{expansion}There are {TARGET//8} recorded successes in each combination of upper or lower target, original or apple/pear-swapped mounts, and empty or prefilled red crate. One apple is mounted per episode. In the prefilled condition a separate loose apple starts in the red crate. Each start has seeded variation in joints, fruit and crate position, lighting, camera placement or dynamics. A privileged inverse-kinematics expert controls bounded direct joint position servos. MuJoCo advances contact, suction, lifting, release and settling. The camera, joint and pump channels are the policy inputs. Object coordinates and servo commands are recorded separately for audit. The synthetic direct controller differs from the rate-limited physical adapter.

Acceptance requires that the mounted apple is the only harvested fruit, suction is released, the apple is supported inside the red crate for ten consecutive 30 Hz frames, and monitored mounted distractor centers stay within 3 mm of their starting positions at the sampled ticks. A loose apple already in the basket cannot satisfy the goal. The simulator approximates contact forces, magnet attachment, vacuum response, calibration and room appearance. The tool can leave the camera view in transit. Closed-loop success on hardware has not been measured.

## Provenance

[Episode mappings, seeds and source frames](provenance/manifest.json) identify every example. `provenance/commands/` contains original physical action arrays or simulated servo commands and phases. [Real clip selection](provenance/real_review.json) records inclusion and exclusion. [Simulation attempts](provenance/sim_attempts.jsonl) records accepted and rejected physical trajectories during collection, including planner iterations. The station configuration files preserve the four fruit layouts.
""")
if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument('--live',action='store_true')
    args=parser.parse_args()
    package(live=args.live)
