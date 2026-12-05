"""Generate physically executed single-apple demonstrations from the photo station."""
import argparse
import collections
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

import mujoco
import numpy as np
from PIL import Image
from progress import CELLS, DASH, JOB, ROOT, STAGE, update

sys.path.insert(0,str(ROOT/"simulation/mecharm"))
from mecharm_twin import MechArmTwin
from mecharm_twin.model import load_station

from mecharm_twin.suction_ik import Miss, SuctionIK, unit

def station(level, layout):
    cfg=load_station()
    target="apple_1" if level=="upper" else "apple_2"
    other="apple_2" if level=="upper" else "apple_1"
    byname={f["name"]:f for f in cfg["fruits"]}
    # A single mounted apple makes the RGB instruction unambiguous in every variant.
    cfg["fruits"]=[f for f in cfg["fruits"] if f["name"]!=other]
    if layout=="swapped":
        pear=byname["pear_1" if level=="upper" else "pear_3"]
        apple=byname[target]
        apple["position_m"],pear["position_m"]=pear["position_m"],apple["position_m"]
    cfg["control"]["mode"]="direct"
    path=JOB/f"station_{level}_{layout}.json"
    path.write_text(json.dumps(cfg,indent=2))
    return path,target

class Expert(SuctionIK):
    def __init__(self, twin, rng, *, varied=False):
        super().__init__(twin, rng)
        self.varied = varied
        self.speed = rng.uniform(.86, 1.16) if varied else 1.0
        self.samples=[]
        self.max_disturbance=0.
        self.released=False
        self.max_robot_table_force=0.
    def record_step(self, goal, pump, phase):
        t=self.t
        state=t.observation(images=False)["observation.state"]
        # Compensate gravity through ordinary bounded position targets. Fruit is always free or held by the simulated suction seal.
        comp=t.data.qfrc_bias[t.vadr]/t.model.actuator_gainprm[:,0]
        cmd=t.command(np.r_[np.degrees(goal+np.clip(comp,-.045,.045))-t.offsets,pump])
        self.samples.append((state,t.data.qpos.copy(),cmd.copy(),phase))
        t.advance()
        if t.held and t.held["name"]!=self.target: raise Miss("attached to a different object")
        for f,home in self.distractors:
            d=float(np.linalg.norm(t.data.xpos[f["body_id"]]-home))
            self.max_disturbance=max(self.max_disturbance,d)
            if d>.003:raise Miss("distractor moved over 3 mm")
    def move(self, point, axis, pump, phase, seconds=None):
        t=self.t
        start=t.data.qpos[t.qadr].copy(); end=self.ik(point,axis,start)
        frames=max(12,math.ceil(30*(seconds or max(.62,np.max(abs(end-start))/.65))/self.speed))
        for j in range(1,frames+1):
            u=j/frames;u=u*u*(3-2*u)
            self.record_step((1-u)*start+u*end,pump,phase)
            if phase in ("retreat","carry","lower") and t.held is None:
                raise Miss(f"lost suction during {phase}")
        return end
    def episode(self, name, prefilled):
        t=self.t
        self.target=name
        f=next(f for f in t.fruits if f["name"]==name)
        p=t.data.xpos[f["body_id"]].copy()
        self.distractors=[(g,t.data.xpos[g["body_id"]].copy()) for g in t.fruits if g.get("role")!="preload" and g["name"]!=name]

        # Solve the approach and grasp as one continuous reachable path.
        reach_error = None
        for direction in ([.77,.54,-.22],[.8,.57,.17],[.87,.42,.28],[.48,.86,.06],[.96,.21,.08],[.75,.41,.50],[.62,.76,.16]):
            if self.varied:
                direction = np.asarray(direction) + self.rng.uniform([-.045,-.065,-.10],[.045,.065,.10])
            direction = unit(direction)
            cup=p-.0175*direction
            pre=cup-(self.rng.uniform(.019,.032) if self.varied else .023)*direction
            start=pre+self.rng.uniform([-.024,-.023,-.010],[-.005,-.004,.012])
            try:
                grasp_seed=self.ik(cup,direction,t.data.qpos[t.qadr],restart=True)
                pre_seed=self.ik(pre,direction,grasp_seed,restart=True)
                seed=np.clip(pre_seed+np.radians(self.rng.uniform([-6,-5,-5,-4,-4,-12],[4,5,5,4,4,12])),self.qmin+.004,self.qmax-.004)
                break
            except Miss as error:
                reach_error=error
        else:
            raise Miss(f"no continuous approach: {reach_error}")
        t.pose_recorded(np.r_[np.degrees(seed)-t.offsets,0])
        self.move(pre,direction,0,"approach")
        q=self.move(cup,direction,0,"contact",.80)
        for _ in range(25):
            self.record_step(q,1,"seal")
            if t.held is not None:break
        if not t.held:raise Miss(f"no seal at {1000*np.linalg.norm(t.data.site_xpos[t.tip_id]-p):.0f} mm from fruit center")
        self.move(pre,direction,1,"retreat",.85)
        # Shift into the clear space in front of the tree before crossing toward the crate.
        basket=t.data.xpos[t.basket_ids['red']].copy()
        xy=basket[:2]+np.array([self.rng.uniform(-.002,.002),-.015 if prefilled else self.rng.uniform(-.007,.007)])
        if self.varied and prefilled:
            preload = next(g for g in t.fruits if g.get("basket")=="red" and g["name"] in t.preloaded)
            side = np.sign(t.data.xpos[preload["body_id"]][1] - basket[1])
            xy[1] = basket[1] - side*self.rng.uniform(.013,.016)
        drop_axis=unit([.92,-.10,-.40])
        carried=t.data.xpos[f["body_id"]]-t.data.site_xpos[t.tip_id]
        reach=np.linalg.norm(carried)
        above=np.r_[xy,.115]-reach*drop_axis
        separator=np.array([max(p[0]-.050,-.095),-.103,max(.137,p[2]-.01)])
        if self.varied:
            separator += self.rng.uniform([-.009,-.010,-.014],[.014,.009,.017])
        transit_axis=unit([.92,.22,-.16])
        for waypoint in (separator, np.array([-.030,-.089,.153]), np.array([-.004,-.096,.154]), np.array([.008,-.100,.155])):
            try:
                self.ik(waypoint,transit_axis,t.data.qpos[t.qadr])
                break
            except Miss:
                continue
        else:
            raise Miss("no reachable transit point in front of panel")
        self.move(waypoint,transit_axis,1,"carry")
        self.move(above,drop_axis,1,"carry")
        # Use the measured fruit-to-tool transform for the final placement.
        offset=t.data.xpos[f["body_id"]]-t.data.site_xpos[t.tip_id]
        for height in (.038, .049, .060, .072, .084, .097):
            drop=np.r_[xy,height]-offset
            try:
                self.ik(drop,drop_axis,t.data.qpos[t.qadr])
                break
            except Miss:
                continue
        else:
            raise Miss("no reachable vertical release above red crate")
        q=self.move(drop,drop_axis,1,"lower",1.3)
        released_from=t.data.xpos[f["body_id"]].copy()
        self.record_step(q,0,"release")
        self.move(drop-.034*drop_axis+[0,0,.020],drop_axis,0,"withdraw",.65)
        stable=0
        for _ in range(32):
            self.record_step(t.data.qpos[t.qadr].copy(),0,"settle")
            stable=stable+1 if t._inside_target(f,t._supported_fruit()) else 0
            if stable>=10:break
        if stable<10:
            xyz=(1000*(t.data.xpos[f['body_id']]-basket)).round().astype(int).tolist()
            raise Miss(f"fruit did not settle in red crate (offset {xyz} mm)")
        if t.picked!={name}:raise Miss("unexpected pick history")
        return {"release_world_m":released_from.tolist(),"settled_frames":stable,"max_distractor_displacement_m":self.max_disturbance,
                "mounted_target":name,"start_joints_deg":np.degrees(seed).tolist(),"preloaded":sorted(t.preloaded)}
    def save(self, directory, details):
        t=self.t
        directory.mkdir(exist_ok=True)
        obs,qpos,cmd,phase=zip(*self.samples,strict=True)
        last=t.observation(images=False)["observation.state"]
        states=np.asarray(obs,dtype=np.float32)
        nxt=np.vstack([states[1:],last])
        actions=np.column_stack([nxt[:,:6],np.asarray(cmd)[:,6]]).astype(np.float32)
        np.savez_compressed(directory/'labels.npz',state=states,action=actions,command=np.asarray(cmd,dtype=np.float32),phase=np.array(phase))
        target=directory/"standing_cam.mp4"
        proc=subprocess.Popen(["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","rgb24","-s","640x480","-r","30","-i","pipe:0","-c:v","libx264","-threads","2","-filter_threads","1","-preset","veryfast","-crf","18","-pix_fmt","yuv420p","-g","30","-movflags","+faststart",str(target)],stdin=subprocess.PIPE)
        try:
            for i,pose in enumerate(qpos):
                t.data.qpos[:]=pose
                mujoco.mj_kinematics(t.model,t.data);mujoco.mj_comPos(t.model,t.data);mujoco.mj_camlight(t.model,t.data);t._update_hose()
                rgb=t.observation()["observation.images.standing_cam"]
                proc.stdin.write(rgb.tobytes())
                if i==phase.index("seal"):
                    Image.fromarray(rgb).save(DASH/(directory.name+".jpg"),quality=89)
        finally:
            proc.stdin.close()
            if proc.wait()!=0:raise OSError("Video encoding failed")
        details['frames']=len(states)
        tmp=directory/'episode.tmp';tmp.write_text(json.dumps(details,indent=2));tmp.replace(directory/'episode.json')

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--attempts",type=int,default=5);args=parser.parse_args()
    STAGE.mkdir(exist_ok=True,parents=True)
    history=JOB/"attempts.jsonl"
    rejected=sum(1 for line in history.read_text().splitlines() if not json.loads(line)["accepted"]) if history.exists() else 0
    cells=collections.Counter()
    for path in STAGE.glob("sim_*/episode.json"):
        rec=json.loads(path.read_text()); cells[rec["cell"]]+=1
    for level,layout,basket in CELLS:
        cell="_".join((level,layout,basket));path,name=station(level,layout)
        t=MechArmTwin(path,output=JOB/"model",seed=0)
        try:
            for rep in range(5):
                tag=f"sim_{cell}_{rep:02d}";dst=STAGE/tag
                if (dst/"episode.json").exists():continue
                for attempt in range(args.attempts):
                    seed=83100+CELLS.index((level,layout,basket))*1000+rep*20+attempt
                    t.reset(seed=seed,randomize=True,basket_contents="photo" if basket=="prefilled" else "empty",show_tool_tag=True)
                    expert=Expert(t,np.random.default_rng(seed));rec=dict(tag=tag,cell=cell,seed=seed,attempt=attempt,source="simulation",layout=layout,mount=level,baskets=basket)
                    try:
                        outcome=expert.episode(name,basket=="prefilled")
                    except Miss as err:
                        rejected+=1;rec.update(accepted=False,reason=str(err))
                        update("Simulation",f"{cell} · {err}",rejected=rejected)
                    else:
                        rec.update(outcome,accepted=True)
                        expert.save(dst,rec)
                        cells[cell]+=1
                        update("Simulation",f"Accepted {tag} · {rec['frames']} frames",cells=dict(cells),accepted=sum(cells.values()),rejected=rejected,
                               preview=tag+".jpg",caption=cell.replace("_"," · "),headline="Collecting successful single-apple demonstrations.")
                    with history.open("a") as out:out.write(json.dumps(rec)+"\n")
                    if rec["accepted"]:break
                else:
                    raise SystemExit(f"Expert could not finish {tag}; collection can resume from accepted clips.")
        finally:t.close()

if __name__=="__main__":main()
