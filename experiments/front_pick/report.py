"""Summarize paired closed-loop outcomes and export the selected checkpoint paths."""
from collections import Counter
import json
from pathlib import Path
import statistics

from corrective_status import update_report
from evaluate import MILESTONES, TEST, VALIDATION, score
from policy import OUT


def metrics(rows):
    distances = [r["min_tip_to_selected_center_mm"][0] for r in rows if r["min_tip_to_selected_center_mm"]]
    return {"layouts":len(rows), "completed_harvests":sum(r["success"] for r in rows),
            "apples_settled_at_end":sum(len(r["collected_at_end"]) for r in rows),
            "apples_detached":sum(sum(f.startswith("apple") for f in r["picked"]) for r in rows),
            "nonapple_picks":sum(len(r["nonapple_picks"]) for r in rows),
            "layouts_with_distractor_motion_over_3mm":sum(r["max_distractor_motion_mm"]>3 for r in rows),
            "median_closest_tip_to_first_apple_center_mm":round(statistics.median(distances),2) if distances else None,
            "min_write_interval_s":round(min((r["min_write_interval_s"] for r in rows if r["min_write_interval_s"] is not None),default=0),6),
            "max_write_from_measured_deg":round(max(r["max_write_from_measured_deg"] for r in rows),6),
            "outcomes":dict(Counter(r["status"] for r in rows))}


def main():
    root = OUT/"evaluation"
    report = {"training":{}, "validation":{}, "test":{}, "paired_test":[],
              "selection_order":["completed harvests","settled apples","front attachments","undisturbed layouts",
                                 "smallest distance to first target","earliest checkpoint"]}
    selected = {}
    manifest = json.loads((OUT/"demos/manifest.json").read_text())
    report["demos"] = {k:manifest[k] for k in ("seeds","clips","frames","fps","image_profile","control")}
    for mode in ("real_only","mixed"):
        report["validation"][mode] = {}
        for step in MILESTONES:
            folder = root/"validation"/mode/f"{step:05d}"
            rows = [json.loads((folder/str(s)/"result.json").read_text()) for s in VALIDATION]
            report["validation"][mode][step] = metrics(rows)
        best = max(MILESTONES,key=lambda s:score(root/"validation"/mode/f"{s:05d}"))
        selected[mode] = best
        recipe = json.loads((OUT/"policies"/mode/"recipe.json").read_text())
        report["training"][mode] = {"selected_step":best,"base_sha256":recipe["base_sha256"],
                                    "windows":sum(recipe["windows_by_clip"].values()),"clips":len(recipe["windows_by_clip"]),
                                    "completed_steps":MILESTONES[-1],"recipe":f"policies/{mode}/recipe.json",
                                    "selected_checkpoint":f"policies/{mode}/{best:05d}"}
        folder = root/"test"/mode/f"{best:05d}"
        rows = [json.loads((folder/str(s)/"result.json").read_text()) for s in TEST]
        report["test"][mode] = metrics(rows)
    for s in TEST:
        trials = {mode:json.loads((root/"test"/mode/f"{step:05d}"/str(s)/"result.json").read_text())
                  for mode,step in selected.items()}
        a,b = trials.values()
        if a["layout"] != b["layout"] or a["initial_joints_deg"] != b["initial_joints_deg"] or a["selected_mounts"][:1] != b["selected_mounts"][:1]:
            raise RuntimeError(f"Unpaired comparison at {s}")
        report["paired_test"].append({"seed":s,"first_target":a["selected_mounts"][:1],"initial_joints_deg":a["initial_joints_deg"],
                                      **{mode:{"status":v["status"],"settled":v["collected_at_end"],"nearest_first_mm":v["min_tip_to_selected_center_mm"][:1],
                                               "replay":f"evaluation/test/{mode}/{selected[mode]:05d}/{s}/rollout.mp4"} for mode,v in trials.items()}})
    controls = [json.loads((OUT/"expert-control"/str(s)/"result.json").read_text()) for s in TEST]
    report["scripted_positive_control"] = metrics(controls)
    audited = json.loads((OUT/"demos/replay-audit.json").read_text())
    report["export_replay_audit"] = {"clips":len(audited),"settled":sum(r["settled"] for r in audited),
                                    "joint_writes":sum(r["writes"] for r in audited),
                                    "max_joint_replay_error_deg":max(r["max_pre_state_error_deg"] for r in audited)}
    update_report(lambda existing: existing.update(report))
    print(json.dumps({"selected_steps":selected,"test":report["test"]},indent=2))


if __name__=="__main__":
    main()
