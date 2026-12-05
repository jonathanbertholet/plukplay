"""Compare the archived proximity latch and the current cup-contact latch across an air gap."""
import json
from pathlib import Path
import tempfile
import numpy as np
import mujoco
from calibrate_front import DATA,Harvest,MechArmTwin,harvest_station,solve,unit

def main():
    report={}
    with tempfile.TemporaryDirectory() as tmp:
        for mode in ("archived_proximity","loaded_contact"):
            station,layout=harvest_station(1206,control="adapter")
            if mode=="archived_proximity":
                station["suction"].pop("seal_contact_geom")
                station["suction"].pop("rim_segments",None)
            cfg=Path(tmp)/(mode+".json")
            cfg.write_text(json.dumps(station))
            t=MechArmTwin(cfg,output=Path(tmp)/mode,seed=1206)
            h=Harvest(t,lambda *_:None,basket_only_release=False)
            n=unit(t.data.xmat[t.model.body("tree").id].reshape(3,3)[:,1])
            q,_,_=solve(h,h.mounts["M8"]-.0195*n,n,np.radians([-84,35,22,72,99,0]))
            t.pose_recorded(np.r_[np.degrees(q),0])
            fruit=next(f for f in t.fruits if f["name"]==layout["M8"])
            gap=[]
            for i in range(45):
                if i>=30 and t.held is None:
                    geoms=t.rim_geoms or {t.model.geom("pump_head_0_geom").id}
                    gap.append(1000*min(mujoco.mj_geomDistance(t.model,t.data,g,fruit["surface_id"],.03,None) for g in geoms))
                bias=np.clip(t.data.qfrc_bias[t.vadr]/t.model.actuator_gainprm[:,0],-.045,.045)
                t.step(np.r_[np.degrees(q+bias),float(i>=30)],images=False)
            report[mode]={"latched":t.held is not None,"minimum_pre_latch_mesh_gap_mm":min(gap)}
            t.close()
    print(report)
    if not (report["archived_proximity"]["latched"] and not report["loaded_contact"]["latched"] and
            all(r["minimum_pre_latch_mesh_gap_mm"]>0 for r in report.values())):
        raise ValueError("Air-gap control did not distinguish the seal rules")
    (DATA/"demos/rim_orchard/air-gap-control.json").write_text(json.dumps(report,indent=2))
if __name__=="__main__":
    main()
