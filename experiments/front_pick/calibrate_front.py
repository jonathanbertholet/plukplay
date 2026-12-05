"""Find joint-limited teacher poses on a straight line into the tree's printed face."""
import json
from pathlib import Path
import tempfile
import numpy as np
import mujoco
from scipy.optimize import least_squares
from orchard_demos import DATA, Harvest, MechArmTwin, harvest_station
from harvest import FRONT_APPROACHES,unit


def solve(h, point, normal, start):
    t,k=h.t,h.kin
    def residual(q):
        k.qpos[t.qadr]=np.r_[q,0.]
        mujoco.mj_kinematics(t.model,k)
        return np.r_[k.site_xpos[t.tip_id]-point,.012*(k.site_xmat[t.tip_id].reshape(3,3)@h.axis_local-normal)]
    def jac(q):
        residual(q)
        mujoco.mj_comPos(t.model,k)
        pos=np.zeros((3,t.model.nv));rot=pos.copy()
        mujoco.mj_jacSite(t.model,k,pos,rot,t.tip_id)
        axis=k.site_xmat[t.tip_id].reshape(3,3)@h.axis_local
        return np.vstack((pos[:,t.vadr[:5]],.012*np.cross(rot[:,t.vadr[:5]].T,axis).T))
    low,high=np.radians(t.limits+t.offsets[:,None]).T
    low,high=low[:5],high[:5]
    r=least_squares(residual,np.clip(start[:5],low+.004,high-.004),jac=jac,bounds=(low+.003,high-.003),
                    max_nfev=100,gtol=1e-10)
    return np.r_[r.x,0.],float(np.linalg.norm(r.fun[:3])*1000),float(np.degrees(2*np.arcsin(min(1,np.linalg.norm(r.fun[3:])/.024))))


def main():
    station,_=harvest_station(1202,control="adapter")
    result={}
    rng=np.random.default_rng(42)
    with tempfile.TemporaryDirectory() as tmp:
        cfg=Path(tmp)/"station.json"
        cfg.write_text(json.dumps(station))
        t=MechArmTwin(cfg,output=tmp,seed=0)
        h=Harvest(t,lambda *_:None,basket_only_release=False)
        normal=unit(t.data.xmat[t.model.body("tree").id].reshape(3,3)[:,1])
        for mount,(_,_,seed) in FRONT_APPROACHES.items():
            low,high=np.radians(t.limits).T
            best=None
            for start in [np.radians(seed),*rng.uniform(low,high,(48,6))]:
                # Optimize the contact pose first, then find a continuous outward path.
                q=start
                poses=[]
                for depth in (.0134,.024,.036,.046):
                    q,mm,deg=solve(h,h.mounts[mount]-depth*normal,normal,q)
                    poses.append(dict(distance_m=depth,joint_deg=np.degrees(q).tolist(),error_mm=mm,angle_deg=deg))
                score=max(x["error_mm"] for x in poses)*3+max(x["angle_deg"] for x in poses[:2])+.3*poses[-1]["angle_deg"]
                if best is None or score<best[0]-.15: best=score,poses
                if score<.1:break
            result[mount]=best[1]
            print(mount,[(round(x["error_mm"],2),round(x["angle_deg"],1)) for x in best[1]],flush=True)
        t.close()
    folder=DATA/"demos/front_contact_v2"
    folder.mkdir(exist_ok=True,parents=True)
    (folder/"geometry.json").write_text(json.dumps(result,indent=2))


if __name__=="__main__":
    main()
