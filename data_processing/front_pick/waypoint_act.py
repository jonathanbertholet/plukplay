"""ACT predicts an absolute waypoint chunk from a camera-detected mount on the fixed board.

The servo uses measured joints. No teacher solutions, simulator state, layout or trajectory
files are loaded during inference. Suction has one permitted off-window per delivery.
"""
import json
from pathlib import Path
import sys
import numpy as np
import torch
import cv2
from lerobot.configs import PreTrainedConfig
from lerobot.policies.act.modeling_act import ACTPolicy
from lerobot.utils.constants import OBS_ENV_STATE, OBS_STATE

from policy import ROOT, REPLAN
sys.path.insert(0,str(ROOT/"simulation/mecharm"))
from mecharm_twin.apple_detection import REFERENCE_MOUNTS
from harvest import harvest_suction


def mount_input(pixel):
    coords=np.array(list(REFERENCE_MOUNTS.values()))
    ds=np.linalg.norm(coords-pixel,axis=1)
    if ds.min()>25:
        raise ValueError(f"Unmapped camera detection at {pixel}")
    return np.eye(len(coords),dtype="f4")[np.argmin(ds)]


def slot_input(mount, slot):
    if slot not in (0,1):
        raise ValueError("Two basket slots are supported")
    x=np.zeros((2,len(mount)),dtype="f4")
    x[slot]=mount
    return x.ravel()


def appearance_feature(rgb,mount):
    x,y=REFERENCE_MOUNTS[mount]
    patch=rgb[y-22:y+23,x-22:x+23].astype(np.float32)/255
    red=(patch[:,:,0] > 1.65*patch[:,:,1]) & (patch[:,:,0] > 1.45*patch[:,:,2])
    # Red silhouette and shading of the toy in board coordinates.
    image=np.stack((red,red*patch[:,:,0]),axis=-1).astype(np.float32)
    return cv2.resize(image,(15,15),interpolation=cv2.INTER_AREA).ravel()


