"""Refine an apple's route during inward motion with the actual adapter, stem and loaded rim."""
import argparse
import json
from pathlib import Path
import tempfile
import numpy as np
from calibrate_front import DATA,Harvest,MechArmTwin,harvest_station,solve,unit
from harvest import FRONT_APPROACHES
from mecharm_twin.suction_ik import Miss

def main(mount,identity):
    folder=DATA/"demos/rim_orchard"
    path=folder/"geometry.json"
    geom=json.loads(path.read_text())
    seed=next(s for s in range(1200,2000) if harvest_station(s)[1][mount]==identity)
    station,layout=harvest_station(seed,control="adapter")
    with tempfile.TemporaryDirectory() as tmp:
        cfg=Path(tmp)/"s.json";cfg.write_text(json.dumps(station))
        t=MechArmTwin(cfg,output=tmp,seed=seed)
        h=Harvest(t,lambda *_:None,basket_only_release=False)
        right,n,up=t.data.xmat[t.model.body("tree").id].reshape(3,3).T
        p=h.mounts[mount]
        best=None
        for dx in (0,-.001,.001,-.002,.002,-.003,.003,.004):
            for dz in (0,-.001,.001,-.002,.002):
                for vert in (0,4,-4):
                    route=[]
                    q=np.radians(FRONT_APPROACHES[mount][2])
                    axis=unit(n+np.tan(np.radians(vert))*up)
                    for d in (.046,.036,.024,.010):
                        q,mm,deg=solve(h,p+dx*right+dz*up-d*n,axis,q)
                        route.append(dict(distance_m=d,joint_deg=np.degrees(q).tolist(),error_mm=mm,angle_deg=deg))
                    t.reset(randomize=False)
                    t.pose_recorded(np.r_[route[0]["joint_deg"],0.])
                    h.phase="align"
                    try:
                        for pose in route[1:3]:
                            h.joints(np.radians(pose["joint_deg"]),False,.8)
                        h.phase="contact"
                        h.joints(q,True,.8)
                    except Miss:
                        continue
                    if not t.seals:continue
                    seal=t.seals[0]
                    score=min(10,seal["min_contact_span_mm"])-.5*max(0,seal["max_fruit_face_deg"]-4)-abs(dx)*500
                    if best is None or score>best[0]:best=score,route[::-1],seal,dx,dz,vert
                    if score>4:break
                if best and best[0]>4:break
            if best and best[0]>4:break
        t.close()
        if not best:raise RuntimeError("No direct rim seal "+mount+" "+identity)
        score,poses,seal,dx,dz,vert=best
        print(mount,identity,dx,dz,vert,seal,flush=True)
        geom[mount][identity]=poses
        path.write_text(json.dumps(geom,indent=2))
        dest=Path(__file__).resolve().parents[2]/"simulation/mecharm/mecharm_twin/harvest_assets/front_rim_poses.json"
        dest.write_text(json.dumps(geom,indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("mount");p.add_argument("identity")
    a=p.parse_args();main(a.mount,a.identity)
