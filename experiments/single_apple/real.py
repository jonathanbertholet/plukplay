"""Extract reviewed physical demonstrations without crossing edited trajectory boundaries."""
import csv
import json
from pathlib import Path
import cv2 as cv
import numpy as np
import pyarrow.parquet as pq
from review import CAM, REVIEW, SOURCE_ROOT, metadata, video_path
from progress import JOB, ROOT, STAGE, REV, update

# Reviewed using the full station strips plus frames before/at/after release in the red crate.
REVIEWED = set("""00-04 01-03 02-01 02-04 03-01 03-03 04-01 04-03
05-02 06-02 07-01 07-04 08-01 08-03 08-05 09-01 09-06 10-01 10-02
10-03 11-01 11-03 11-06 12-01 12-04 12-05 13-02 13-04 14-02 14-04
15-01 15-02 16-01 16-07 17-01 17-03 17-06 18-02 18-05 19-02""".split())
def main():
    cfg=json.loads((ROOT/'simulation/mecharm/mecharm_twin/station.json').read_text())
    lo,hi=np.asarray(cfg['joint_limits_deg']).T
    ms=metadata(); decisions=[];kept=0
    for ep,m in sorted(ms.items()):
        file=SOURCE_ROOT/'data'/f"chunk-{m['data/chunk_index']:03d}"/f"file-{m['data/file_index']:03d}.parquet"
        rs=pq.read_table(file,filters=[('episode_index','=',ep)],columns=['frame_index','observation.state','action']).to_pylist()
        rs.sort(key=lambda r:r['frame_index'])
        with (ROOT/'data/mecharm_twin/pick_review_84fb01f.csv').open() as fo:
            windows=[w for w in csv.DictReader(fo) if int(w['episode'])==ep]
        for w in windows:
            a,b=int(w['pump_on_frame']),int(w['pump_off_frame'])
            tag=f"{ep:02d}-{int(w['interval']):02d}"
            start=max(0,a-25) if int(w['interval'])==1 else a
            ds=dict(tag='real_'+tag,source='real',original_episode=ep,from_frame=start,
                    through_frame=b,video_file=m[CAM+'/file_index'],revision=REV)
            if tag not in REVIEWED:
                decisions.append({**ds,'accepted':False,'reason':'outside visually selected cohort'});continue
            state=np.array([r['observation.state'] for r in rs[start:b+1]],dtype='f4')
            if np.any((state[:,:6]<lo-1e-5)|(state[:,:6]>hi+1e-5)):
                decisions.append({**ds,'accepted':False,'reason':'outside joint limits'});continue
            max_jump=float(np.max(abs(np.diff(state[:,:6],axis=0))))
            if max_jump>4.3:
                decisions.append({**ds,'accepted':False,'reason':'within-clip joint increment exceeds 4.3 degrees','max_jump_deg':max_jump});continue
            command=np.array([r['action'] for r in rs[start:b+1]],dtype='f4')
            # The physical recording cuts directly to a different pose after pump-off.
            # Encode the terminal release as a hold at the final measured joint pose.
            action=np.concatenate([np.vstack([state[1:,:6],state[-1:,:6]]),command[:,6:7]],axis=1)
            after=rs[b+1]['observation.state'][:6]
            ds.update(accepted=True,frames=len(state),original_pump_on=a,original_pump_off=b,
                      post_cut_joint_jump_deg=float(np.max(abs(after-state[-1,:6]))),
                      max_within_clip_joint_increment_deg=max_jump,
                      source_video_start=round(m[CAM+'/from_timestamp']*30)+start,
                      source_video=str(video_path(m).relative_to(SOURCE_ROOT)),
                      task_review='Mounted red apple carried to red crate; apple visible in crate after source edit.',
                      assistance='Hand-guided tool; operator may steady station. No direct placement of fruit observed in reviewed frames.',
                      settling='Visible after the edit; continuous physical release and settle are unavailable.',
                      split='validation' if ds['video_file']==2 else 'test' if ds['video_file'] in (3,6) else 'train')
            dest=STAGE/ds['tag'];dest.mkdir(exist_ok=True)
            np.savez_compressed(dest/'labels.npz',state=state,action=action,source_action=command)
            (dest/'episode.json').write_text(json.dumps(ds,indent=2));decisions.append(ds);kept+=1
    (JOB/'real_review.json').write_text(json.dumps(decisions,indent=2))
    update("Real review",f"Accepted {kept} reviewed real clips from {len(set(d['original_episode'] for d in decisions if d['accepted']))} parent episodes. Terminal labels stop at the recorded release.",real=kept)
if __name__=="__main__":main()
