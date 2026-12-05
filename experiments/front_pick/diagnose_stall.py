"""Measure where the old mixed ACT separates from its paired teacher in closed loop."""
import json
import numpy as np
from corrective_status import DATA, publish


def main():
    rows=[]
    for trial in sorted((DATA/"evaluation/test/mixed/05000").glob("*/result.json")):
        row=json.loads(trial.read_text())
        learner=np.load(trial.with_name("policy-trace.npz"))["queries"]
        teacher=np.load(DATA/"expert-control"/str(row["seed"])/"policy-trace.npz")["queries"]
        a,b=[arr[np.argmin(abs(arr[:,0]-30))] for arr in (learner,teacher)]
        tail=learner[learner[:,0]>=learner[-1,0]-15]
        limits=np.array(json.loads(trial.with_name("station.json").read_text())["joint_limits_deg"])
        request=learner[-1,9:15]
        measured=learner[-1,2:8]
        clipped=np.clip(request,*limits.T)
        limits=np.array(json.loads(trial.with_name("station.json").read_text())["joint_limits_deg"])
        measured, requested=learner[-1,2:8],learner[-1,9:15]
        bounded=np.clip(requested,*limits.T)
        near_stop=np.min(abs(measured[:,None]-limits),axis=1)<.1
        outward=(bounded!=requested) & near_stop
        rows.append(dict(terminal_outward_limit_joints=(np.flatnonzero(outward)+1).tolist(),
                         terminal_max_bounded_offset_deg=round(float(abs(bounded-measured).max()),3),
                         seed=row["seed"],mount=row["selected_mounts"][0],outcome=row["status"],
                         closest_mm=row["min_tip_to_selected_center_mm"][0],
                         terminal_request_past_joint_limit=(np.flatnonzero(clipped!=request)+1).tolist(),
                         terminal_max_request_change_after_range_clip_deg=round(float(abs(clipped-measured).max()),3),
                         cup_separation_at_30s_mm=round(float(np.linalg.norm(a[-3:]-b[-3:])*1000),2),
                         largest_joint_separation_at_30s_deg=round(float(np.max(abs(a[2:8]-b[2:8]))),2),
                         last_15s_max_encoder_range_deg=round(float(np.ptp(tail[:,2:8],axis=0).max()),3),
                         terminal_requested_minus_measured_deg=(learner[-1,9:15]-learner[-1,2:8]).round(3).tolist(),
                         pump_on_s=row["pump_on_seconds"]))
    publish(group="diagnosis",key="mixed_vs_teacher",record=rows)
    print(json.dumps(rows,indent=2))


if __name__=="__main__":
    main()