class WaypointACT:
    needs_camera_after_selection = False

    def __init__(self, path, device="cpu", *, learned_pump=False, contact_recovery=False, plan_transform=None,
                 j1_deadband_deg=0.):
        path=Path(path)
        self.spec=json.loads((path/"waypoints.json").read_text())
        cfg=PreTrainedConfig.from_pretrained(path)
        cfg.device=device
        self.net=ACTPolicy.from_pretrained(path,config=cfg).to(device).eval()
        self.learned_pump=learned_pump
        self.contact_recovery = contact_recovery
        self.plan_transform = plan_transform
        if not 0 <= j1_deadband_deg <= 1.5:
            raise ValueError("Joint 1 deadband must be between 0 and 1.5 degrees")
        self.j1_deadband_deg = j1_deadband_deg
        # Shoulder alignment, wrist seating and base preload in joint degrees.
        self.m2_contact_trim_deg = (.18, 1.05, -.6)
        self.m2_seating = False
        self.device=device
        self.target=None
        self.target_mount=None
        self.events=[]
        self.pick_count=0
        self.vacuum_confirmed=False
        self.observation_pose = None

    def begin_stage(self, q):
        self.start=q.copy()
        goal=self.plan[self.stage,:6]*90.
        self.duration=max(.65, np.max(np.abs(goal-q))/3)
        if self.j1_deadband_deg and self.spec["phases"][self.stage] in ("align", "contact"):
            # At the 2° write limit, taking up play leaves less travel per 0.30 s.
            # Smoothstep peaks at 1.5 times its mean speed. Pace all six axes together.
            peak_speed = .8 * (2. - self.j1_deadband_deg) / .30
            self.duration = max(self.duration, 1.5 * abs(goal[0] - q[0]) / peak_speed)
            if self.m2_seating and self.spec["phases"][self.stage] == "contact":
                self.duration = max(self.duration, 7.)
        self.ticks=0
        self.events.append(dict(stage=self.stage,phase=self.spec["phases"][self.stage],
                                start_deg=q.tolist(),goal_deg=goal.tolist(),
                                appearance=getattr(self,"appearance",None)))

    def finished(self,q):
        return (self.stage == len(self.plan)-1 and self.ticks/30 >= self.duration and
                np.max(np.abs(self.plan[self.stage,:6]*90-np.asarray(q)))<=.65)

    @torch.inference_mode()
    def chunk(self, rgb, state, target_px, *, mount_id=None, operator_lift=False):
        target=tuple(target_px)
        q=np.asarray(state[:6],dtype=float)
        if self.spec.get("return_to_start") and self.observation_pose is None:
            self.observation_pose = q.copy()
        if (target, mount_id) != (self.target, self.target_mount):
            mount_names = tuple(REFERENCE_MOUNTS)
            if mount_id is None:
                mount = mount_input(target)
                mount_name = mount_names[int(mount.argmax())]
            else:
                if mount_id not in mount_names:
                    raise ValueError(f"Unknown camera mount {mount_id}")
                mount_name = mount_id
                mount = np.eye(len(mount_names), dtype="f4")[mount_names.index(mount_name)]
            if mount_name not in self.spec["mounts"]:
                raise ValueError(f"No trained waypoint chunk for {mount_name}")
            self.target=target
            self.target_mount = mount_id
            if self.spec.get("appearance_templates"):
                image=appearance_feature(rgb,mount_name)
                templates=self.spec["appearance_templates"][mount_name]
                appearance=min(templates,key=lambda a:np.min(np.mean((np.array(templates[a])-image)**2,axis=1)))
            if self.spec["version"] >= 3:
                mount=slot_input(mount,self.pick_count)
            self.pick_count+=1
            feature=torch.tensor(mount[None],device=self.device)
            self.plan=self.net.predict_action_chunk({OBS_ENV_STATE:feature, OBS_STATE:feature.new_empty(1,0)})[0].cpu().numpy()
            if self.spec.get("appearance_templates"):
                self.appearance=appearance
                self.plan=self.plan.reshape(len(self.plan),2,13)[:,self.spec["appearances"].index(appearance),:]
            if self.j1_deadband_deg and mount_name in ("M1", "M2"):
                # Set up farther back on the learned ingress. With play, the first
                # waypoint can otherwise end inside the final 30 mm of travel.
                self.plan[0, :6] += .65 * (self.plan[0, :6] - self.plan[1, :6])
            self.m2_seating = (self.j1_deadband_deg > 1 and mount_name == "M2"
                               and getattr(self, "appearance", None) == "apple_1")
            if self.m2_seating:
                contact = self.spec["phases"].index("contact")
                self.plan[:contact+1, 1] += self.m2_contact_trim_deg[0] / 90.
            if self.observation_pose is not None:
                # The last pose clears the board for the next scan. Keep the
                # first measured reset for the entire harvest, across both picks.
                observe = self.spec["phases"].index("observe")
                self.plan[observe, :6] = self.observation_pose / 90.
            if self.plan_transform is not None:
                self.plan = self.plan_transform(self.plan, self.spec["release_stage"])
            if (self.j1_deadband_deg and self.pick_count == 1 and mount_name == "M1"
                    and getattr(self,"appearance",None) == "apple_2"):
                # This grasp can press the first apple into the basket wall.
                # Back off along the learned lowering segment before pump-off.
                release = self.spec["release_stage"]
                lift = .35 * (self.plan[release-2,:6] - self.plan[release-1,:6])
                self.plan[release-1:release+1,:6] += lift
            self.stage=0
            self.begin_stage(q)
        goal=self.plan[self.stage,:6]*90.
        phase=self.spec["phases"][self.stage]
        # Hold the last lowering waypoint long enough for a quiet drop. Release and
        # withdrawal form one continuous basket-drop interval, then rearm permanently.
        dwell=.4 if self.stage==self.spec["release_stage"]-1 else 0
        reached=self.ticks/30 >= self.duration+dwell and np.max(np.abs(goal-q))<=.65
        if self.spec.get("require_seal_feedback") and phase=="contact":
            reached=self.vacuum_confirmed or operator_lift
        if reached and self.stage+1<len(self.plan):
            self.stage+=1
            if (self.spec.get("require_seal_feedback") and (self.vacuum_confirmed or operator_lift) and
                    self.spec["phases"][self.stage]=="seal"):
                # Withdraw from the measured pose on the seal edge or supervised
                # lift authorization. Only the instrumented path measures rim load.
                self.stage+=1
            self.begin_stage(q)
            goal=self.plan[self.stage,:6]*90.
            phase=self.spec["phases"][self.stage]
        u=np.minimum(1., (self.ticks+np.arange(REPLAN))/(30*self.duration))
        pos=self.start+(goal-self.start)*(u*u*(3-2*u))[:,None]
        m2_loaded_wrist = self.m2_seating and phase == "contact"
        if self.contact_recovery and phase == "contact" and not self.vacuum_confirmed:
            # Allow the rim to load at the learned goal first. If it does not seal,
            # advance once along the learned final approach without changing pump.
            elapsed = (self.ticks + np.arange(REPLAN)) / 30
            extension = np.clip((elapsed-self.duration-1.)/1.5, 0., 1.)
            if extension[-1] > 0:
                self.events[-1]["contact_recovery"] = True
            direction = goal-self.plan[self.stage-1,:6]*90.
            if m2_loaded_wrist:
                # With the base loaded, extending the wrist slides the rim off
                # the face. Keep the learned contact depth and gently reseat it.
                after_goal = elapsed-self.duration
                pos[:, 1] += np.interp(after_goal, [1.,3.,5.,8.,10.], [0.,-.35,-.35,.35,.35])
            else:
                pos += (.30*extension*extension*(3-2*extension))[:,None]*direction
        bias=self.plan[self.stage,6:12]*2.
        if m2_loaded_wrist:
            # Keep the wrist from rolling past the loaded face while the base
            # servo takes up its remaining play under contact force.
            loading = (2 * (self.j1_deadband_deg - 1.) * u*u*(3-2*u))[:,None]
            pos[:, [4,0]] += loading * self.m2_contact_trim_deg[1:]
            bias = bias * (u*u*(3-2*u))[:,None]
        self.ticks+=REPLAN
        pump = np.full(REPLAN, self.plan[self.stage,12] if self.learned_pump else float(harvest_suction(phase)))
        return np.column_stack((pos+bias,pump))
