"""Prepare and reuse the per-episode camera streams for the expanded LeRobot release."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

import av
import numpy as np
from progress import JOB, RELEASE, SOURCE, STAGE, TARGET, update

CAM = 'observation.images.standing_cam'
SOURCE_ROOT = Path('~/.cache/huggingface/lerobot').expanduser()/SOURCE

def prepare_clip(folder, row):
    cached = folder/'pixel_stats.npz'
    if cached.exists():
        return
    video = folder/'standing_cam.mp4'
    if row['source']=='real' and not video.exists():
        # An accurate input seek decodes to the requested frame before trimming.
        temp = folder/'real.partial.mp4'
        subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-threads','2',
                        '-ss',f"{row['source_video_start']/30:.9f}",'-i',str(SOURCE_ROOT/row['source_video']),
                        '-frames:v',str(row['frames']),'-an','-c:v','libx264','-threads','2',
                        '-pix_fmt','yuv420p','-preset','veryfast','-crf','18','-g','30',
                        '-movflags','+faststart',str(temp)],check=True)
        temp.replace(video)
    hist=np.zeros((3,256),dtype=np.int64)
    with av.open(str(video)) as container:
        stream=container.streams.video[0];stream.thread_count=2
        n=0
        for frame in container.decode(stream):
            if frame.pts is None or abs(float(frame.pts*stream.time_base)-n/30)>.1/30:
                raise ValueError(f'Camera timing at {folder.name}, frame {n}')
            if n%4==0:
                reduced=frame.reformat(width=80,height=60,format='rgb24',interpolation='POINT').to_ndarray()
                for channel in range(3):
                    hist[channel]+=np.bincount(reduced[:,:,channel].ravel(),minlength=256)
            n+=1
    if n!=row['frames']:raise ValueError(f'Encoded frame count differs for {folder.name}: {n} vs {row["frames"]}')
    bins=np.arange(256)
    mean=(hist@bins)/hist.sum(axis=1)
    std=np.sqrt(np.sum(hist*(bins-mean[:,None])**2,axis=1)/hist.sum(axis=1))
    stats={'mean':mean,'std':std,'min':(hist>0).argmax(axis=1),'max':255-(hist[:,::-1]>0).argmax(axis=1),'count':np.array([n])}
    for quantile in (.01,.1,.5,.9,.99):
        stats[f'q{round(quantile*100):02d}']=np.array([np.searchsorted(np.cumsum(h),quantile*h.sum(),side='left') for h in hist])
    temp=cached.with_suffix('.partial.npz')
    np.savez(temp,**stats);temp.replace(cached)

class PreparedVideo:
    """Supply completed H.264 files to the native writer's episode-finalization step."""
    def __init__(self, root):
        self.root=root
        self.folder=None
    def finish_episode(self):
        folder=self.folder
        saved=Path(tempfile.mkdtemp(prefix='clip-',dir=self.root))/'standing_cam.mp4'
        os.link(folder/'standing_cam.mp4',saved)
        with np.load(folder/'pixel_stats.npz') as stats:
            return {CAM:(saved,dict(stats))}
    def cancel_episode(self):
        self.folder=None
    def close(self):
        self.folder=None

def save_prepared(ds,encoder,folder,row,states,actions,task):
    prepare_clip(folder,row)
    n=len(states)
    encoder.folder=folder
    buffer={'size':n,'task':[task]*n,'episode_index':ds.meta.total_episodes,
            'index':[],'task_index':[],'frame_index':np.arange(n),
            'timestamp':np.arange(n,dtype='float64')/30,'observation.state':states,'action':actions,CAM:[None]*n}
    ds.save_episode(episode_data=buffer,parallel_encoding=False)

if __name__=='__main__':
    if RELEASE!='v2':raise SystemExit('Set NORTHSTAR_PICK_RELEASE=v2')
    finished=set()
    expected=TARGET+24
    while len(finished)<expected:
        pending=[p for p in STAGE.glob('*/episode.json') if p.parent.name not in finished]
        for path in pending:
            prepare_clip(path.parent,json.loads(path.read_text()))
            finished.add(path.parent.name)
        if pending:
            update('Camera files',f'{len(finished)} camera streams prepared.',prepared=len(finished))
        if len(finished)<expected:time.sleep(10)
