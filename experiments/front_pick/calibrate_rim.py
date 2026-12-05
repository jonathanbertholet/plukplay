"""Find a centered contact depth giving distributed rim load on both apple orientations."""
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import tempfile
import numpy as np
from calibrate_front import DATA,Harvest,MechArmTwin,harvest_station,solve,unit
from harvest import FRONT_APPROACHES

def run_mount(selected):
    source=DATA/"demos/front_contact_v2/geometry.json"
    geom=json.loads(source.read_text())
    out=DATA/"demos/rim_orchard"
    out.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        for mount,path in geom.items():
            if mount!=selected:continue
            twins=[]
            for identity in ("apple_1","apple_2"):
                seed=next(s for s in range(1200,2000) if harvest_station(s)[1][mount]==identity)
                station,layout=harvest_station(seed,control="adapter")
                cfg=Path(tmp)/f"{seed}.json"
                cfg.write_text(json.dumps(station))
                t=MechArmTwin(cfg,output=Path(tmp)/str(seed),seed=seed)
                twins.append((t,next(f for f in t.fruits if f["name"]==identity)))
            t=twins[0][0]
            h=Harvest(t,lambda *_:None,basket_only_release=False)
            right,n,up=t.data.xmat[t.model.body("tree").id].reshape(3,3).T
            p=h.mounts[mount]
            start=np.radians(path[0]['joint_deg'])
            choices={}
            old=path[0]
            for sim,fruit in twins:
                choice=None
                for x,z in [(0,0),(.003,.001),(.004,.001),(.002,.001),(.002,0),(.003,0),(.004,0),(-.001,0),(.001,0),(0,.001),(0,-.001),(-.002,0),(.002,.002),(.004,.002),(-.002,-.001),(.002,-.001)]:
                    offset=(x+old.get("horizontal_offset_m",0))*right+(z+old.get("vertical_offset_m",0))*up
                    axis=unit(n+np.tan(np.radians(old.get("vertical_axis_tilt_deg",0)))*up)
                    for depth in (.0155,.0145,.0135,.0125,.0115,.0105,.0165,.015,.014,.013,.012,.011,.010):
                        q,mm,deg=solve(h,p+offset-depth*n,axis,start)
                        sim.reset(randomize=False)
                        sim.pose_recorded(np.r_[np.degrees(q),0])
                        for i in range(32):
                            bias=np.clip(sim.data.qfrc_bias[sim.vadr]/sim.model.actuator_gainprm[:,0],-.045,.045)
                            sim.step(np.r_[np.degrees(q+bias),float(i>=23)],images=False)
                        if not sim.seals:continue
                        seal=sim.seals[0]
                        quality=min(10,seal["min_contact_span_mm"])+min(.5,seal["min_force_n"])-.5*max(0,seal["max_fruit_face_deg"]-4)
                        if choice is None or quality>choice[0]:
                            choice=(quality,q,depth,offset,axis,seal)
                        if quality>7:break
                    if choice and choice[0]>7:break
                if choice is None:
                    raise RuntimeError(f"No loaded rim at {mount} for {fruit['name']}")
                _,q,depth,offset,axis,seal=choice
                route=[]
                for d in (depth,.024,.036,.046):
                    q,mm,deg=solve(h,p+offset-d*n,axis,q)
                    route.append(dict(distance_m=d,joint_deg=np.degrees(q).tolist(),error_mm=mm,angle_deg=deg))
                choices[fruit["name"]]=route
                print(mount,fruit["name"],depth,seal["min_contact_span_mm"],flush=True)
            geom[mount]=choices
            for sim,_ in twins:sim.close()
    (out/(selected+"-poses.json")).write_text(json.dumps(geom[selected],indent=2))
    return selected,geom[selected]


def main():
    out=DATA/"demos/rim_orchard"
    with ProcessPoolExecutor(max_workers=4) as pool:
        routes=dict(pool.map(run_mount,FRONT_APPROACHES))
    (out/"geometry.json").write_text(json.dumps(routes,indent=2))
if __name__=="__main__":
    main()
