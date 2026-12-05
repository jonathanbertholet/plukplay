"""Refine M2 against the two apple collision meshes with the cup at the loaded contact pose."""
import itertools
import json
from pathlib import Path
import tempfile
import numpy as np
from calibrate_front import DATA, Harvest, MechArmTwin, harvest_station, solve,unit
from harvest import FRONT_APPROACHES

def main():
    folder=DATA/"demos/front_contact_v2"
    source=folder/"geometry.json"
    geom=json.loads(source.read_text())
    with tempfile.TemporaryDirectory() as tmp:
        twins=[]
        for seed in (1229,1211):
            station,layout=harvest_station(seed,control="adapter")
            cfg=Path(tmp)/f"{seed}.json"
            cfg.write_text(json.dumps(station))
            t=MechArmTwin(cfg,output=Path(tmp)/str(seed),seed=seed)
            twins.append((t,next(f for f in t.fruits if f["name"]==layout["M2"])))
        t=twins[0][0]
        h=Harvest(t,lambda *_:None,basket_only_release=False)
        right,n,up=t.data.xmat[t.model.body("tree").id].reshape(3,3).T
        p=h.mounts["M2"]
        best=None
        for vert,dx,dz,depth in itertools.product((0,-4,4),(-.001,0,.001),(0,.001,-.001),(.0134,.0143)):
            axis=unit(n+np.tan(np.radians(vert))*up)
            offset=dx*right+dz*up
            q,_,_=solve(h,p+offset-depth*n,axis,np.radians(FRONT_APPROACHES["M2"][2]))
            patches=[]
            for sim,fruit in twins:
                sim.reset(randomize=False)
                sim.pose_recorded(np.r_[np.degrees(q),0.])
                for i in range(35):
                    bias=np.clip(sim.data.qfrc_bias[sim.vadr]/sim.model.actuator_gainprm[:,0],-.045,.045)
                    sim.step(np.r_[np.degrees(q+bias),float(i>=25)],images=False)
                if not sim.seals:
                    break
                seal=sim.seals[0]
                patches.append(seal["max_patch_to_panel_deg"]+.4*seal["max_fruit_face_deg"])
            if len(patches)==2 and (best is None or max(patches)<best[0]):
                best=max(patches),(axis,offset,depth),(vert,dx,dz)
        if best is None:
            raise RuntimeError("No centered loaded contact for both apples")
        score,(axis,offset,depth),options=best
        print("M2 contact refinement",options,"depth",depth,"score",score,flush=True)
        q=np.radians(FRONT_APPROACHES["M2"][2]);route=[]
        for depth in (depth,.024,.036,.046):
            q,mm,deg=solve(h,p+offset-depth*n,axis,q)
            route.append(dict(distance_m=depth,joint_deg=np.degrees(q).tolist(),error_mm=mm,angle_deg=deg,
                              vertical_axis_tilt_deg=options[0],horizontal_offset_m=options[1],vertical_offset_m=options[2]))
        geom["M2"]=route
        source.write_text(json.dumps(geom,indent=2))
        for t,_ in twins:
            t.close()

if __name__=="__main__":
    main()
