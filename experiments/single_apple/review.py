"""Rank real candidate intervals by visible red fruit leaving the board and make review strips."""
import csv
import json
from pathlib import Path
import cv2 as cv
import numpy as np
import pyarrow.parquet as pq
from PIL import Image, ImageDraw
from progress import JOB, ROOT, SOURCE, update

SOURCE_ROOT = Path("~/.cache/huggingface/lerobot").expanduser()/SOURCE
REVIEW = JOB/"review"
CAM = "videos/observation.images.standing_cam"
def metadata():
    return {r["episode_index"]:r for f in (SOURCE_ROOT/"meta/episodes").rglob("*.parquet") for r in pq.read_table(f).to_pylist()}

def video_path(meta):
    return SOURCE_ROOT/CAM/f"chunk-{meta[CAM+'/chunk_index']:03d}"/f"file-{meta[CAM+'/file_index']:03d}.mp4"

def red_mask(im):
    hsv=cv.cvtColor(im,cv.COLOR_BGR2HSV)
    return (((hsv[:,:,0]<10)|(hsv[:,:,0]>170))&(hsv[:,:,1]>125)&(hsv[:,:,2]>76)).astype(np.uint8)

def main():
    REVIEW.mkdir(exist_ok=True)
    windows=list(csv.DictReader((ROOT/"data/mecharm_twin/pick_review_84fb01f.csv").open()))
    meta=metadata(); candidates=[]
    for ep,m in sorted(meta.items()):
        cap=cv.VideoCapture(str(video_path(m)))
        offset=round(m[CAM+"/from_timestamp"]*30)
        for w in (w for w in windows if int(w["episode"])==ep):
            a,b=int(w["pump_on_frame"]),int(w["pump_off_frame"])
            fs=np.unique(np.clip(np.r_[a-12,np.linspace(a,b,13).round().astype(int),b+9],0,m["length"]-1))
            ims=[]
            for f in fs:
                cap.set(cv.CAP_PROP_POS_FRAMES,int(offset+f));ok,im=cap.read()
                if not ok: raise OSError(f"Could not decode {ep=} {f=}")
                ims.append(im)
            masks=[red_mask(im)[0:339,108:510] for im in ims]
            start=np.median(masks[:3],axis=0)>0;end=np.median(masks[-3:],axis=0)>0
            moved=start&~cv.dilate(end.astype(np.uint8),np.ones((13,13),np.uint8)).astype(bool)
            n,_,stats,centers=cv.connectedComponentsWithStats(moved.astype(np.uint8))
            score=int(max(stats[1:,cv.CC_STAT_AREA],default=0))
            tag=f"{ep:02d}-{int(w['interval']):02d}"
            sheet=Image.new("RGB",(5*210,3*181),'#fff');dr=ImageDraw.Draw(sheet)
            for i,(f,im) in enumerate(zip(fs,ims)):
                x=(i%5)*210;y=(i//5)*181
                sheet.paste(Image.fromarray(cv.cvtColor(cv.resize(im,(210,158)),cv.COLOR_BGR2RGB)),(x,y))
                dr.text((x+3,y+158),f"{tag}    {f} / {f/30:.2f}s",fill="black")
            sheet.save(REVIEW/f"{tag}.jpg",quality=81)
            candidates.append(dict(**w,tag=tag,red_change_area=score))
        cap.release()
        if ep%5==4: update("Real review",f"Prepared webcam review strips for {ep+1} of 20 source episodes.")
    candidates.sort(key=lambda c:-c['red_change_area'])
    (REVIEW/'candidates.json').write_text(json.dumps(candidates,indent=2))
    print([(c['tag'],c['red_change_area']) for c in candidates[:36]])
if __name__=="__main__":main()
